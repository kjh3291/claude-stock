"""
broker/toss.py - 토스증권 Open API 연결 (tossinvest-core SDK를 감싼다).
------------------------------------------------------------------
- 키는 코드에 쓰지 않는다. 환경변수 또는 이 폴더의 .env 파일에서 읽는다(.env는 깃에 올라가지 않음).
    TOSS_CLIENT_ID, TOSS_CLIENT_SECRET, TOSS_ACCOUNT_SEQ
- SDK(tossinvest-core 0.1.0)는 토스 공식이 아니라 개인 개발자가 만든 오픈소스(MIT)다.
  소스를 읽어 확인한 범위: 요청은 https://openapi.tossinvest.com 으로만 보내고,
  비밀키는 토큰 발급(/oauth2/token) 때만 쓴다. 버전을 고정해서 쓰고, 올릴 땐 다시 읽어 볼 것.
- SDK에는 모의투자 서버가 없다. 그래서 '토스 모의'는 시세만 토스에서 읽고 주문은 내부 장부에 적는다.
"""

from __future__ import annotations

import os
from pathlib import Path

from broker.base import Broker, OrderResult, OrderStatus, Position, TOSS_STATE, currency_of

ENV_FILE = Path(__file__).resolve().parent.parent / ".env"


def load_env(path: Path = ENV_FILE):
    """.env 파일의 KEY=VALUE 줄을 환경변수로 읽는다. 이미 있는 환경변수는 덮어쓰지 않는다."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        k, v = line.split("=", 1)
        os.environ.setdefault(k.strip(), v.strip().strip('"').strip("'"))


_CLIENT = None   # 한 프로그램 안에서 클라이언트(=토큰)를 재사용해 토큰 발급 호출을 줄인다


def make_client():
    """토스 클라이언트를 만든다. 키나 SDK가 없으면 무엇을 해야 하는지 알려 주는 오류를 낸다."""
    global _CLIENT
    if _CLIENT is not None:
        return _CLIENT
    load_env()
    if "ANTHROPIC_API_KEY" in os.environ:
        print("[경고] ANTHROPIC_API_KEY가 설정돼 있어요. 팀장 호출이 API 종량 과금으로 바뀔 수 있어요.")
    cid, secret = os.getenv("TOSS_CLIENT_ID"), os.getenv("TOSS_CLIENT_SECRET")
    if not cid or not secret:
        raise RuntimeError("토스 키가 없어요. .env.example을 .env로 복사하고 TOSS_CLIENT_ID/SECRET을 채우세요.")
    try:
        from tossinvest import TossInvestClient
    except ImportError:
        raise RuntimeError("SDK가 없어요. 터미널에서: pip install tossinvest-core==0.1.0")
    seq = os.getenv("TOSS_ACCOUNT_SEQ")
    _CLIENT = TossInvestClient(client_id=cid, client_secret=secret,
                               account_seq=int(seq) if seq else None, max_retries=3)
    return _CLIENT


class TossPrices:
    """토스 시세만 읽는 가격 공급기(주문 기능 없음). 토스 모의 모드에서 쓴다."""

    def __init__(self, client=None):
        self.client = client or make_client()

    def __call__(self, codes: list[str]) -> dict[str, float]:
        if not codes:
            return {}
        out = {}
        for p in self.client.market.get_prices(list(codes)):
            try:
                out[p["symbol"]] = float(p["lastPrice"])
            except (KeyError, TypeError, ValueError):
                pass
        return out


class TossLiveBroker(Broker):
    """⚠️ 진짜 주문을 내는 브로커. guard.py를 통과한 주문만 여기로 와야 한다."""
    name = "toss_live"
    is_real = True

    def __init__(self, client=None):
        self.client = client or make_client()
        if self.client.account_seq is None:
            raise RuntimeError("TOSS_ACCOUNT_SEQ가 없어요. python toss_check.py 로 계좌 번호(accountSeq)를 확인하세요.")
        self._prices = TossPrices(self.client)

    def prices(self, codes):
        return self._prices(codes)

    def cash(self):
        out = {}
        for cur in ("KRW", "USD"):
            try:
                out[cur] = float(self.client.order.get_buying_power(currency=cur)["cashBuyingPower"])
            except Exception:
                pass
        return out

    def positions(self):
        res = self.client.account.get_holdings()
        return [Position(code=it["symbol"], qty=int(float(it["quantity"])),
                         avg_price=float(it["averagePurchasePrice"]), currency=it["currency"],
                         last_price=float(it["lastPrice"]))
                for it in res.get("items", [])]

    def place_order(self, code, side, qty, limit_price, client_order_id):
        from tossinvest import TossInvestError
        try:
            r = self.client.order.create_order(
                symbol=code, side=side, order_type="LIMIT",       # 지정가만 사용(시장가 금지)
                quantity=str(qty), price=_fmt(code, limit_price),
                time_in_force="DAY", client_order_id=client_order_id,
            )
        except TossInvestError as e:
            return OrderResult(False, f"토스 거부: {e}")
        # 접수 ≠ 체결. 체결 여부는 주문 내역(get_orders)에서 따로 확인해야 한다.
        return OrderResult(True, f"토스 주문 접수 {side} {code} x{qty} @ {limit_price}",
                           order_id=r.get("orderId"), status="submitted", raw=dict(r))

    def order_status(self, order_id):
        """GET /api/v1/orders/{orderId} 로 체결 상태를 읽는다."""
        return parse_toss_order(self.client.order.get_order_detail(order_id))

    def open_orders(self):
        return self.client.order.get_orders(status="OPEN").get("orders", [])


def _num(v):
    try:
        return float(v) if v not in (None, "") else None
    except (TypeError, ValueError):
        return None


def parse_toss_order(o: dict) -> OrderStatus:
    """토스 주문 상세(dict)를 우리 OrderStatus로 바꾼다. 모르는 상태값은 '아직 열린 주문'으로 본다(안전)."""
    raw = str(o.get("status", ""))
    ex = o.get("execution") or {}
    return OrderStatus(state=TOSS_STATE.get(raw, "submitted"),
                       filled_qty=int(_num(ex.get("filledQuantity")) or 0),
                       avg_price=_num(ex.get("averageFilledPrice")),
                       commission=_num(ex.get("commission")), tax=_num(ex.get("tax")),
                       broker_status=raw)


def _fmt(code, price):
    return str(int(price)) if currency_of(code) == "KRW" else f"{price:.2f}"
