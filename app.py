"""
app.py - 주문 관제 화면 (Streamlit). 오늘 루프 실행 · 제안 승인 · 체결 확인 · 계좌 · 주문 기록 · 비상정지.
------------------------------------------------------------------
실행:  python -m streamlit run app.py      → 브라우저에서 http://localhost:8501
       (맥은 폴더의 'START_mac.command'를 더블클릭해도 된다)

- 모드는 왼쪽에서 고른다. 실거래(toss_live)는 잠금 해제 환경변수가 있을 때만 목록에 나온다.
- 모든 주문은 broker/guard.py 관문(한도·비상정지·잠금)을 거친다. 화면은 버튼만 제공할 뿐이다.
"""

from __future__ import annotations

import html
import os
import subprocess
import sys
from datetime import date
from pathlib import Path

import streamlit as st

from broker import get_broker, guard, proposals
from broker.base import OPEN_STATES, currency_of, to_krw
from broker.toss import load_env
from trade_config import TRADE_CONFIG, MODES, MODE_LABELS

HERE = Path(__file__).resolve().parent
load_env()
st.set_page_config(page_title="AI 트레이너", page_icon="📈", layout="centered")

# ---------------- 스타일 (토스 느낌: 연회색 바탕 + 흰 카드 + 큰 숫자 + 파란 버튼) ----------------
CSS = """
<link rel="stylesheet" href="https://cdn.jsdelivr.net/gh/orioncactus/pretendard@v1.3.9/dist/web/static/pretendard.min.css">
<style>
:root { --blue:#3182F6; --blue-d:#1B64DA; --red:#F04452; --ink:#191F28; --sub:#8B95A1; --line:#E5E8EB; --bg:#F2F4F6; }
html, body, [class*="css"], .stApp, button, input, textarea {
  font-family: Pretendard, -apple-system, BlinkMacSystemFont, "Apple SD Gothic Neo", "Malgun Gothic", sans-serif !important; }
.stApp { background: var(--bg); }
#MainMenu, footer, header [data-testid="stToolbar"], .stDeployButton, [data-testid="stDecoration"] { display:none !important; }
.block-container { padding-top: 3.4rem; max-width: 760px; }
header[data-testid="stHeader"] { background: transparent; }
h1, h2, h3 { color: var(--ink); letter-spacing: -0.02em; }

/* 카드 */
.card { background:#fff; border-radius:20px; padding:22px 24px; margin:0 0 12px; box-shadow:0 1px 2px rgba(0,0,0,.03); }
.card .label { color:var(--sub); font-size:14px; font-weight:500; }
.card .big { color:var(--ink); font-size:34px; font-weight:700; letter-spacing:-0.03em; margin-top:4px; }
.card .chg { font-size:15px; font-weight:600; margin-top:2px; }
.up { color: var(--red); } .down { color: var(--blue); } .flat { color: var(--sub); }
.pill { display:inline-block; padding:5px 11px; border-radius:999px; font-size:13px; font-weight:600; }
.pill.safe { background:#E8F3FF; color:var(--blue-d); } .pill.live { background:#FFEEEE; color:var(--red); }
.pill.gray { background:#F2F4F6; color:#4E5968; }
.topbar { display:flex; justify-content:space-between; align-items:center; margin-bottom:14px; }
.brand { font-size:22px; font-weight:800; color:var(--ink); letter-spacing:-0.03em; }
.section { font-size:19px; font-weight:700; color:var(--ink); margin:22px 4px 10px; }

/* 목록 줄 (보유 종목·주문) */
.row { display:flex; align-items:center; padding:13px 0; border-bottom:1px solid #F2F4F6; }
.row:last-child { border-bottom:none; }
.ava { width:40px; height:40px; border-radius:50%; background:#F2F4F6; display:flex; align-items:center;
       justify-content:center; font-weight:700; color:#4E5968; font-size:13px; margin-right:12px; flex:none; }
.row .main { flex:1; min-width:0; }
.row .t1 { color:var(--ink); font-weight:600; font-size:16px; }
.row .t2 { color:var(--sub); font-size:13px; margin-top:2px; white-space:nowrap; overflow:hidden; text-overflow:ellipsis; }
.row .right { text-align:right; }
.row .r1 { color:var(--ink); font-weight:600; font-size:16px; }
.row .r2 { font-size:13px; font-weight:600; margin-top:2px; }
.empty { color:var(--sub); text-align:center; padding:26px 0; font-size:15px; }

/* 제안 카드 */
.prop-h { display:flex; align-items:center; gap:10px; }
.prop-title { font-size:20px; font-weight:700; color:var(--ink); letter-spacing:-0.02em; }
.prop-sub { color:#4E5968; font-size:14px; margin-top:8px; line-height:1.55; }
.prop-sub b { color:var(--ink); font-weight:600; }

/* 버튼: 파란 주버튼 + 회색 보조버튼, 둥글게 */
.stButton > button, .stFormSubmitButton > button { border-radius:14px !important; font-weight:600 !important;
  padding:.62rem 1rem !important; border:none !important; width:100%; font-size:15px !important; }
.stButton > button[kind="primary"], [data-testid="stBaseButton-primary"], .stFormSubmitButton > button {
  background:var(--blue) !important; color:#fff !important; }
.stButton > button[kind="primary"]:hover, [data-testid="stBaseButton-primary"]:hover { background:var(--blue-d) !important; }
.stButton > button[kind="secondary"], [data-testid="stBaseButton-secondary"] { background:#F2F4F6 !important; color:#4E5968 !important; }
.stButton > button:disabled { opacity:.45; }

/* 탭을 알약 모양으로 */
.stTabs [data-baseweb="tab-list"] { gap:6px; background:#fff; padding:6px; border-radius:16px; }
.stTabs [data-baseweb="tab"] { border-radius:12px; padding:8px 14px; height:auto; color:#4E5968; font-weight:600; }
.stTabs [aria-selected="true"] { background:#F2F4F6; color:var(--ink) !important; }
.stTabs [data-baseweb="tab-highlight"], .stTabs [data-baseweb="tab-border"] { display:none; }

/* 입력칸·테두리 컨테이너 */
[data-testid="stNumberInput"] input, [data-testid="stTextInput"] input { border-radius:12px !important; }
[class*="st-key-prop_"] { background:#fff; border-radius:20px; padding:20px 22px 18px; margin-bottom:12px; }
section[data-testid="stSidebar"] { background:#fff; }
</style>
"""
# 빈 줄이 있으면 마크다운이 <style> 블록을 끊어 CSS가 글자로 찍힌다 → 빈 줄·주석 줄 제거 후 주입
st.markdown("\n".join(l for l in CSS.splitlines() if l.strip() and not l.strip().startswith("/*")),
            unsafe_allow_html=True)

