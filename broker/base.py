"""
broker/base.py - 모든 브로커(모의·토스)가 공통으로 쓰는 모양과 도구.
------------------------------------------------------------------
브로커 = "주문을 받아 처리하는 창구". 모의든 실거래든 똑같은 함수 이름으로 부르게 해서,
위쪽 코드(제안 큐·UI)는 어떤 창구인지 몰라도 되게 만든다. (인터페이스 분리)
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field


def currency_of(code: str) -> str:
    """종목 코드로 통화를 정한다. 국내는 6자리 숫자, 그 외(티커)는 미국 달러로 본다."""
    return "KRW" if code.isdigit() else "USD"


def krx_tick(price: float) -> int:
    """국내 주식 호가 단위(원). 2023-01 개편 후 코스피·코스닥 공통표 기준. (추가 확인 필요: 공식 공지로 재확인)"""
    for limit, tick in ((2_000, 1), (5_000, 5), (20_000, 10), (50_000, 50),
                        (200_000, 100), (500_000, 500)):
        if price < limit:
            return tick
    return 1_000


def round_price(code: str, price: float, side: str) -> float:
    """지정가를 호가 단위에 맞춘다. 단위가 안 맞으면 거래소가 주문을 거부하기 때문.
    매수는 내림(더 비싸게 사지 않음), 매도는 올림(더 싸게 팔지 않음)."""
    if currency_of(code) == "KRW":
        t = krx_tick(price)
        n = math.floor(price / t) if side == "BUY" else math.ceil(price / t)
        return float(n * t)
    cents = price * 100
    n = math.floor(cents + 1e-9) if side == "BUY" else math.ceil(cents - 1e-9)
    return n / 100


def to_krw(amount: float, code: str, usd_krw: float) -> float:
    """금액을 원화로 환산(한도 검사용)."""
    return amount * usd_krw if currency_of(code) == "USD" else amount


@dataclass
class Position:
    code: str
    qty: int
    avg_price: float      # 평균 단가
    currency: str         # 이 단가의 통화 (모의 장부는 KRW로 기록)
    last_price: float | None = None


@dataclass
class OrderResult:
    ok: bool
    message: str
    order_id: str | None = None
    filled_price: float | None = None
    status: str = "filled"      # 모의는 즉시 filled, 실거래는 접수만 된 submitted
    raw: dict = field(default_factory=dict)


# 제안(주문)의 상태. OPEN 상태인 것만 체결 확인 대상이다.
OPEN_STATES = ("submitted", "partial")
FINAL_STATES = ("filled", "canceled", "rejected")

# 토스 주문 상태 → 우리 상태 (SDK tossinvest-core 0.1.0의 OrderStatus 기준)
TOSS_STATE = {
    "PENDING": "submitted",            # 접수, 아직 체결 없음
    "PENDING_CANCEL": "submitted",     # 취소 처리 중
    "PENDING_REPLACE": "submitted",    # 정정 처리 중
    "CANCEL_REJECTED": "submitted",    # 취소가 거부됨 → 주문은 살아 있음
    "REPLACE_REJECTED": "submitted",   # 정정이 거부됨 → 주문은 살아 있음
    "REPLACED": "submitted",           # 정정됨 (확인 필요: 새 주문 번호로 바뀌는지)
    "PARTIAL_FILLED": "partial",       # 일부 체결, 나머지 대기
    "FILLED": "filled",
    "CANCELED": "canceled",            # 일부 체결 뒤 취소될 수도 있음 → filled_qty로 확인
    "REJECTED": "rejected",
}


@dataclass
class OrderStatus:
    state: str                         # submitted | partial | filled | canceled | rejected
    filled_qty: int = 0
    avg_price: float | None = None
    commission: float | None = None
    tax: float | None = None
    broker_status: str = ""            # 브로커가 준 원래 상태값


class Broker:
    """브로커 공통 모양. 아래 함수들을 각 브로커가 채운다."""
    name = "base"
    is_real = False      # True면 진짜 돈이 움직인다

    def prices(self, codes: list[str]) -> dict[str, float]:
        raise NotImplementedError

    def cash(self) -> dict[str, float]:
        """통화별 주문 가능 현금. 예: {"KRW": 1000000}"""
        raise NotImplementedError

    def positions(self) -> list[Position]:
        raise NotImplementedError

    def place_order(self, code: str, side: str, qty: int, limit_price: float,
                    client_order_id: str) -> OrderResult:
        raise NotImplementedError

    def order_status(self, order_id: str) -> OrderStatus:
        """주문 하나의 현재 상태(체결 수량·평균가 등). 즉시 체결하는 모의 브로커는 쓰지 않는다."""
        raise NotImplementedError
