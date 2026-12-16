"""
broker - 주문 창구 모음. get_broker(모드)로 하나를 고른다.

  paper      : 내부 모의. FinanceDataReader 종가 + 내부 장부. 키 필요 없음.
  toss_paper : 토스 모의. 토스 실시간 시세(읽기 전용) + 내부 장부. 주문 API는 부르지 않음.
  toss_live  : ⚠️ 토스 실거래. 진짜 주문. 실거래 잠금 해제 + 사람 승인 + 한도 관문을 모두 거친다.
"""

from __future__ import annotations

from pathlib import Path

from trade_config import TRADE_CONFIG, MODES


def get_broker(mode: str | None = None, cfg=TRADE_CONFIG):
    mode = mode or cfg["모드"]
    if mode not in MODES:
        raise ValueError(f"모드는 {MODES} 중 하나여야 해요: {mode}")
    from broker import guard
    from broker.paper import PaperBroker, fdr_prices
    state = guard.STATE_DIR / f"broker_{mode}.json"
    if mode == "paper":
        return PaperBroker("paper", state, fdr_prices, cfg["모의_시작자금"], cfg["환율_가정"])
    from broker.toss import TossPrices, TossLiveBroker
    if mode == "toss_paper":
        return PaperBroker("toss_paper", state, TossPrices(), cfg["모의_시작자금"], cfg["환율_가정"])
    return TossLiveBroker()
