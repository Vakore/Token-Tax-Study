# The Code Token Tax — measurement toolkit

Code for the CSCI 680 project *"The Code Token Tax: Language Verbosity or Tokenizer
Fragmentation?"*. It builds a parallel corpus of equivalent programs, counts tokens under
8 pinned tokenizers (9 with Claude), splits each language's premium over Python into
**verbosity** (more lexical units) × **fragmentation** (more tokens per unit), and runs the
RQ3 retraining experiment (18 byte-level BPE tokenizers).

```
P[l,t] = T[l,t]/T[py,t] = (L[l]/L[py]) × ((T/L)[l,t] / (T/L)[py,t])
                           verbosity       fragmentation
```

> **Running on the Zephyrus G14?** Follow [docs/RUN_ON_G14.md](docs/RUN_ON_G14.md) step by step.
> Specs, timings and expected numbers from the development run: [docs/REFERENCE_RUN.md](docs/REFERENCE_RUN.md);
> its outputs are in `reference_results/`.

---

## 1. Setup (Windows 11 → WSL2 Ubuntu 24.04)

**On Windows** (elevated PowerShell, once):

```powershell
Set-ExecutionPolicy -Scope Process Bypass; .\setup\windows_setup.ps1
```

This installs WSL2 + Ubuntu 24.04 and writes a `.wslconfig` (12 GB RAM). If it asks you to
reboot, reboot, open "Ubuntu 24.04" once to create your user, and run it again.

**In Ubuntu.** Copy the project into the Linux filesystem (`~/`, not `/mnt/c`: I/O there is about 10× slower):

```bash
cp -r /mnt/c/Users/<you>/Downloads/token-tax ~/token-tax && cd ~/token-tax
```

```bash
bash setup/install_wsl.sh
```

```bash
source .venv/bin/activate && python -m tokentax doctor
```

The installer sets up Python 3.12 venv + pinned packages, and every formatter: black,
google-java-format, prettier (+ PHP plugin), clang-format, gofmt, rustfmt, csharpier, rufo,
ktlint, ocamlformat (via opam, ~10 min), ormolu, raco fmt. It is idempotent; rerun it if a step
fails. Options: `--python` (venv only — enough for tokenizers/analysis), `--no-ocaml`.
`doctor` should print `ok` for every formatter, grammar and tokenizer.

**Plain VM or Linux box:** same two commands. **Docker** (any OS):

```bash
docker build -t tokentax .
```

```bash
docker run --rm -it -v "$PWD/data:/work/data" -v "$PWD/results:/work/results" tokentax bash scripts/run_pilot.sh
```

Optional credentials (put in `~/.bashrc` or a `.env` you `source`):