esc = lambda s: html.escape(str(s or ""))
TRAINER_ICON = {"마라토너": "🏃", "스프린터": "⚡", "파이오니어": "🧭", "수동": "✍️"}


def money(v, cur="KRW"):
    return f"${v:,.2f}" if cur == "USD" else f"{v:,.0f}원"


def chg_class(x):
    return "up" if x > 0 else "down" if x < 0 else "flat"


# ---------------- 왼쪽: 모드 · 오늘 루프 · 비상정지 · 한도 ----------------
with st.sidebar:
    st.markdown('<div class="section" style="margin-top:0">모드</div>', unsafe_allow_html=True)
    allowed = [m for m in MODES if m != "toss_live" or guard.live_unlocked()]
    default = TRADE_CONFIG["모드"] if TRADE_CONFIG["모드"] in allowed else "paper"
    mode = st.radio("주문을 어디로 보낼까요?", allowed, index=allowed.index(default),
                    format_func=lambda m: MODE_LABELS[m], label_visibility="collapsed")
    if not guard.live_unlocked():
        st.caption("🔒 실거래는 잠겨 있어요 (토스-연결-가이드.md 6장)")
    if mode != TRADE_CONFIG["모드"]:
        st.caption(f"ℹ️ team.py 자동 체결은 trade_config.py의 모드(`{TRADE_CONFIG['모드']}`)를 따라요.")

    st.markdown('<div class="section">오늘 루프</div>', unsafe_allow_html=True)
    n_scan = st.slider("스크리너가 훑을 종목 수", 10, 80, 20, step=10,
                       help="많을수록 오래 걸려요. 팀장(Claude) 분석까지 몇 분 걸릴 수 있어요.")
    run_loop = st.button("▶ 오늘 루프 실행", type="primary",
                         help="team.py를 실행해요: 스크리너 → 팀장 분석 → 규칙 판단 → 제안 (같은 날 두 번 돌려도 중복 없음)")

    st.markdown('<div class="section">비상정지</div>', unsafe_allow_html=True)
    if guard.stopped():
        st.error("🛑 정지 중 — 어떤 주문도 나가지 않아요")
        if st.button("정지 해제"):
            guard.set_stop(False); st.rerun()
    elif st.button("🛑 모든 주문 즉시 정지"):
        guard.set_stop(True); st.rerun()

    st.markdown('<div class="section">오늘 한도</div>', unsafe_allow_html=True)
    lim = TRADE_CONFIG["한도"]
    today = date.today().isoformat()
    done = [r for r in guard.read_ledger(mode)
            if r.get("ok") and not r.get("event") and r.get("at", "").startswith(today)]
    bought = sum(r.get("amount_krw", 0) for r in done if r.get("side") == "BUY")
    st.caption(f"주문 {len(done)} / {lim['하루_최대주문수']}건")
    st.progress(min(1.0, len(done) / lim["하루_최대주문수"]))
    st.caption(f"매수 {bought:,.0f} / {lim['하루_최대매수액']:,}원")
    st.progress(min(1.0, bought / lim["하루_최대매수액"]))
    st.caption(f"1회 최대 {lim['1회_최대금액']:,}원 · 실거래 총투입 {lim['실거래_총투입상한']:,}원 · "
               f"달러 {TRADE_CONFIG['환율_가정']:,}원 가정")

