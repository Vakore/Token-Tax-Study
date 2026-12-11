# Reference run (development machine)

This toolkit was built and test-run end to end on the machine below, on 2026-11-02. Use these
numbers to sanity-check your own run. Token counts are deterministic, so with the same pinned
versions and the same RosettaCodeData commit your count tables should match exactly. Timings will differ.

## Machine

The reference results in `reference_results/` come from a **clean Ubuntu 22.04.5 container**
(the same Ubuntu release as a default WSL install), set up only with `setup/install_wsl.sh`,
on this host:

| | |
|---|---|
| CPU | 4 vCPU, Intel Xeon @ 2.10 GHz (cloud VM) |
| RAM | 15 GB, no swap |
| OS | Ubuntu 22.04.5 LTS (container), no GPU |
| Python | 3.12.16 (fetched by `uv`, because 22.04's system Python is 3.10) |
| Disk used | `.venv` ~1 GB, `tools/` ~0.6 GB (Node, Rust toolchain, jars), `~/.opam` ~1 GB, `data/` 0.4 GB, plus apt packages (~2 GB incl. .NET, Racket, JDK) |

The same run on Ubuntu 24.04 gave identical parity values (to 3 decimals), with
the same cross-check outcome.

## Inputs (pinned)

| input | version |
|---|---|
| HumanEval-X | `zai-org/humaneval-x` @ `62c78627f3072a1454fa0cb0184737cafe5e4198` |
| RosettaCodeData | `acmeism/RosettaCodeData` @ `1d475861d7141ef2fafff293d9339f56e4b0f5db` |
| Tokenizers | `config/tokenizers.yaml` (HF commit shas), tiktoken 0.14.0 |
| Formatters (pinned by the installer, same on 22.04 and 24.04) | black 26.5.1, clang-format 18.1.8 (PyPI), google-java-format 1.24.0, prettier 3.3.3 + plugin-php 0.22.2 on Node 20.18.1, rustfmt from Rust 1.83.0, csharpier 1.0.1, rufo 0.18.0, ktlint 1.5.0, ocamlformat 0.29.0, ormolu 0.7.7.0, raco fmt (latest from the Racket package server) |
| Formatters from apt | gofmt (Go 1.18 on 22.04 / 1.22 on 24.04; gofmt output is stable across these) |

Each formatter's version is part of the formatter cache key (`data/cache/fmt/`), so upgrading
a formatter never reuses output from an older version.

## Timings (wall-clock, 4 vCPU)

| step | wall | notes |
|---|---|---|
| `setup/install_wsl.sh` on a fresh 22.04 | ~6 min | fast datacenter network; expect 15-40 min on home internet (OCaml compile is the slow part) |
| `scripts/run_pilot.sh` | 1 min 21 s | 164 HumanEval-X problems + 20 Rosetta tasks |
| `scripts/run_rq1_rq2.sh`, cold formatter cache | 12 min 44 s | normalize Rosetta 9 min, measure 2.6 min, all 13 analyses < 20 s |
| RQ3 pilot (5 languages, ~2 MB each, 12 tokenizers of 4K/8K) | ~3 min | `TOKENTAX_RQ3=rq3.pilot.yaml` |

An 8-core/16-thread G14 should run the CPU-bound steps roughly 2-3× faster.

## Corpus facts from this run

* Rosetta files kept: 26,600 (≤ 20 KB each). Tasks shared by all 13 main languages: 320. After
  the tree-sitter parse filter, 231 tasks are complete for every language.
* Parse filter pass rate per language: 88% (OCaml) to 99% (Racket).
* Formatter acceptance on Rosetta: 78% (Java: fragments without a class) to 99.9% (C++).
  Python is 78%, because many solutions are Python 2 or REPL transcripts.
* 52 Rosetta solutions are empty once comments are stripped (the "Comments" task, commented-out
  Java files); every analysis drops them and says so in its output.
* Lexer cross-check (verbosity factor, Pygments vs tree-sitter): ≤ 3% for 12 of 13 languages.
  Kotlin is at 5.8% (string templates), so `run_rq1_rq2.sh` excludes it from RQ2 automatically
  (it stays in RQ1). HumanEval-X: ≤ 0.3% for all five languages.

## Headline numbers you should reproduce (Rosetta, formatted, median, o200k)

Parity vs Python: Ruby 0.79, Haskell 1.04, Racket 1.03, OCaml 1.12, PHP 1.22, JavaScript 1.34,
Java 1.55, Kotlin 1.58, C# 1.59, Go 1.62, Rust 1.69, C++ 1.76. Mean Kendall τ among recent
tokenizers: 0.933. Language explains 96% of the variance in mean log parity, and the interaction explains 3.6%.

HumanEval-X (o200k): JavaScript 1.53, Go 1.74, Java 1.77, C++ 1.95.

## Not exercised here

* The Claude tokenizer (`--tokenizers +claude`): no API key in this environment. The code follows
  the documented `messages.count_tokens` API, but its first real run is yours. Check
  `data/cache/claude_overhead.json`: the five overhead estimates should agree.
* RQ3 at full scale with SEART/The Stack data. Only the pilot scale was run, using a hand-made SEART-style CSV.
* MultiPL-E generation and Docker evaluation (optional source c).
