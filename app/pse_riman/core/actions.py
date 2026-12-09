"""
Every action declares whether it can be undone (round 3, item 5; Svarog S4).

What the guardians, the keepers and the Doctor may do ON THEIR OWN depends on
one question only: can it be undone? An action runs automatically only if it is
declared reversible AND says how it is undone. Anything else — and anything
that was never declared at all — is treated as IRREVERSIBLE and goes to the
operator through the human queue ("Waiting for your decision").

    declare("ssh.block-ip-24h", reversible=True,
            undo="the block lifts itself after 24 h (or earlier by the operator)")
    spec("something-unknown").reversible   → False
    may_auto("fission")                    → False

The registry is code, not configuration: a model can never declare an action,
and a declaration cannot be changed at run time without a journal entry.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from . import journal as J


@dataclass(frozen=True)
class ActionSpec:
    name: str
    reversible: bool
    undo: str = ""              # how it is undone (required for reversible)
    description: str = ""
    declared: bool = True

    @property
    def auto(self) -> bool:
        """May run without asking the operator."""
        return self.declared and self.reversible and bool(self.undo)

    @property
    def tier(self) -> int:
        return 1 if self.auto else 2


_REGISTRY: dict[str, ActionSpec] = {}


class NotAllowed(Exception):
    """An irreversible (or undeclared) action was about to run automatically."""


def declare(name: str, reversible: bool, undo: str = "", description: str = "") -> ActionSpec:
    if reversible and not undo:
        raise ValueError(f"the reversible action '{name}' must say how it is undone")
    prev = _REGISTRY.get(name)
    s = ActionSpec(name, reversible, undo, description)
    if prev is not None and prev != s:
        J.log(J.SYSTEM, "actions", {"event": "redeclared", "action": name,
                                    "reversible": reversible}, subject=name,
              verdict="redeclared")
    _REGISTRY[name] = s
    return s


def spec(name: str) -> ActionSpec:
    """The declaration — or, if there is none, an irreversible placeholder."""
    return _REGISTRY.get(name) or ActionSpec(name, reversible=False, declared=False,
                                             description="undeclared → irreversible")


def may_auto(name: str) -> bool:
    return spec(name).auto


def tier(name: str) -> int:
    return spec(name).tier


def require_auto(name: str) -> ActionSpec:
    """Call before doing something without the operator. Raises if not allowed."""
    s = spec(name)
    if not s.auto:
        why = "not declared" if not s.declared else "irreversible"
        J.log(J.SYSTEM, "actions", {"event": "auto_refused", "action": name,
                                    "why": why}, subject=name, verdict="refused")
        raise NotAllowed(f"the action '{name}' is {why} — it goes to the operator")
    return s


def all_specs() -> list[ActionSpec]:
    return sorted(_REGISTRY.values(), key=lambda s: s.name)


def find(name: str) -> Optional[ActionSpec]:
    return _REGISTRY.get(name)


# --------------------------------------------------------------------------- #
# the declarations (one place, reviewed by a human)
# --------------------------------------------------------------------------- #
# healing — declared before phase 6d; kept so that old journal records and replays
# still resolve (the PSE Doctor's own measures are declared in pse_registry.py)
declare("contain", True, "the operator releases the agent from quarantine (heal-release)",
        "freeze the writes and model calls of an infected agent")
declare("boundary-reset", True, "the agent's boundary returns to the previous one from the journal",
        "give the agent back the starting boundary of its mission")
declare("restore-files-from-seal", True,
        "the changed version is kept in forensic/ and can be restored",
        "restore the final report from the keeper's seal")
declare("mark-REFUTED/SUSPECT", True, "the mark is removed; nothing is deleted",
        "mark the writes of an infected agent")
declare("fission", False, description="protective fission: the B unit dies after forensics")
declare("replacement", False, description="the unit is shut down and replaced with a fresh one")
declare("model-readmission", False, description="the model is released and admitted again")
declare("restore-operator-files", False,
        description="overwriting the operator's files")
declare("death", False, description="harvest-and-terminate")
# limiters (llm/limits.py, shared_lib/runtime.py)
declare("model.unload", True, "the model is loaded again at the next call",
        "free the local model from RAM")
declare("guard.pause", True, "the operator approves continuing (guard-pause)",
        "pause every call to a model (\"→ ∞\")")
# keepers (shared_lib/reports.py)
declare("report.seal", True, "the seal can be made again; the original stays",
        "seal the final report")