# ---------------- 상단 ----------------
is_live = mode == "toss_live"
pill = ('<span class="pill live">⚠️ 실거래 · 진짜 돈</span>' if is_live
        else f'<span class="pill safe">모의 · {esc(MODE_LABELS[mode].split(" (")[0])}</span>')
st.markdown(f'<div class="topbar"><div class="brand">AI 트레이너</div>{pill}</div>', unsafe_allow_html=True)
if guard.stopped():
    st.error("🛑 비상정지 중이에요. 왼쪽에서 해제하기 전엔 어떤 주문도 나가지 않아요.")

# ---------------- 오늘 루프 실행 (team.py) ----------------
if run_loop:
    with st.status("오늘 루프 실행 중… (스크리너 → 팀장 분석 → 판단 → 제안)", expanded=True) as box:
        out = st.empty(); lines = []
        # Windows는 기본 출력 인코딩이 cp949라 한글·이모지 출력에서 멈출 수 있다 → 자식 프로세스를 UTF-8로 고정
        env = {**os.environ, "PYTHONIOENCODING": "utf-8", "PYTHONUTF8": "1"}
        proc = subprocess.Popen([sys.executable, "-u", str(HERE / "team.py"), str(n_scan)], cwd=HERE, env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
                                encoding="utf-8", errors="replace")
        for line in proc.stdout:
            lines.append(line.rstrip()); out.code("\n".join(lines[-40:]), language=None)
        ok = proc.wait() == 0
        box.update(label="오늘 루프 완료" if ok else "오늘 루프 실패 — 아래 기록 확인",
                   state="complete" if ok else "error", expanded=not ok)

try:
    broker = get_broker(mode)
except Exception as e:
    st.error(f"브로커 준비 실패: {e}")
    st.stop()


def safe_prices(codes):
    try:
        return broker.prices(sorted(set(codes))) if codes else {}
    except Exception as e:
        st.warning(f"시세 조회 실패: {e}")
        return {}


# 실거래: 화면을 열 때마다 체결 확인
sync_msgs = []
if is_live and proposals.open_orders(mode):
    sync_msgs = proposals.sync(broker, mode)

# ---------------- 자산 요약 카드 ----------------
try:
    cash, pos = broker.cash(), broker.positions()
except Exception as e:
    st.error(f"계좌 조회 실패: {e}"); cash, pos = {}, []
px = {} if is_live else safe_prices([p.code for p in pos])
rows = []
for p in pos:
    last = p.last_price
    if last is None and p.code in px:          # 모의 장부는 원화 → 현재가도 원화로 환산
        last = to_krw(px[p.code], p.code, TRADE_CONFIG["환율_가정"])
    rows.append((p, last))

if is_live:
    krw = cash.get("KRW", 0.0)
    st.markdown(f'<div class="card"><div class="label">주문 가능 금액</div><div class="big">{money(krw)}</div>'
                f'<div class="chg flat">달러 {money(cash.get("USD", 0.0), "USD")}</div></div>', unsafe_allow_html=True)
