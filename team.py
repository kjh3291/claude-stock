"""
team.py - 팀장 오케스트레이터: 하루치 '전체 의사결정 루프' (가상, 진짜 돈 0원)
------------------------------------------------------------------
운영모델을 한 번에 돌린다:
  ① screener → 트레이너별 '매수' 후보 (부하가 넓은 종목군에서 스스로 선별)
  ② analyst(claude -p) → 후보 위험점검·veto·확신도 (팀장인 나의 분석; 없으면 규칙 폴백)
  ③ 규칙 → 보유종목 매도 관리 + 서킷 브레이커 + 신규 매수
  ④ 가짜 지갑 체결 → state/team_<트레이너>.json 저장
트레이너별 1개 포트폴리오 지갑(여러 종목 보유). 같은 날 재실행하면 멱등으로 건너뜀.

실행: python team.py [N]   (N = 스크리너가 훑을 종목 수, 기본 40)
"""

import sys
import json
from datetime import datetime
from dataclasses import asdict
from pathlib import Path

import main
import screener
import analyst
from broker import proposals
from paper_wallet import PaperWallet, Holding
from sprinter_brain import SprinterBrain
from marathoner_brain import MarathonerBrain
from pioneer_brain import PioneerBrain
from risk_guard import CircuitBreaker

STATE_DIR = Path(__file__).parent / "state"
BRAINS = {"마라토너": MarathonerBrain, "스프린터": SprinterBrain, "파이오니어": PioneerBrain}
MAX_POSITIONS = 5          # 트레이너당 최대 보유 종목 수(과집중 방지)
CONV_MIN = 0.5             # 팀장 확신도 최소선. 팀장이 이보다 낮게 본 후보는 매수 보류(hold 취급)
START = "2024-06-01"       # 지표 워밍업


def keep_candidate(c):
    """매수 후보를 남길지.
    - 팀장이 hold(관망)라고 하면 확신도와 상관없이 보류.
    - 팀장 확신도가 CONV_MIN 미만이면 보류.
    - verdict·conviction이 없으면(팀장 부재/무의견) 통과(안전원칙).
    """
    if c.get("verdict") == "hold":
        return False
    conv = c.get("conviction")
    return conv is None or conv >= CONV_MIN


def _propose(tname, code, side, qty, price, reason="", note=""):
    """가상 지갑의 매매를 '주문 제안'으로도 남긴다(broker/proposals). 실패해도 팀 루프는 계속."""
    try:
        proposals.propose(tname, code, side, qty, price, reason, note)
    except Exception as e:
        print(f"  [경고] 제안 기록 실패 {code}: {e}")


def _settle_proposals():
    """모의 모드면 오늘 제안을 자동 체결. 실거래 모드면 아무것도 안 함(화면에서 사람이 승인)."""
    from trade_config import TRADE_CONFIG
    mode = TRADE_CONFIG["모드"]
    if mode == "toss_live":
        try:   # 어제까지 낸 실거래 주문의 체결 여부부터 확인
            from broker import get_broker
            for line in proposals.sync(get_broker(mode), mode):
                print("  체결확인 " + line)
        except Exception as e:
            print(f"  [경고] 체결 확인 실패: {e}")
    if mode == "toss_live" or not TRADE_CONFIG["모의_자동실행"]:
        n = sum(p["status"] == "pending" for p in proposals.load())
        print(f"⑤ 주문 제안 {n}건 대기 — python -m streamlit run app.py 에서 승인/거절")
        return
    try:
        from broker import get_broker
        done = proposals.auto_run(get_broker(mode), mode)
        print(f"⑤ {mode} 모의 자동체결 {len(done)}건:")
        for _, msg in done:
            print("  " + msg)
    except Exception as e:
        print(f"⑤ [경고] 모의 자동체결 실패(팀 루프 결과는 저장됨): {e}")


def _load(tname):
    f = STATE_DIR / f"team_{tname}.json"
    return json.loads(f.read_text(encoding="utf-8")) if f.exists() else None


def _save(tname, wallet, positions, prev_value, stopped, last_date, start_cash):
    STATE_DIR.mkdir(exist_ok=True)
    (STATE_DIR / f"team_{tname}.json").write_text(json.dumps({
        "wallet": asdict(wallet), "positions": positions, "prev_value": prev_value,
        "stopped": stopped, "last_date": last_date, "start_cash": start_cash,
    }, ensure_ascii=False, indent=2), encoding="utf-8")


def _wallet_from_dict(d):
    w = PaperWallet(name=d["name"], cash=d["cash"], fee_rate=d["fee_rate"],
                    sell_tax_rate=d.get("sell_tax_rate", 0.0018), slippage=d.get("slippage", 0.0005))
    w.holdings = {k: Holding(**v) for k, v in d["holdings"].items()}
    w.log = d["log"]
    return w


