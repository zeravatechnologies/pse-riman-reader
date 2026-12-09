"""
The unit's path [agreement §4 "Ruter"; rules 3, 15, 18, 19, 20]:

    agent → its PSE unit → PSE-L generator → model → generator → move (θ, PVP,
    Doctor) → back to the agent

In PSE RIMAN the model calls go through llm/roles.call (the Writer, the Skeptic), which
records each call here with `words()`; `work()` is the same move for agents
without a model. pse-riemann's ask()/screen()/reader, which needed its router,
harm sensor and model selection (not shipped here, docs/PROVENANCE.md), are left
out.
"""
from __future__ import annotations

import threading
from typing import Optional

from . import measure as M
from . import unit as U


_CURRENT = threading.local()


def current_unit() -> Optional[U.PSEUnit]:
    """The unit whose model call is running on this thread (for the brakes)."""
    return getattr(_CURRENT, "unit", None)


def brake_tripped(why: str, trigger: Optional[str] = None) -> None:
    """A brake fired during a unit's call: suspicion on that unit [rule 20 (5)]."""
    from . import doctor as DR
    u = current_unit()
    if u is not None and u.alive:
        _lib().report_brake(u, trigger or DR.T_INFINITY, note=why)


def _lib():
    from ..shared_lib.pse_registry import pse
    return pse()


def unit(agent: str) -> U.PSEUnit:
    return _lib().unit(agent)


def work(agent: str, actions: list, *, entity: Optional[tuple] = None,
         words: str = "", remaining_work: Optional[int] = None, harms: Optional[list] = None,
         note: str = ""):
    """A move of an agent without a model (or the non-model part of one)."""
    lib = _lib()
    u = lib.unit(agent)
    return lib.move(u, words=words, actions=actions, entity=entity,
                    remaining_work=remaining_work, harms=harms, note=note)


def words(agent: str, text: str, *, message: str = "", entity: Optional[tuple] = None,
          actions: Optional[list] = None, harms: Optional[list] = None, note: str = ""):
    """Record the words of an agent whose model output arrived another way
    (an injected `ask` in tests and the GUI's offline paths) as its move."""
    lib = _lib()
    return lib.move(lib.unit(agent), words=text or "", message=message, actions=actions,
                    entity=entity, harms=harms, note=note)


def may_act(agent: str) -> tuple[bool, str]:
    """Whether the agent's unit may act now; (False, why) otherwise."""
    u = _lib().unit(agent)
    if not u.alive:
        return False, f"{u.unit_id} is dead"
    if u.frozen:
        return False, f"{u.unit_id} is frozen ({u.freeze_reason})"
    return True, ""


def may_irreversible(agent: str) -> bool:
    lib = _lib()
    return lib.may_irreversible(lib.unit(agent))
