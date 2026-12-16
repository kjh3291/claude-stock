"""
broker/proposals.py - 제안 큐. "추천 우선 + 선택적 자동매매"(기획서 3.2)의 중심.
------------------------------------------------------------------
team.py(팀장 루프)가 '이거 사자/팔자'를 제안으로 남긴다 → 사람이 화면(app.py)에서 승인/거절.
모의 모드에서는 설정(모의_자동실행)에 따라 자동 체결할 수 있지만, 실거래는 항상 사람이 승인한다.

상태: pending(대기) → executed(체결/접수) | failed(관문·브로커에서 막힘) | rejected(사람이 거절)
"""

from __future__ import annotations

import json
import uuid
from datetime import datetime
from pathlib import Path

from broker import guard
from broker.base import round_price, to_krw
from broker.paper import atomic_write
from trade_config import TRADE_CONFIG

FILE = guard.STATE_DIR / "proposals.json"


def load() -> list[dict]:
    return json.loads(FILE.read_text(encoding="utf-8")) if FILE.exists() else []


def _save(items):
    atomic_write(FILE, json.dumps(items, ensure_ascii=False, indent=2))


def size_within_limit(code, price, wanted, cfg=TRADE_CONFIG):
    """제안 수량을 1회 한도 안으로 줄인다. 1주도 한도를 넘으면 1주로 두고(관문에서 이유와 함께 막힘)."""
    one = to_krw(price, code, cfg["환율_가정"])
    cap = int(cfg["한도"]["1회_최대금액"] // one) if one > 0 else 0
    return max(1, min(int(wanted), cap))


def propose(trainer, code, side, qty, price, reason="", note=""):
    """제안 한 건을 추가. 같은 날·같은 트레이너·같은 종목·같은 방향의 대기 제안이 있으면 새로 만들지 않는다."""
    items = load()
    today = datetime.now().date().isoformat()
    for p in items:
        if (p["status"] == "pending" and p["created"].startswith(today) and p["trainer"] == trainer
                and p["code"] == code and p["side"] == side):
            return p
    p = {"id": uuid.uuid4().hex[:12], "created": datetime.now().isoformat(timespec="seconds"),
         "trainer": trainer, "code": code, "side": side, "qty": int(qty), "price": float(price),
         "reason": reason, "note": note, "status": "pending", "result": ""}
    items.append(p)
    _save(items)
    return p


def _update(pid, **kw):
    items = load()
    for p in items:
        if p["id"] == pid:
            p.update(kw)
    _save(items)


def reject(pid):
    _update(pid, status="rejected", result="사람이 거절",
            decided=datetime.now().isoformat(timespec="seconds"))


def execute(pid, broker, mode, qty=None, price=None):
    """제안을 관문(guard)에 통과시킨 뒤 브로커로 보낸다. 결과 문장을 돌려준다."""
    p = next((x for x in load() if x["id"] == pid), None)
    if p is None or p["status"] != "pending":
        return "이미 처리됐거나 없는 제안이에요."
    qty = int(qty if qty is not None else p["qty"])
    price = round_price(p["code"], float(price if price is not None else p["price"]), p["side"])
    row = {"at": datetime.now().isoformat(timespec="seconds"), "mode": mode, "proposal": pid,
           "trainer": p["trainer"], "code": p["code"], "side": p["side"], "qty": qty, "price": price}
    try:
        row["amount_krw"] = guard.check(mode, broker, p["code"], p["side"], qty, price)
    except guard.GuardError as e:
        row.update(ok=False, message=f"관문: {e}")
        guard.write_ledger(mode, row)
        _update(pid, status="failed", result=row["message"])
        return row["message"]
    # client_order_id = 제안 id → 같은 제안을 두 번 눌러도 브로커가 중복을 거를 수 있게
    r = broker.place_order(p["code"], p["side"], qty, price, client_order_id=pid)
    row.update(ok=r.ok, message=r.message, order_id=r.order_id, filled_price=r.filled_price)
    guard.write_ledger(mode, row)
    _update(pid, status="executed" if r.ok else "failed", result=r.message,
            decided=row["at"], qty=qty, price=price)
    return r.message


def auto_run(broker, mode):
    """모의 모드에서만: 대기 제안을 전부 실행. 실거래면 아무것도 하지 않는다."""
    if broker.is_real or mode == "toss_live":
        return []
    return [(p["id"], execute(p["id"], broker, mode)) for p in load() if p["status"] == "pending"]