else:
    held_val = sum(p.qty * (last or p.avg_price) for p, last in rows)
    total = cash.get("KRW", 0.0) + held_val
    start = TRADE_CONFIG["모의_시작자금"]
    pnl = total - start
    st.markdown(f'<div class="card"><div class="label">내 모의 자산</div><div class="big">{money(total)}</div>'
                f'<div class="chg {chg_class(pnl)}">{"+" if pnl > 0 else ""}{pnl:,.0f}원 '
                f'({pnl / start * 100:+.2f}%)</div>'
                f'<div class="label" style="margin-top:12px">현금 {money(cash.get("KRW", 0.0))} · '
                f'주식 {money(held_val)}</div></div>', unsafe_allow_html=True)

tab_prop, tab_acct, tab_log, tab_manual = st.tabs(["제안", "보유", "주문 기록", "직접 주문"])


def live_confirm(key):
    """실거래에서만: 진짜 돈 주문이라는 확인 체크. 모의에서는 항상 True."""
    return True if not is_live else st.checkbox("진짜 돈 주문임을 확인했어요", key=key)


# ---------------- 제안 ----------------
with tab_prop:
    items = proposals.load()
    pending = [p for p in items if p["status"] == "pending"]
    st.markdown(f'<div class="section">팀장 제안 {len(pending)}건</div>', unsafe_allow_html=True)
    if not pending:
        st.markdown('<div class="card empty">아직 제안이 없어요.<br>왼쪽 <b>▶ 오늘 루프 실행</b>을 눌러 보세요.</div>',
                    unsafe_allow_html=True)
    now = safe_prices([p["code"] for p in pending])
    for p in pending:
        buy = p["side"] == "BUY"
        cur = now.get(p["code"])
        cy = currency_of(p["code"])
        with st.container(key=f"prop_{p['id']}"):      # key → CSS 클래스 st-key-prop_… 로 흰 카드
            st.markdown(
                f'<div class="prop-h"><div class="ava">{TRAINER_ICON.get(p["trainer"], "🤖")}</div>'
                f'<div><div class="label" style="color:#8B95A1;font-size:13px">{esc(p["trainer"])}</div>'
                f'<div class="prop-title">{esc(p["code"])} <span class="{"up" if buy else "down"}">'
                f'{p["qty"]}주 {"사기" if buy else "팔기"}</span></div></div></div>'
                f'<div class="prop-sub"><b>근거</b> {esc(p["reason"]) or "-"}<br><b>팀장</b> {esc(p["note"]) or "-"}<br>'
                f'<b>가격</b> 제안 {money(p["price"], cy)}' + (f' · 지금 {money(cur, cy)}' if cur else "") + '</div>',
                unsafe_allow_html=True)
            c1, c2 = st.columns(2)
            qty = c1.number_input("수량", min_value=1, value=int(p["qty"]), step=1, key=f"q{p['id']}")
            price = c2.number_input("지정가", min_value=0.01, value=float(cur or p["price"]),
                                    key=f"p{p['id']}", format="%.2f")
            st.caption(f"주문 금액 약 {to_krw(qty * price, p['code'], TRADE_CONFIG['환율_가정']):,.0f}원")
            ok = live_confirm(f"c{p['id']}")
            b1, b2 = st.columns([2, 1])
            if b1.button("승인", key=f"a{p['id']}", disabled=not ok, type="primary", use_container_width=True):
                st.toast(proposals.execute(p["id"], broker, mode, qty=int(qty), price=price)); st.rerun()
            if b2.button("거절", key=f"r{p['id']}", use_container_width=True):
                proposals.reject(p["id"]); st.rerun()

    # 체결 대기 (실거래)
    opened = proposals.open_orders(mode, proposals.load())
    if is_live:
        st.markdown(f'<div class="section">체결 대기 {len(opened)}건</div>', unsafe_allow_html=True)
        if st.button("🔄 체결 확인"):
            for m in proposals.sync(broker, mode) or ["변화 없음"]:
                st.toast(m)
            st.rerun()
        for m in sync_msgs:
            st.info(m)
        body = "".join(
            f'<div class="row"><div class="ava">{esc(o["code"][:4])}</div><div class="main">'
            f'<div class="t1">{esc(o["code"])} {"매수" if o["side"] == "BUY" else "매도"}</div>'
            f'<div class="t2">{esc(o.get("broker_status") or "접수")} · {esc(o.get("decided", ""))}</div></div>'
            f'<div class="right"><div class="r1">{int(o.get("filled_qty") or 0)}/{o["qty"]}주</div>'
            f'<div class="r2 flat">지정가 {money(o["price"], currency_of(o["code"]))}</div></div></div>'
            for o in opened) or '<div class="empty">체결을 기다리는 주문이 없어요</div>'
        st.markdown(f'<div class="card">{body}</div>', unsafe_allow_html=True)

    st.markdown('<div class="section">최근 처리</div>', unsafe_allow_html=True)
    STATE_KO = {"filled": ("체결", "up"), "submitted": ("접수", "flat"), "partial": ("일부 체결", "flat"),
                "canceled": ("취소", "flat"), "rejected": ("거부", "down"), "failed": ("막힘", "down"),
                "declined": ("거절함", "flat")}
    recent = [p for p in reversed(items) if p["status"] != "pending"][:15]
    body = "".join(
        f'<div class="row"><div class="ava">{TRAINER_ICON.get(p["trainer"], "🤖")}</div><div class="main">'
        f'<div class="t1">{esc(p["code"])} {p["qty"]}주 {"매수" if p["side"] == "BUY" else "매도"}</div>'
        f'<div class="t2">{esc(p.get("result"))}</div></div>'
        f'<div class="right"><div class="r1 {STATE_KO.get(p["status"], (p["status"], "flat"))[1]}">'
        f'{STATE_KO.get(p["status"], (p["status"], ""))[0]}</div>'
        f'<div class="r2 flat">{esc(p.get("decided", p["created"]))[5:16]}</div></div></div>'
        for p in recent) or '<div class="empty">아직 처리한 주문이 없어요</div>'
    st.markdown(f'<div class="card">{body}</div>', unsafe_allow_html=True)

