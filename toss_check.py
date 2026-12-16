"""
toss_check.py - 토스 연결 점검 (읽기 전용 — 주문 함수는 부르지 않는다).
------------------------------------------------------------------
키를 .env에 넣은 뒤 가장 먼저 이걸 돌린다. 순서대로 확인하고, 어디서 막혔는지 알려 준다.
  ① 키 읽기 → ② 토큰 발급(계좌 목록 조회) → ③ 시세 → ④ 매수 가능 금액 → ⑤ 보유 종목

실행: python toss_check.py
"""

import sys

from broker.toss import make_client


def step(label, fn):
    try:
        out = fn()
        print(f"  ✅ {label}")
        return out
    except Exception as e:
        print(f"  ❌ {label}: {e}")
        return None


def main():
    print("토스 연결 점검 (읽기 전용, 주문 없음)")
    client = step("① 키 읽기·SDK 준비", make_client)
    if client is None:
        sys.exit(1)

    accounts = step("② 토큰 발급 + 계좌 목록", client.account.get_accounts)
    if accounts is None:
        print("   → client_id/secret, 허용 IP 등록(내 공인 IP)을 확인하세요.")
        sys.exit(1)
    for a in accounts:
        print(f"     계좌 accountSeq={a.get('accountSeq')} 종류={a.get('accountType')}")
    if client.account_seq is None:
        print("   → 위 accountSeq 값을 .env의 TOSS_ACCOUNT_SEQ에 넣고 다시 실행하세요.")
        sys.exit(0)

    prices = step("③ 시세(005930, AAPL)", lambda: client.market.get_prices(["005930", "AAPL"]))
    for p in prices or []:
        print(f"     {p.get('symbol')}: {p.get('lastPrice')} {p.get('currency')}")
    for cur in ("KRW", "USD"):
        bp = step(f"④ 매수 가능 금액({cur})", lambda: client.order.get_buying_power(currency=cur))
        if bp:
            print(f"     {bp.get('cashBuyingPower')} {cur}")
    h = step("⑤ 보유 종목", client.account.get_holdings)
    for it in (h or {}).get("items", []):
        print(f"     {it.get('symbol')} {it.get('quantity')}주 평균 {it.get('averagePurchasePrice')}")
    print("끝. 여기까지 ✅면 '토스 모의(toss_paper)' 모드를 쓸 수 있어요.")


if __name__ == "__main__":
    main()
