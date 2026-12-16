"""
app.py - 주문 관제 화면 (Streamlit). 팀장 제안 승인 · 계좌 · 주문 기록 · 직접 주문 · 비상정지.
------------------------------------------------------------------
실행:  python -m streamlit run app.py      → 브라우저에서 http://localhost:8501

- 모드는 왼쪽에서 고른다. 실거래(toss_live)는 잠금 해제 환경변수가 있을 때만 목록에 나온다.
- 모든 주문은 broker/guard.py 관문(한도·비상정지·잠금)을 거친다. 화면은 버튼만 제공할 뿐이다.
"""

from __future__ import annotations

import streamlit as st

from broker import get_broker, guard, proposals
from broker.base import currency_of, to_krw
from broker.toss import load_env
from trade_config import TRADE_CONFIG, MODES, MODE_LABELS

load_env()
st.set_page_config(page_title="AI 트레이너 주문 관제", page_icon="📈", layout="wide")

# ---------------- 왼쪽: 모드 · 비상정지 · 한도 ----------------
with st.sidebar:
    st.header("모드")
    allowed = [m for m in MODES if m != "toss_live" or guard.live_unlocked()]
    default = TRADE_CONFIG["모드"] if TRADE_CONFIG["모드"] in allowed else "paper"
    mode = st.radio("주문을 어디로 보낼까요?", allowed, index=allowed.index(default),
                    format_func=lambda m: MODE_LABELS[m])
    if not guard.live_unlocked():
        st.caption("🔒 실거래는 잠겨 있어요 (토스-연결-가이드.md 6장).")

    st.divider()
    st.header("비상정지")
    if guard.stopped():
        st.error("🛑 정지 중 — 어떤 주문도 나가지 않아요")
        if st.button("정지 해제"):
            guard.set_stop(False); st.rerun()
    else:
        if st.button("🛑 모든 주문 즉시 정지", type="primary"):
            guard.set_stop(True); st.rerun()

    st.divider()
    st.header("오늘 한도")
    lim = TRADE_CONFIG["한도"]
    today = __import__("datetime").date.today().isoformat()
    done = [r for r in guard.read_ledger(mode) if r.get("ok") and r.get("at", "").startswith(today)]
    bought = sum(r.get("amount_krw", 0) for r in done if r.get("side") == "BUY")
    st.write(f"주문 {len(done)} / {lim['하루_최대주문수']}건")
    st.progress(min(1.0, len(done) / lim["하루_최대주문수"]))
    st.write(f"매수 {bought:,.0f} / {lim['하루_최대매수액']:,}원")
    st.progress(min(1.0, bought / lim["하루_최대매수액"]))
    st.caption(f"1회 최대 {lim['1회_최대금액']:,}원 · 실거래 총투입 {lim['실거래_총투입상한']:,}원 · "
               f"달러 환산 {TRADE_CONFIG['환율_가정']:,}원 가정")

# ---------------- 브로커 준비 ----------------
is_live = mode == "toss_live"
if is_live:
    st.error("⚠️ 실거래 모드 — 승인하면 **진짜 돈**으로 토스에 주문이 나갑니다.")
else:
    st.info(f"🟢 {MODE_LABELS[mode]} — 진짜 돈은 움직이지 않아요.")

try:
    broker = get_broker(mode)
except Exception as e:
    st.error(f"브로커 준비 실패: {e}")
    st.stop()


def safe_prices(codes):
    try:
        return broker.prices(sorted(set(codes)))
    except Exception as e:
        st.warning(f"시세 조회 실패: {e}")
        return {}


def live_confirm(key):
    """실거래에서만: 진짜 돈 주문이라는 확인 체크. 모의에서는 항상 True."""
    return True if not is_live else st.checkbox("진짜 돈 주문임을 확인했어요", key=key)


tab_prop, tab_acct, tab_log, tab_manual = st.tabs(["📋 제안 승인", "💼 계좌", "🧾 주문 기록", "✍️ 직접 주문"])