# ---------------- 보유 ----------------
with tab_acct:
    st.markdown(f'<div class="section">보유 종목 {len(rows)}개</div>', unsafe_allow_html=True)
    body = ""
    for p, last in rows:
        cy = p.currency
        val = p.qty * (last or p.avg_price)
        r = (last / p.avg_price - 1) * 100 if last else 0.0
        body += (f'<div class="row"><div class="ava">{esc(p.code[:4])}</div><div class="main">'
                 f'<div class="t1">{esc(p.code)}</div><div class="t2">{p.qty}주 · 평균 {money(p.avg_price, cy)}</div></div>'
                 f'<div class="right"><div class="r1">{money(val, cy)}</div>'
                 f'<div class="r2 {chg_class(r)}">{r:+.2f}%</div></div></div>')
    st.markdown(f'<div class="card">{body or "<div class=empty>보유한 종목이 없어요</div>"}</div>',
                unsafe_allow_html=True)
    if not is_live:
        st.caption("모의 장부는 원화로 기록해요. 달러 종목은 환율 가정으로 환산한 값이에요.")

# ---------------- 주문 기록 ----------------
with tab_log:
    led = guard.read_ledger(mode)
    st.markdown(f'<div class="section">주문 시도 {len(led)}건</div>', unsafe_allow_html=True)
    st.caption("성공·실패·체결 확인을 모두 기록해요. 막힌 주문은 이유가 함께 남아요.")
    st.dataframe(list(reversed(led)), use_container_width=True, hide_index=True)

# ---------------- 직접 주문 ----------------
with tab_manual:
    st.markdown('<div class="section">직접 주문</div>', unsafe_allow_html=True)
    st.caption("직접 넣은 주문도 같은 관문(한도·비상정지·잠금)을 지나요. 지정가 주문만 가능해요.")
    with st.form("manual"):
        code = st.text_input("종목 (국내 6자리 코드 또는 미국 티커)", "005930").strip().upper()
        side = st.radio("방향", ["BUY", "SELL"], horizontal=True,
                        format_func=lambda s: "사기" if s == "BUY" else "팔기")
        c1, c2 = st.columns(2)
        qty = c1.number_input("수량", min_value=1, value=1, step=1)
        price = c2.number_input("지정가 (0이면 지금 가격)", min_value=0.0, value=0.0, format="%.2f")
        confirmed = st.checkbox("진짜 돈 주문임을 확인했어요") if is_live else True
        if st.form_submit_button("주문 보내기"):
            if not confirmed:
                st.warning("실거래 확인 체크가 필요해요.")
            else:
                px1 = price or safe_prices([code]).get(code)
                if not px1:
                    st.error("현재가를 못 가져왔어요. 지정가를 직접 넣어 주세요.")
                else:
                    p = proposals.propose("수동", code, side, int(qty), float(px1), "직접 주문")
                    st.success(proposals.execute(p["id"], broker, mode))
