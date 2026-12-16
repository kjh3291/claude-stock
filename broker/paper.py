"""
broker/paper.py - 모의 브로커. 진짜 주문 API를 절대 부르지 않는다.
------------------------------------------------------------------
- 장부: 기존 PaperWallet(수수료·세금·슬리피지 흉내)을 그대로 쓰고, state/broker_<모드>.json 에 저장.
- 시세: 바깥에서 넣어 준다(price_source). 내부 모의는 FinanceDataReader 종가, 토스 모의는 토스 실시간 시세.
- 체결 규칙(단순화): 매수는 지정가 ≥ 현재가, 매도는 지정가 ≤ 현재가일 때만 '현재가'로 즉시 체결.
  아니면 미체결로 거절한다(모의에서는 대기 주문을 지원하지 않음).
- 장부는 원화 하나로 기록한다. 달러 종목은 '환율_가정'으로 환산해 사고판다(실제 환전과 다름).
"""

from __future__ import annotations

import json
import os
from dataclasses import asdict
from pathlib import Path

from paper_wallet import PaperWallet, Holding
from broker.base import Broker, OrderResult, Position, currency_of


def fdr_prices(codes: list[str]) -> dict[str, float]:
    """FinanceDataReader로 최근 종가를 가져온다. 실패한 종목은 결과에서 빠진다."""
    import FinanceDataReader as fdr
    from datetime import date, timedelta
    start = (date.today() - timedelta(days=14)).isoformat()
    out = {}
    for c in codes:
        try:
            df = fdr.DataReader(c, start)
            if len(df):
                out[c] = float(df["Close"].iloc[-1])
        except Exception:
            pass
    return out


def atomic_write(path: Path, text: str):
    """파일을 임시 파일에 다 쓴 뒤 한 번에 바꿔 끼운다. 쓰다 멈춰도 원본이 깨지지 않게."""
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    tmp.write_text(text, encoding="utf-8")
    os.replace(tmp, path)


class PaperBroker(Broker):
    is_real = False

    def __init__(self, name: str, state_file: Path, price_source, start_cash: float, usd_krw: float):
        self.name = name
        self.state_file = Path(state_file)
        self.price_source = price_source
        self.usd_krw = usd_krw
        self.seen_ids: list[str] = []          # 같은 주문을 두 번 넣지 않게(멱등)
        if self.state_file.exists():
            d = json.loads(self.state_file.read_text(encoding="utf-8"))
            w = d["wallet"]
            self.wallet = PaperWallet(name=w["name"], cash=w["cash"], fee_rate=w["fee_rate"],
                                      sell_tax_rate=w["sell_tax_rate"], slippage=w["slippage"])
            self.wallet.holdings = {k: Holding(**v) for k, v in w["holdings"].items()}
            self.wallet.log = w["log"]
            self.seen_ids = d.get("seen_ids", [])
        else:
            self.wallet = PaperWallet(name=name)
            self.wallet.deposit(start_cash)
            self._save()

    def _save(self):
        atomic_write(self.state_file, json.dumps(
            {"wallet": asdict(self.wallet), "seen_ids": self.seen_ids[-500:]},
            ensure_ascii=False, indent=2))

    def _krw(self, code, price):
        return price * self.usd_krw if currency_of(code) == "USD" else price

    def prices(self, codes):
        return self.price_source(codes) if codes else {}

    def cash(self):
        return {"KRW": self.wallet.cash}

    def positions(self):
        return [Position(code=c, qty=h.shares, avg_price=h.avg_price, currency="KRW")
                for c, h in self.wallet.holdings.items()]

    def place_order(self, code, side, qty, limit_price, client_order_id):
        if client_order_id in self.seen_ids:
            return OrderResult(False, "이미 처리한 주문 번호(중복 방지)")
        now = self.prices([code]).get(code)
        if now is None:
            return OrderResult(False, f"{code} 현재가를 못 가져와 체결하지 않음")
        if side == "BUY" and limit_price < now:
            return OrderResult(False, f"미체결: 지정가 {limit_price} < 현재가 {now}")
        if side == "SELL" and limit_price > now:
            return OrderResult(False, f"미체결: 지정가 {limit_price} > 현재가 {now}")
        fn = self.wallet.buy if side == "BUY" else self.wallet.sell
        if not fn(code, self._krw(code, now), qty):
            return OrderResult(False, "현금 부족" if side == "BUY" else "보유 수량 부족")
        self.seen_ids.append(client_order_id)
        self._save()
        return OrderResult(True, f"모의 체결 {side} {code} x{qty} @ {now}",
                           order_id=f"paper-{client_order_id}", filled_price=now)
