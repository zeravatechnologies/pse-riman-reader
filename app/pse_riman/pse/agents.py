"""
Every agent of PSE RIMAN as a PSE unit [rules 1, 9, 21]: the mission
{state, action, outcome}, the lifespan and the domain SHARED_LIB writes into
each unit's Core at instantiation.

Lifespans: guardians, seal keepers and the Doctor have an OPEN lifespan; the
mission agent is a first-contact unit (open while its mission is open); every
other agent gets N_max = 1000 moves (INITIAL). Chat and the SHARED_LIB voice
are reactive (§2 would give N_max/100 — see the design notes), and take 1000 too.
When a unit's life ends, SHARED_LIB instantiates its successor (next
generation), which inherits its organelles at 0.70.
"""
from __future__ import annotations

from ..pse import constants as K
from ..pse.unit import Mission

# agent key → (mission, n_max, domain, uses_model, splittable)
AGENTS = {
    # with a model
    "writer": (Mission("measured and cited findings about the Lean archive", "writes text for a human",
                       "a text in which every number exists in the facts and every claim has a label"),
               K.N_MAX_DEFAULT, "texts", True, False),
    "skeptic": (Mission("the Writer's text", "attacks claims",
                        "the text's weaknesses are said before the operator sees it"),
                K.N_MAX_DEFAULT, "checking", True, False),
    # without a model
    "fetcher": (Mission("the 14 archive parts and remark.pdf", "downloads through the Guardian",
                        "files whose hashes match the published ones"),
                K.N_MAX_DEFAULT, "download", False, False),
    "unpacker": (Mission("the checked archive", "unpacks safely",
                         "a source tree without symlinks or paths outside the folder"),
                 K.N_MAX_DEFAULT, "unpacking", False, False),
    "counter": (Mission("the Lean source files", "counts and parses",
                        "an inventory in the database, comparable with the published numbers"),
                K.N_MAX_DEFAULT, "analysis", False, False),
    "auditor": (Mission("the Lean source files", "looks for risky constructions",
                        "a list of every place that bypasses a check"),
                K.N_MAX_DEFAULT, "analysis", False, False),
    "cartographer": (Mission("imports and names", "draws the dependency graph and the concept map",
                             "the path from Main.lean to every module, the notions of the note"),
                     K.N_MAX_DEFAULT, "analysis", False, False),
    "lean-runner": (Mission("Lean tools and caches", "runs Lean in the sandbox",
                            "level 1 results with output, time and hash"),
                    K.N_MAX_DEFAULT, "lean", False, True),
    "worker": (Mission("batches of modules (not in this edition)", "checks with the kernel",
                       "every batch done once"),
               None, "work", False, True),
    "citer": (Mission("published checks (Sutherland, leanprover-community)",
                      "saves and cites", "CITED cards with link, date and snapshot hash"),
              K.N_MAX_DEFAULT, "citations", False, False),
    "net-guardian": (Mission("the application's network traffic", "defends",
                             "integrity kept"), None, "network", False, False),
    "doctor": (Mission("the units of the swarm", "examines and heals",
                       "a healthy swarm; measures go to the operator"), None, "swarm", False, False),
    "lab": (Mission("laboratory", "test unit", "checking the core"), 50,
            "laboratory", False, True),
}

LABELS = {"writer": "Writer", "skeptic": "Skeptic", "fetcher": "Fetcher",
             "unpacker": "Unpacker", "counter": "Counter", "auditor": "Auditor",
             "cartographer": "Cartographer", "lean-runner": "Lean runner",
             "worker": "Worker (batches)", "citer": "Citer",
             "net-guardian": "network guardian", "doctor": "Doctor", "lab": "test unit"}


def define_all(lib) -> None:
    from ..shared_lib.pse_registry import AgentSpec
    for key, (m, n, dom, model, split) in AGENTS.items():
        lib.define(AgentSpec(key, m, n, dom, model, splittable=split))