def run_trainer(tname, cash, cap, breaker, screened):
    """이 트레이너의 오늘 하루: 보유관리 → 서킷 → 신규매수. 사람이 읽을 한 줄 반환."""
    brain = BRAINS[tname]()
    st = _load(tname)
    if st is None:
        wallet = PaperWallet(name=tname); wallet.deposit(cash)
        positions, prev_value, stopped, last_date, start_cash = {}, None, False, None, cash
    else:
        wallet = _wallet_from_dict(st["wallet"])
        positions, prev_value = st["positions"], st["prev_value"]
        stopped, last_date, start_cash = st["stopped"], st["last_date"], st["start_cash"]

    today = datetime.now().date().isoformat()
    if last_date == today:
        return f"{tname}: 오늘({today}) 이미 실행됨 (멱등)."

    logs, prices = [], {}

    # ① 보유 종목 매도 관리
    for code in list(positions.keys()):
        try:
            df = brain.add_indicators(main.load_prices(code, START))
        except Exception:
            continue
        price = float(df["Close"].iloc[-1]); prices[code] = price
        pos = positions[code]; pos["days_held"] = pos.get("days_held", 0) + 1
        action, reason = brain.decide(df, pos)
        if action == "매도" and wallet.sell(code, price, pos["shares"]):
            logs.append(f"매도 {code}@{price:.2f}({reason[:14]})"); del positions[code]
            _propose(tname, code, "SELL", pos["shares"], price, reason)

    # ② 서킷 브레이커 (포트폴리오 단위)
    if not stopped:
        hit = breaker.check(start_cash, prev_value, wallet.value(prices))
        if hit:
            for code, pos in list(positions.items()):
                p = prices.get(code, pos["buy_price"])
                if wallet.sell(code, p, pos["shares"]):
                    del positions[code]
                    _propose(tname, code, "SELL", pos["shares"], p, "서킷 브레이커")
            stopped = True; logs.append("🛑서킷:" + hit[:20])

    # ③ 신규 후보 → 팀장 분석(veto) → 매수
    if not stopped and len(positions) < MAX_POSITIONS:
        cands = [c for c in screened if c["code"] not in positions]
        cands = analyst.apply(cands, analyst.analyze(tname, cands))   # 팀장 분석; 부재 시 규칙 폴백
        # 팀장이 hold라 했거나 확신도를 낮게 본 후보만 보류. conviction=None(팀장 부재/무의견)이면 규칙 그대로 통과(안전원칙).
        cands = [c for c in cands if keep_candidate(c)]
        cands.sort(key=lambda c: c.get("conviction") or 0, reverse=True)
        for c in cands:
            if len(positions) >= MAX_POSITIONS:
                break
            code, price = c["code"], c["price"]     # screener가 이미 '매수' 신호+가격 확인함
            shares = max(1, int(cash * cap / price))
            if wallet.buy(code, price, shares):
                positions[code] = {"buy_price": price, "days_held": 0, "shares": shares}
                prices[code] = price
                tip = f" 팀장:{c['note']}" if c.get("note") else ""
                logs.append(f"매수 {code}x{shares}@{price:.2f}{tip}")
                _propose(tname, code, "BUY", proposals.size_within_limit(code, price, shares), price,
                         c.get("reason", ""), c.get("note") or "")

    value_now = wallet.value(prices)
    _save(tname, wallet, positions, value_now, stopped, today, start_cash)
    body = "; ".join(logs) if logs else "변화 없음"
    return f"{tname}: 평가 {value_now:,.0f}원 | 보유 {len(positions)}종목 | {body}" + (" [정지]" if stopped else "")


def run(n=40):
    print("=" * 60)
    print(" 팀장 일일 루프 (가상, 진짜 돈 0원)")
    print("=" * 60)
    total = main.CONFIG["총_가상자금"]; ratios = main.CONFIG["배분비율"]; caps = main.CONFIG["종목상한"]
    cb = main.CONFIG["서킷브레이커"]; breaker = CircuitBreaker(cb["누적한도"], cb["일일한도"])
    print(f"① 스크리너 {n}종목 스캔 중...", flush=True)
    found, used = screener.scan(n)
    print(f"  스캔 {used}종목 완료. 트레이너별 후보: " +
          ", ".join(f"{t} {len(found.get(t, []))}" for t in BRAINS))
    print("②~④ 트레이너별 분석·판단·체결:")
    for tname in BRAINS:
        cash = int(total * ratios[tname])
        print("  " + run_trainer(tname, cash, caps[tname], breaker, found.get(tname, [])))
    _settle_proposals()
    print("=" * 60)
    print("※ 가상매매. 상태 state/team_*.json 저장 → 내일 이어짐. (analyst는 claude 없으면 규칙 폴백)")


if __name__ == "__main__":
    if len(sys.argv) > 1 and sys.argv[1] == "check":     # python team.py check → 네트워크 없이 필터만 점검
        assert keep_candidate({"code": "A"})                          # 팀장 부재(키 없음) → 통과(안전원칙)
        assert keep_candidate({"code": "A", "conviction": None})      # 팀장 무의견 → 통과(안전원칙)
        assert keep_candidate({"code": "A", "conviction": 0.8})       # 확신 높음 → 통과
        assert keep_candidate({"code": "A", "conviction": 0.5})       # 경계값(=CONV_MIN) → 통과
        assert not keep_candidate({"code": "A", "conviction": 0.3})   # 확신 낮음 → 보류
        assert not keep_candidate({"code": "A", "verdict": "hold", "conviction": 0.5})  # hold → 확신도 무관 보류
        assert not keep_candidate({"code": "A", "verdict": "hold", "conviction": None}) # hold + 무의견 → 보류
        assert keep_candidate({"code": "A", "verdict": "buy", "conviction": 0.6})       # buy + 확신 충분 → 통과
        assert not keep_candidate({"code": "A", "verdict": "buy", "conviction": 0.4})   # buy여도 확신 낮으면 보류
        print("[PASS] team 매수 후보 hold·확신도 필터 점검 통과")
    else:
        run(int(sys.argv[1]) if len(sys.argv) > 1 else 40)