# ---------------- 제안 승인 ----------------
with tab_prop:
    items = proposals.load()
    pending = [p for p in items if p["status"] == "pending"]
    st.subheader(f"대기 중인 제안 {len(pending)}건")
    st.caption("team.py(팀장 루프)가 매일 남긴 제안이에요. 수량·지정가를 고친 뒤 승인할 수 있어요.")
    now = safe_prices([p["code"] for p in pending])
    for p in pending:
        side_ko = "🔵 매수" if p["side"] == "BUY" else "🔴 매도"
        with st.container(border=True):
            c1, c2, c3, c4 = st.columns([3, 2, 2, 2])
            c1.markdown(f"**{side_ko} {p['code']}** · {p['trainer']}  \n"
                        f"근거: {p['reason'] or '-'}  \n팀장: {p['note'] or '-'}")
            cur = now.get(p["code"])
            unit = "원" if currency_of(p["code"]) == "KRW" else "$"
            c1.caption(f"제안가 {p['price']:,} {unit} · 현재가 {cur:,} {unit}" if cur else f"제안가 {p['price']:,} {unit}")
            qty = c2.number_input("수량", min_value=1, value=int(p["qty"]), step=1, key=f"q{p['id']}")
            price = c3.number_input("지정가", min_value=0.01, value=float(cur or p["price"]),
                                    key=f"p{p['id']}", format="%.2f")
            c3.caption(f"≈ {to_krw(qty * price, p['code'], TRADE_CONFIG['환율_가정']):,.0f}원")
            ok = live_confirm(f"c{p['id']}")
            if c4.button("승인", key=f"a{p['id']}", disabled=not ok, type="primary"):
                st.toast(proposals.execute(p["id"], broker, mode, qty=int(qty), price=price)); st.rerun()
            if c4.button("거절", key=f"r{p['id']}"):
                proposals.reject(p["id"]); st.rerun()
    if not pending:
        st.write("대기 중인 제안이 없어요.")
    st.subheader("최근 처리한 제안")
    st.dataframe([{k: p.get(k) for k in ("created", "trainer", "side", "code", "qty", "price", "status", "result")}
                  for p in reversed(items) if p["status"] != "pending"][:30], use_container_width=True)

# ---------------- 계좌 ----------------
with tab_acct:
    try:
        cash, pos = broker.cash(), broker.positions()
    except Exception as e:
        st.error(f"계좌 조회 실패: {e}"); cash, pos = {}, []
    cols = st.columns(max(1, len(cash)))
    for col, (cur, amt) in zip(cols, cash.items()):
        col.metric(f"주문 가능 현금 ({cur})", f"{amt:,.2f}" if cur == "USD" else f"{amt:,.0f}")
    live_px = {} if is_live else safe_prices([p.code for p in pos])
    rows = []
    for p in pos:
        last = p.last_price
        if last is None and p.code in live_px:       # 모의 장부는 원화 → 현재가도 원화로 환산
            last = to_krw(live_px[p.code], p.code, TRADE_CONFIG["환율_가정"])
        rows.append({"종목": p.code, "수량": p.qty, f"평균단가({p.currency})": round(p.avg_price, 2),
                     "현재가": round(last, 2) if last else None,
                     "평가손익%": round((last / p.avg_price - 1) * 100, 2) if last else None})
    st.subheader(f"보유 종목 {len(rows)}개")
    st.dataframe(rows, use_container_width=True)
    if not is_live:
        st.caption("모의 장부는 원화로 기록해요. 달러 종목은 환율 가정으로 환산한 값이에요.")

# ---------------- 주문 기록 ----------------
with tab_log:
    led = guard.read_ledger(mode)
    st.subheader(f"{mode} 주문 시도 {len(led)}건 (성공·실패 모두)")
    st.dataframe(list(reversed(led)), use_container_width=True)

# ---------------- 직접 주문 ----------------
with tab_manual:
    st.subheader("직접 주문 (연습용)")
    st.caption("직접 넣은 주문도 같은 관문(한도·비상정지·잠금)을 지나요. 지정가 주문만 가능해요.")
    with st.form("manual"):
        code = st.text_input("종목 (국내 6자리 코드 또는 미국 티커)", "005930").strip().upper()
        side = st.radio("방향", ["BUY", "SELL"], horizontal=True,
                        format_func=lambda s: "매수" if s == "BUY" else "매도")
        qty = st.number_input("수량", min_value=1, value=1, step=1)
        price = st.number_input("지정가 (0이면 현재가)", min_value=0.0, value=0.0, format="%.2f")
        confirmed = st.checkbox("진짜 돈 주문임을 확인했어요") if is_live else True
        if st.form_submit_button("주문 보내기", disabled=False):
            if not confirmed:
                st.warning("실거래 확인 체크가 필요해요.")
            else:
                px = price or safe_prices([code]).get(code)
                if not px:
                    st.error("현재가를 못 가져왔어요. 지정가를 직접 넣어 주세요.")
                else:
                    p = proposals.propose("수동", code, side, int(qty), float(px), "직접 주문")
                    st.success(proposals.execute(p["id"], broker, mode))
