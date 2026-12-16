"""
broker/guard.py - 주문이 브로커로 가기 전 마지막 관문. (기획서 3.2·3.3)
------------------------------------------------------------------
여기서 하나라도 걸리면 주문은 나가지 않는다. 모의 모드에도 똑같이 적용해서,
모의에서 연습한 한도가 실거래에서도 그대로 작동하는지 미리 볼 수 있게 한다.

검사 순서
  1) 비상정지(STOP 파일)  2) 실거래 잠금 해제  3) 주문 모양(방향·수량·가격)
  4) 1회 금액  5) 하루 주문 수  6) 하루 매수 합계  7) 실거래 총투입  8) 매도 수량 ≤ 보유
"""

from __future__ import annotations

import json
import os
from datetime import datetime
from pathlib import Path

from broker.base import to_krw
from trade_config import TRADE_CONFIG, LIVE_UNLOCK_ENV, LIVE_UNLOCK_VALUE

STATE_DIR = Path(__file__).resolve().parent.parent / "state"
STOP_FILE = STATE_DIR / "STOP"


class GuardError(Exception):
    """관문에서 막힌 이유(사람이 읽을 문장)."""


def ledger_file(mode: str) -> Path:
    return STATE_DIR / f"orders_{mode}.jsonl"


def read_ledger(mode: str) -> list[dict]:
    f = ledger_file(mode)
    if not f.exists():
        return []
    return [json.loads(l) for l in f.read_text(encoding="utf-8").splitlines() if l.strip()]


def write_ledger(mode: str, row: dict):
    """주문 시도 한 건을 한 줄로 추가 기록(성공·실패 모두). 나중에 대사·복기용."""
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    with ledger_file(mode).open("a", encoding="utf-8") as f:
        f.write(json.dumps(row, ensure_ascii=False) + "\n")


def live_unlocked() -> bool:
    return os.getenv(LIVE_UNLOCK_ENV) == LIVE_UNLOCK_VALUE


def stopped() -> bool:
    return STOP_FILE.exists()


def set_stop(on: bool):
    STATE_DIR.mkdir(parents=True, exist_ok=True)
    if on:
        STOP_FILE.write_text(datetime.now().isoformat(), encoding="utf-8")
    elif STOP_FILE.exists():
        STOP_FILE.unlink()


def check(mode, broker, code, side, qty, price, cfg=TRADE_CONFIG, ledger=None, today=None,
          open_orders=()):
    """통과하면 원화 환산 금액을 돌려주고, 막히면 GuardError를 낸다.
    open_orders: 접수됐지만 아직 다 체결되지 않은 주문(제안) 목록. 한도 계산에 미리 포함한다."""
    lim, fx = cfg["한도"], cfg["환율_가정"]
    today = today or datetime.now().date().isoformat()
    ledger = read_ledger(mode) if ledger is None else ledger

    if stopped():
        raise GuardError("비상정지 중이에요(state/STOP). 화면에서 해제하기 전엔 주문을 보내지 않아요.")
    if broker.is_real and (mode != "toss_live" or not live_unlocked()):
        raise GuardError(f"실거래 잠금 상태예요. 환경변수 {LIVE_UNLOCK_ENV}가 맞아야 해요.")
    if side not in ("BUY", "SELL"):
        raise GuardError(f"주문 방향이 이상해요: {side}")
    if not isinstance(qty, int) or qty < 1:
        raise GuardError(f"수량은 1 이상의 정수여야 해요: {qty}")
    if not price or price <= 0:
        raise GuardError(f"가격이 이상해요: {price}")

    amount = to_krw(qty * price, code, fx)
    if amount > lim["1회_최대금액"]:
        raise GuardError(f"1회 한도 초과: {amount:,.0f}원 > {lim['1회_최대금액']:,}원")

    done = [r for r in ledger if r.get("ok") and r.get("at", "").startswith(today)]
    if len(done) >= lim["하루_최대주문수"]:
        raise GuardError(f"오늘 주문 수 한도({lim['하루_최대주문수']}건)에 닿았어요.")
    if side == "BUY":
        bought = sum(r.get("amount_krw", 0) for r in done if r.get("side") == "BUY")
        if bought + amount > lim["하루_최대매수액"]:
            raise GuardError(f"하루 매수 한도 초과: {bought + amount:,.0f}원 > {lim['하루_최대매수액']:,}원")

    held = {p.code: p for p in broker.positions()}
    # 체결 대기 중인 나머지 수량 = 주문 수량 - 이미 체결된 수량 (체결분은 이미 보유에 반영돼 있음)
    remain = lambda o: max(0, int(o["qty"]) - int(o.get("filled_qty") or 0))
    if broker.is_real and side == "BUY":
        invested = sum(to_krw(p.qty * (p.last_price or p.avg_price), p.code, fx) for p in held.values())
        waiting = sum(to_krw(remain(o) * o["price"], o["code"], fx) for o in open_orders if o["side"] == "BUY")
        if invested + waiting + amount > lim["실거래_총투입상한"]:
            raise GuardError(f"실거래 총투입 상한 초과: 보유 {invested:,.0f} + 체결대기 {waiting:,.0f} + "
                             f"이번 {amount:,.0f}원 > {lim['실거래_총투입상한']:,}원")
    if side == "SELL":
        have = held[code].qty if code in held else 0
        selling = sum(remain(o) for o in open_orders if o["side"] == "SELL" and o["code"] == code)
        if have - selling < qty:
            raise GuardError(f"보유 수량보다 많이 팔 수 없어요: {code} 보유 {have}주, 매도 대기 {selling}주")
    return amount
