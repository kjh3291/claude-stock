"""
broker/selfcheck.py - 네트워크·키 없이 브로커 계층을 점검한다.
실행: python -m broker.selfcheck
가짜 시세와 임시 폴더를 써서 진짜 state/ 파일은 건드리지 않는다.
"""

import os
import tempfile
from pathlib import Path

from broker import guard, proposals
from broker.base import round_price, krx_tick, Broker, OrderResult, Position
from broker.toss import parse_toss_order
from broker.paper import PaperBroker
from trade_config import TRADE_CONFIG, LIVE_UNLOCK_ENV, LIVE_UNLOCK_VALUE

PRICES = {"005930": 71_250.0, "AAPL": 50.0}
fake = lambda codes: {c: PRICES[c] for c in codes if c in PRICES}


def main():
    tmp = Path(tempfile.mkdtemp())
    guard.STATE_DIR = tmp; guard.STOP_FILE = tmp / "STOP"; proposals.FILE = tmp / "proposals.json"
    os.environ.pop(LIVE_UNLOCK_ENV, None)

    # 호가 단위: 매수는 내림, 매도는 올림
    assert krx_tick(71_250) == 100
    assert round_price("005930", 71_250, "BUY") == 71_200
    assert round_price("005930", 71_250, "SELL") == 71_300
    assert round_price("AAPL", 100.129, "BUY") == 100.12
    assert round_price("AAPL", 100.121, "SELL") == 100.13

    b = PaperBroker("paper", tmp / "b.json", fake, 1_000_000, 1500)

    # 수량 줄이기: 30만원 / (100달러×1500) = 2주
    assert proposals.size_within_limit("AAPL", 100.0, 782) == 2
    assert proposals.size_within_limit("AAPL", 400.0, 5) == 1        # 1주도 한도 초과 → 1주(관문에서 막힘)

    # 정상 매수 → 체결
    p = proposals.propose("마라토너", "AAPL", "BUY", 2, 100.0, "골든크로스")
    assert proposals.propose("마라토너", "AAPL", "BUY", 2, 100.0)["id"] == p["id"]   # 같은 날 중복 제안 방지
    msg = proposals.execute(p["id"], b, "paper")
    assert "모의 체결" in msg, msg
    assert b.positions()[0].qty == 2
    assert proposals.execute(p["id"], b, "paper").startswith("이미 처리")           # 두 번 실행 불가

    # 1회 한도 초과 → 관문에서 막힘, 브로커까지 안 감
    p2 = proposals.propose("파이오니어", "005930", "BUY", 10, 71_250)
    assert "1회 한도" in proposals.execute(p2["id"], b, "paper")

    # 미체결: 매수 지정가 < 현재가
    p3 = proposals.propose("스프린터", "005930", "BUY", 1, 70_000)
    assert "미체결" in proposals.execute(p3["id"], b, "paper")

    # 보유보다 많이 팔기 → 막힘. 보유만큼 팔기 → 체결
    p4 = proposals.propose("마라토너", "AAPL", "SELL", 3, 50.0)
    assert "보유 수량" in proposals.execute(p4["id"], b, "paper")
    p5 = proposals.propose("스프린터", "AAPL", "SELL", 2, 50.0)
    assert "모의 체결" in proposals.execute(p5["id"], b, "paper")

    # 비상정지 중엔 모두 막힘
    guard.set_stop(True)
    p6 = proposals.propose("마라토너", "005930", "BUY", 1, 71_250)
    assert "비상정지" in proposals.execute(p6["id"], b, "paper")
    guard.set_stop(False)

    # 하루 주문 수 한도
    led = [{"ok": True, "at": "2026-01-01T10:00", "side": "SELL"}] * TRADE_CONFIG["한도"]["하루_최대주문수"]
    try:
        guard.check("paper", b, "005930", "BUY", 1, 71_200, ledger=led, today="2026-01-01"); assert False
    except guard.GuardError as e:
        assert "주문 수" in str(e)

    # 실거래 브로커: 잠금 해제 없으면 막힘 + 자동실행 안 함
    class FakeLive(Broker):
        name, is_real = "toss_live", True
        def positions(self): return []
        def place_order(self, *a, **k): raise AssertionError("잠금 상태에서 주문이 나가면 안 됨")
    live = FakeLive()
    p7 = proposals.propose("마라토너", "AAPL", "BUY", 1, 100.0)
    assert proposals.auto_run(live, "toss_live") == []
    assert "잠금" in proposals.execute(p7["id"], live, "toss_live")
    os.environ[LIVE_UNLOCK_ENV] = LIVE_UNLOCK_VALUE
    try:
        guard.check("toss_paper", live, "AAPL", "BUY", 1, 100.0, ledger=[])   # 모드가 실거래가 아니면 막힘
        assert False
    except guard.GuardError as e:
        assert "잠금" in str(e)
    os.environ.pop(LIVE_UNLOCK_ENV)

    # 모의 자동실행: 대기 제안만 처리
    proposals.propose("마라토너", "AAPL", "BUY", 1, 100.0, "자동")
    done = proposals.auto_run(b, "paper")
    assert len(done) == 1 and "모의 체결" in done[0][1]

    # ---- 체결 확인 (가짜 실거래 브로커, 상태가 순서대로 바뀜) ----
    assert parse_toss_order({"status": "PARTIAL_FILLED",
                             "execution": {"filledQuantity": "1", "averageFilledPrice": "100.5"}}).filled_qty == 1
    assert parse_toss_order({"status": "이상한값", "execution": None}).state == "submitted"   # 모르면 열린 주문으로

    class SeqLive(Broker):
        name, is_real = "toss_live", True
        def __init__(self): self.seq = []; self.n = 0
        def positions(self): return [Position("AAPL", 3, 50.0, "USD", 50.0)]
        def place_order(self, code, side, qty, limit_price, client_order_id):
            self.n += 1
            return OrderResult(True, "접수", order_id=f"o{self.n}", status="submitted")
        def order_status(self, oid):
            return parse_toss_order(self.seq.pop(0))

    os.environ[LIVE_UNLOCK_ENV] = LIVE_UNLOCK_VALUE
    sl = SeqLive()
    q = proposals.propose("마라토너", "MSFT", "BUY", 2, 50.0)
    assert "접수" in proposals.execute(q["id"], sl, "toss_live")
    assert [x["id"] for x in proposals.open_orders("toss_live")] == [q["id"]]

    # 체결 대기 매수 2주(15만원)도 총투입에 포함: 보유 22.5만 + 대기 15만 + 이번 15만 = 52.5만 > 50만
    try:
        guard.check("toss_live", sl, "MSFT", "BUY", 2, 50.0, ledger=[], open_orders=proposals.open_orders("toss_live"))
        assert False
    except guard.GuardError as e:
        assert "체결대기" in str(e)

    sl.seq = [{"status": "PENDING", "execution": {"filledQuantity": "0"}}]
    assert proposals.sync(sl, "toss_live") == []                        # 변화 없음
    sl.seq = [{"status": "PARTIAL_FILLED", "execution": {"filledQuantity": "1", "averageFilledPrice": "49.9"}}]
    assert "partial 1/2" in proposals.sync(sl, "toss_live")[0]
    sl.seq = [{"status": "FILLED", "execution": {"filledQuantity": "2", "averageFilledPrice": "49.95",
                                                 "commission": "0.01"}}]
    assert "filled 2/2" in proposals.sync(sl, "toss_live")[0]
    assert proposals.open_orders("toss_live") == []                    # 끝난 주문은 더 이상 조회 안 함
    done_q = next(x for x in proposals.load() if x["id"] == q["id"])
    assert done_q["avg_fill_price"] == 49.95 and done_q["status"] == "filled"

    # 매도 대기 수량 반영: 보유 3주, 매도 2주 접수 → 추가로 2주 매도 불가
    s1 = proposals.propose("스프린터", "AAPL", "SELL", 2, 50.0)
    proposals.execute(s1["id"], sl, "toss_live")
    try:
        guard.check("toss_live", sl, "AAPL", "SELL", 2, 50.0, ledger=[], open_orders=proposals.open_orders("toss_live"))
        assert False
    except guard.GuardError as e:
        assert "매도 대기 2주" in str(e)
    sl.seq = [{"status": "CANCELED", "execution": {"filledQuantity": "0"}}]
    assert "canceled" in proposals.sync(sl, "toss_live")[0]
    os.environ.pop(LIVE_UNLOCK_ENV)
    assert any(r.get("event") == "체결확인" for r in guard.read_ledger("toss_live"))

    # 장부 기록: 성공·실패 모두 남음
    rows = guard.read_ledger("paper")
    assert any(r["ok"] for r in rows) and any(not r["ok"] for r in rows)
    print("[PASS] broker 호가·수량·관문·비상정지·실거래잠금·자동실행·체결확인·장부 점검 통과")


if __name__ == "__main__":
    main()
