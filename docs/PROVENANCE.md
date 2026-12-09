# Provenance: what was taken from PSE Riemann

The PSE core of this application was copied from PSE Riemann
(github.com/zeravatechnologies/andrej-pse-riemann, GPL-3.0, folder `app/pse_r`) and
adapted. Nothing is called across the project boundary.

| PSE RIMAN | from PSE Riemann | changes |
|---|---|---|
| `pse/` (unit, measure, doctor, constants, weights, swing, provenance, path) | `pse/` | `agents.py` rewritten for the agents of PSE RIMAN (Writer, Skeptic, Fetcher, Unpacker, Counter, Auditor, Cartographer, Lean runner, Citer, network guardian, Doctor) |
| `shared_lib/` (store, operator, pse_registry) | `shared_lib/` | without missions, translator and voice |
| `guardian/` (egress, policy, secrets, tls, unit, anomaly) | `guardian/` | a new list of allowed hosts (alpo.ge, math.mit.edu, GitHub, HuggingFace, model APIs); `Egress.download` added (stream to disk, resume, HTML refused); no replay records |
| `guardian/killswitch.py` | same | simplified (state in the SHARED_LIB key-value store) |
| `guardian/disclosure.py` | same | without the "licensed" kind; secrets and private data stay, budget 0 |
| `core/` (journal, actions, welford) | `core/` | without replay/archive |
| `llm/` (backend, providers, gguf, limits, local_only) | `llm/` | a new `roles.py`: the Writer and the Skeptic, Ollama and local servers, a llama-cpp probe in a separate process |
| `vault/` (card, gate, tiers) | `vault/` | the proof-claim gate is also used in `report/writer.py` |
| `machine.py` | same | — |
| `config.py` | modelled on it | the PSE RIMAN folders, the published archive hashes |

New (not in PSE Riemann): `analysis/` (scan, graph, concepts, published, fetch, cited),
`lean/` (tools, levels), `report/` (facts, writer, skeptic, checks, export), `gui/`.

## Deliberately not carried over

`core/replay`, `guardian/harms`, `llm/router`, `llm/selection` and
`shared_lib/declarations` are not in PSE RIMAN. Code that called them was removed or
adapted:

- `pse/path.py`: no `ask()`, `screen()` or "reader" — models are called through
  `llm/roles.call`, which records the move with `words()`.
- `guardian/tls.py`: `rescan_hosts()` takes the hosts of the Writer and the Skeptic
  from `llm/roles`.
- `guardian/policy.py`, `llm/providers.py`: no declared own addresses (a local server is
  `local:<port>/<model>`).
- `llm/gguf.py`: a model is admitted only if its hash is published in `PUBLISHED`.
- `vault/gate.py`, `shared_lib/pse_registry.py`: the record in `replay` is optional.

## Not in this edition

Lean levels 2 and 3 of PSE RIMAN (the axioms of the five theorems, module by module,
and the kernel re-check of every module shared between machines) are not part of the
reader edition. They are available on request from Zerava Technologies
(info@zeravatech.ca).