| variable | needed for |
|---|---|
| `ANTHROPIC_API_KEY` | Claude tokenizer via the token-counting endpoint (`--tokenizers +claude`) |
| `HF_TOKEN` | RQ3 `--backend stack` (accept The Stack's terms on huggingface.co first); also faster HF downloads |
| `GITHUB_TOKEN` | RQ3 `--backend github` (higher search rate limit) |

## 2. Running the project

| step | command | time (4-core laptop) |
|---|---|---|
| Pilot (20 Rosetta tasks + all HumanEval-X) | `bash scripts/run_pilot.sh` | ~10 min |
| RQ1 + RQ2 (full corpus, all checks, figures) | `bash scripts/run_rq1_rq2.sh` | ~1 h, mostly formatting (cached afterwards) |
| RQ3 (fetch, dedup, 18 tokenizers, eval) | `BACKEND=stack bash scripts/run_rq3.sh` | a few CPU-hours |
| Tests | `make test` | seconds |

Every stage logs wall-clock and CPU time to `results/resources.jsonl`; `python -m tokentax
resources` sums CPU-hours, wall-clock and API spend for the report.

### Suggested order (matches the proposal timeline)

1. **Pilot.** Run `bash scripts/run_pilot.sh`, then:
   - read `results-pilot/coverage.txt` and fix the Rosetta language set in
     `config/analysis.yaml` (with all 13 main languages, ~320 tasks are shared; TypeScript has
     only ~60 Rosetta tasks and is analysed on HumanEval-style data only);
   - check formatter coverage (printed by `normalize`) and the parse filter (how many
     Rosetta variants tree-sitter rejects, `rosetta_max_error_frac`);
   - time a small RQ3 run (section 4) to choose the backend and data volume.
2. **RQ1/RQ2.** Run `bash scripts/run_rq1_rq2.sh`. To include Claude, use
   `TOKENIZERS=+claude bash scripts/run_rq1_rq2.sh`.
3. **Hand check.** Open `results/checks/manual_check_rosetta.html`, fill in
   `manual_check_rosetta.csv` (30 problems, algorithmic equivalence).
4. **RQ3.** Run `bash scripts/run_rq3.sh` (section 4).
5. **Prices.** Fill in `config/prices.yaml` (price, date recorded, source), then run
   `python -m tokentax cost <tag>`.

## 3. What each command does

All commands are `python -m tokentax <command>` (or `tokentax <command>` once the venv is active).

| command | output | notes |
|---|---|---|
| `doctor` | console | formatter smoke tests, grammars, tokenizers |
| `pin` | `config/tokenizers.lock.json` | HF commit shas + tiktoken rank hashes |
| `tiers` | `config/tiers.yaml` | resource tiers from The Stack's per-language byte sizes (metadata only, so it is fixed before any measurement) |
| `coverage` | console | Rosetta tasks shared as languages are added greedily |
| `corpus humanevalx` | `data/corpus/humanevalx.jsonl.gz` | 164 problems × {Python, C++, Java, JS, Go}; pinned dataset revision |
| `corpus rosetta [--max-tasks N]` | `data/corpus/rosetta.jsonl.gz` | sparse, blob-less clone of RosettaCodeData (commit recorded in `.meta.json`); all contributor variants kept |
| `normalize <src>` | `data/normalized/<src>.jsonl.gz` | four forms per solution: `raw`, `stripped` (comments/docstrings removed), `formatted` (standard formatter; **main analysis**), `minified` |
| `measure <src> [--tokenizers +claude]` | `results/counts/<src>.parquet/.csv.gz` | per solution × form: T under each tokenizer, bytes, chars, lexical units L, AST nodes, tree-sitter error fraction |
| `analyze <src> [--form F] [--agg median\|min]` | `results/analysis/<tag>/` | `report.md`, decomposition tables (L and AST variants), Kendall τ, interaction shares, mixed model, `per_problem.csv.gz` |
| `crosscheck <src>` | `results/checks/crosscheck_<src>.csv` | Pygments vs tree-sitter on 200 files/language; flags languages >5% apart for exclusion from RQ2 |
| `manual <src>` | `results/checks/manual_check_<src>.{html,csv}` | 30 random problems side by side for the hand check |
| `plots <tag>` | `results/analysis/<tag>/figures/*.png/svg` | parity and fragmentation heatmaps, forest plot, decomposition bars |
| `cost <tag>` | `results/analysis/<tag>/cost.csv` | $ per 1,000 files and files per 128K context, using dated list prices only |
| `rq3 fetch\|split\|build\|train\|eval\|all` | `data/rq3/`, `results/rq3/` | section 4 |
| `multiple generate\|evaluate\|collect` | `data/corpus/multiple.jsonl.gz` | optional source (c), section 5 |

## 4. RQ3: retraining tokenizers

```bash
python -m tokentax rq3 fetch --backend stack
```

```bash
python -m tokentax rq3 split
```

```bash
python -m tokentax rq3 build
```

```bash
python -m tokentax rq3 train
```

```bash
python -m tokentax rq3 eval
```

* **Data backends.**
  * `seart` (what the proposal describes): open https://seart-ghs.si.usi.ch, search each language with the
    filters in `config/rq3.yaml` (stars ≥ 10, commits ≥ 50, contributors ≥ 2, no forks, permissive
    license), export CSV to `data/rq3/seart/<lang>.csv`. The fetch step shallow-clones the repositories
    and keeps files by extension, skipping vendored and generated files.
  * `github`: same filters, via the GitHub search API (no commit/contributor filters there).
  * `stack`: `bigcode/the-stack-dedup` per-language subsets (gated: accept the terms, set `HF_TOKEN`).
    This is the proposal's fallback if SEART yields too little OCaml or Racket.
  * `codeparrot`: ungated `codeparrot/github-code-clean`. Useful for a no-login smoke test, but it has no Kotlin, OCaml or Racket.
* **split** holds out 10% of *repositories* per language, and **dedup** drops training files that share 13-grams
  with HumanEval-X/Rosetta solutions (≥20% of the file's n-grams, or ≥50% of any solution's).
* **build** makes 3 repository-disjoint corpus samples × {natural, balanced}. Both mixes have the
  same byte volume B. `natural` follows The Stack shares (`config/tiers.yaml`) and `balanced` uses equal bytes
  per language. Rare languages may be repeated up to `max_repeat` (4×), and the factor is reported in
  `results/rq3/corpus_manifest.csv`. With `total_bytes: auto`, B is the largest volume that is feasible for both mixes.
* **train** trains byte-level BPE (HF `tokenizers`, GPT-2 pre-tokenization regex, min_frequency 2) over
  {16K, 32K, 64K} × 2 mixes × 3 samples, all with identical hyperparameters.
* **eval** reports tokens per lexical unit and bytes per token on held-out repository files and on the parallel corpora,
  compared pairwise (balanced vs natural, same vocab and sample), with bootstrap CIs.
  `summary.csv` lists all three per-sample changes and their range. It claims a gain only if all three
  agree in sign and the mean exceeds the spread across samples, and flags "equivalent" when every
  CI lies within ±2%. Off-the-shelf tokenizers are included as reference points.

Smoke test with a small config and its own data dir (`data/rq3-pilot/`, `results/rq3-pilot/`):

```bash
TOKENTAX_RQ3=rq3.pilot.yaml python -m tokentax rq3 all --backend codeparrot
```

## 5. Optional: generated solutions (MultiPL-E)

Serve an open model with an OpenAI-compatible completions endpoint (e.g. `vllm serve Qwen/Qwen2.5-Coder-7B`).
Evaluation needs Docker; in WSL, enable Docker Desktop's WSL integration.

```bash
python -m tokentax multiple generate --endpoint http://localhost:8000/v1 --model Qwen/Qwen2.5-Coder-7B --n 5 --temperature 0.8
```

```bash
python -m tokentax multiple evaluate
```

```bash
python -m tokentax multiple collect && python -m tokentax normalize multiple && python -m tokentax measure multiple
```

```bash
python -m tokentax analyze multiple
```

Only completions that pass MultiPL-E's tests are kept (≤5 per problem/language). Python uses
the original HumanEval prompts. This source is the least tested part of the toolkit, so check a few
collected programs by hand before relying on it.

## 6. Method details and decisions you should know about

* **Program text.** HumanEval-X uses `prompt + canonical_solution` (signature, helper functions, reference body). Go gets a
  `package main` header. Doc comments in the prompt are removed with all other comments.
* **Lexical units L.** These are Pygments tokens with whitespace filtered out, comments excluded, and consecutive string
  tokens merged (one literal = one unit). The **AST variant** uses tree-sitter named nodes.
  The **cross-check** compares L with tree-sitter leaves (string literals as one leaf), both per file and on
  the verbosity factor. The drop rule uses the verbosity-factor disagreement (>5%), because that is what RQ2 depends on.
* **Formatting.** Each language uses its standard formatter with default style (clang-format uses Google style, to match
  google-java-format). If the formatter rejects a file, `formatted` falls back to the comment-stripped text, and the
  status is kept (`fmt_ok`, `fmt_status`). Use `--formatted-only` for the sensitivity analysis.
* **Minified form.** This is conservative and never changes meaning. Newlines are always kept. C-family languages lose
  indentation and the spaces next to operators or brackets. Python keeps one space per block level. Ruby, OCaml, Racket,
  J and APL only collapse runs of spaces. Haskell (layout-sensitive) only loses blank lines and trailing spaces.
* **Rosetta quality filter.** A contributor variant is kept only if tree-sitter parses it without errors
  (`rosetta_max_error_frac: 0.0`, applied identically to all forms). This removes REPL transcripts and fragments.
  Languages without a grammar (J, APL) are not filtered. Variants are combined by **median** per
  (task, language) (main) and by **minimum** (sensitivity). The decomposition identity holds exactly for
  aggregated values too.
* **Statistics.** Parity per problem is combined by geometric mean, with a percentile bootstrap over problems (10,000
  resamples). The same resamples are used for every language and tokenizer, so intervals are mutually consistent.
  Rank stability is measured with Kendall τ between tokenizer orderings, for all tokenizers and for the "recent" set. A
  reordering is flagged when a language is in the cheapest third under one tokenizer and the dearest third under another.
  The interaction is checked in two ways: a two-way variance split of mean log parity, and the mixed model
  `log T ~ language × tokenizer + (1|problem)` (ML fits, LRT vs additive).
* **Special tokens.** These are never added. BOS/EOS would add a constant per file and pull parity toward 1.
* **Llama 3** is loaded from the ungated mirror `NousResearch/Meta-Llama-3-8B`, which has the same tokenizer files.
  **CodeT5** fails to load under transformers 5, so it falls back to its `vocab.json`/`merges.txt`. That is the same byte-level BPE.
* **Claude.** `count_tokens` counts a whole user message, so the fixed per-message overhead is
  estimated as `2·c(s) − c(s+s)` over 5 probe strings and subtracted (`data/cache/claude_overhead.json`).
  Counts are cached in SQLite, so reruns are free.
* **Prices** are deliberately left blank except where a dated source exists. The cost step refuses
  undated prices unless you pass `--allow-unverified`.

## 7. Layout

```
config/       languages, tokenizer pins, analysis sets, RQ3 grid, prices, tiers
setup/        install_wsl.sh (Ubuntu), windows_setup.ps1 (WSL bootstrap)
scripts/      run_pilot.sh, run_rq1_rq2.sh, run_rq3.sh
tokentax/     corpus, normalize, lexing, ast_count, tokenizers_, measure, analysis, checks,
              plots, cost, rq3, multiple, __main__ (CLI)
tests/        invariants (exact decomposition, minified Python still parses, ...)
data/         downloaded and derived data (git-ignored)
results/      counts, analyses, figures, checks, rq3, resources.jsonl (git-ignored)
```

Environment overrides: `TOKENTAX_DATA`, `TOKENTAX_RESULTS` (the pilot uses `data-pilot/`,
`results-pilot/`), `TOKENTAX_RQ3` (alternative RQ3 config), `TOKENTAX_FMT_TIMEOUT`.

## 8. Troubleshooting

* `doctor` shows `MISSING` for a formatter: rerun `bash setup/install_wsl.sh`. Tools live in `tools/`
  and are found automatically, so there is no need to edit PATH.
* HF rate limits: set `HF_TOKEN`. Grammar downloads (tree-sitter) happen on first use and are cached.
* Running out of memory in RQ3 `train` (64K vocab on large B): lower `total_bytes` in `config/rq3.yaml`
  or raise `memory=` in `%USERPROFILE%\.wslconfig`, then `wsl --shutdown`.
* Re-running is cheap: formatter output is cached in `data/cache/fmt/` by content hash.
