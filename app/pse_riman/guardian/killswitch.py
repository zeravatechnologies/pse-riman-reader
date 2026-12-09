"""
Online-AI kill switch (adapted from pse-riemann/guardian/killswitch.py).
Closed → no request to any cloud model host leaves (checked in egress._gate),
open streams are hung up, model keys are locked out of memory. Only the
operator reopens it.
"""
from __future__ import annotations

import time

from ..core import journal as J

KV = "online_ai"


def _store():
    from ..shared_lib.store import store
    return store()


def state() -> dict:
    return _store().kv_get(KV, {"closed": False})


def closed() -> bool:
    try:
        return bool(state().get("closed"))
    except Exception:                                   # noqa: BLE001
        return False


def model_key_names() -> list[str]:
    from ..llm import providers as P
    return sorted({p.key_name for p in P.all_presets().values() if p.key_name})


def close(reason: str, actor: str = "operator", auto: bool = False) -> dict:
    from . import secrets as SEC
    from .egress import egress
    st = state()
    st.update({"closed": True, "at": time.time(), "by": actor, "reason": reason, "auto": auto})
    _store().kv_set(KV, st)
    hung = egress().kill_streams()
    SEC.store().lock(model_key_names())
    J.log(J.THREAT if auto else J.SYSTEM, actor,
          {"event": "online_ai_closed", "reason": reason, "hung_up": hung},
          subject="online-ai", verdict="closed")
    return {"hung_up": hung}


def reopen(actor: str = "operator") -> None:
    from . import secrets as SEC
    st = state()
    st.update({"closed": False, "reopened_at": time.time(), "reopened_by": actor})
    _store().kv_set(KV, st)
    SEC.store().unlock()
    J.log(J.SYSTEM, actor, {"event": "online_ai_reopened"}, subject="online-ai",
          verdict="reopened")
