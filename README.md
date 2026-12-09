# PSE RIMAN (reader edition)

A desktop tool for reading the Lean formalization that Levent Alpöge (with Claude)
claims proves the Riemann Hypothesis and GRH for Dirichlet L-functions (published
20 November 2026: a 4-page note at alpo.ge/remark.pdf and a Lean project of 175,187
files).

The application does **not** judge whether the Riemann Hypothesis is proved. It
downloads the published archive, checks that it is byte-identical to the published
one, measures it, and helps a person find their way through it. Every sentence it
writes carries a label:

- **[OURS]** — measured by this application on your computer, and repeatable;
- **[CITED]** — published by someone else, with a link;
- **[CLAIM]** — said by the author, confirmed by no one.

## What it does

1. **Download** the 14 archive parts and the note from alpo.ge (239 MB), through a
   network guard that talks only to an allowlist of hosts.
2. **Check** the sha256 of the joined archive against the published value. A
   mismatch is reported, never "fixed".
3. **Unpack** safely (about 1 GB) and **analyse** every Lean file as text: files,
   lines, declarations, the import graph from `Main.lean`, and every place that uses
   a risky construction (`sorry`, new axioms, `native_decide`, elaborator bypasses,
   compile-time code, …). Nothing is compiled or run in this step.
4. **Dependency tree**: open `Main.lean`, expand any module, see its declarations,
   the path from `Main.lean` to it, and its source (read only).
5. **Lean level 1**, in a sandbox (bubblewrap, no network): compile the author's
   `Statements.lean` with Mathlib only and check that the author's wording of the
   Riemann Hypothesis is the same proposition as Mathlib's (`rfl`).
6. **Report**: a text for a human, built from the measured facts. Optionally a
   local or online model (the **Writer**) may rephrase it paragraph by paragraph and
   a different model (the **Skeptic**) attacks every rephrased paragraph. The **Gate**
   removes any sentence with a number that is not in the facts or that claims the
   Riemann Hypothesis is proved, and checks every rewrite for changed numbers, lost
   hedges, flipped negations and stronger words. Without any model, the report is
   written from templates.

Levels 2 and 3 of PSE RIMAN (the axioms of the five theorems computed module by
module, and the kernel re-check of every module shared between machines) are **not
part of this edition**. They are available on request from Zerava Technologies
(info@zeravatech.ca).

## Requirements

- Linux, Python 3.10 or newer, `git`, `curl`
- `bubblewrap` (`sudo apt install bubblewrap`) — Lean never runs outside a sandbox
- about 2 GB of disk for the archive and the analysis; about 8 GB more for Lean level 1
- optional: a local model (GGUF through llama-cpp or Ollama) or an API key for an
  online model, if you want the Writer and the Skeptic

## Install and run

```bash
git clone https://github.com/zeravatechnologies/pse-riman-reader.git "PSE RIMAN"
cd "PSE RIMAN/app"
./setup.sh        # once: Python environment in app/.venv, Lean through elan in tools/
./run.sh          # the window
```

`./run.sh --selftest` checks the installation without a window. The report can also
be made without a window: `.venv/bin/python report_cli.py all` (see the top of
`report_cli.py`).

Everything the application downloads or makes stays inside the folder it was cloned
into (`data/`, `tools/`, `work/`, `vault/`). Before every download it says what, from
where, and how big.

## Tests

```bash
cd app && .venv/bin/python -m pytest tests
```

## Licence

GPL-3.0 (see `LICENSE`). The formalization itself is published by its author under
Apache-2.0 (github.com/leanprover-community/riemann-hypothesis); this application does
not contain it, it downloads it.

Papers and module cards written with this tool by students in Zerava's reading
programme are published in github.com/zeravatechnologies/riman-reading-room under
CC-BY-4.0.

## Origin

Written by Andrej Ristić (Zerava Technologies Inc., Toronto), with Claude. The PSE
core comes from PSE Riemann; see `docs/PROVENANCE.md`.
