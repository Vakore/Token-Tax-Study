# Hand-check robustness check (Rosetta, formatted, median over variants)

Run on 2026-12-11. The input is `results-handcheck/manual_check_rosetta_verified.csv`: 390 hand-checked variants
(30 problems × 13 languages). 88 of them are judged partial (79) or no (9).

The flags below were added to `python -m tokentax analyze` for this check:
- `--exclude-variants <csv>` drops the listed variants whose `final_verdict` is partial or no.
- `--only-problems <csv>` restricts the analysis to the listed problems.

| Tag | Problems | What it is |
|---|---|---|
| `rosetta-formatted-median` | 231 | Main analysis (unchanged) |
| `rc-default` | 231 | Rerun with the new code and no flags. Numerically identical to the main analysis (max abs diff 0.0) |
| `rc-excl` | 211 | Main analysis without the 88 flagged variants. 20 problems drop out because a language has no other variant |
| `rc-30-all` | 30 | Only the hand-checked problems, all variants |
| `rc-30-excl` | 10 | Hand-checked problems without the flagged variants. Only 10 remain complete |

## Result (o200k; the other tokenizers behave the same way)

Parity is each language's token cost relative to Python.

| | Main | Without flagged variants | Main 95% CI |
|---|---|---|---|
| Ruby | 0.79 | 0.79 | 0.71–0.87 |
| Racket | 1.03 | 1.05 | 0.92–1.15 |
| Haskell | 1.04 | 1.08 | 0.94–1.15 |
| OCaml | 1.12 | 1.15 | 1.01–1.24 |
| PHP | 1.22 | 1.24 | 1.10–1.35 |
| JavaScript | 1.34 | 1.39 | 1.21–1.48 |
| Java | 1.55 | 1.59 | 1.38–1.73 |
| Kotlin | 1.58 | 1.61 | 1.43–1.75 |
| C# | 1.59 | 1.61 | 1.43–1.76 |
| Go | 1.62 | 1.62 | 1.45–1.81 |
| Rust | 1.69 | 1.70 | 1.52–1.87 |
| C++ | 1.76 | 1.79 | 1.58–1.97 |

- **Parity**: the largest change is 0.056. Every excluded-run value lies inside the main run's 95% CI.
- **Language ranking**: Kendall τ = 0.974 between the two runs. The mean rank stability across tokenizers
  goes from τ = 0.860 to 0.855 (all tokenizers) and from 0.933 to 0.927 (the recent set).
- **Verbosity share**: stable for the languages with a clear premium. For JavaScript, Java, Kotlin, C#, Go,
  Rust and C++ it is about 1.0–1.3 in both runs, so verbosity explains essentially all of the premium.
- **Unstable share near parity 1**: the verbosity share is not meaningful for languages with parity near 1
  (Racket, Haskell, OCaml, PHP). It divides by log parity, which is close to 0, so tiny changes swing it
  (Racket goes from −3.4 to −1.7). Report the decomposition only for languages with a clear premium.
- **The 30-problem subset is underpowered.** After the exclusion only 10 problems are complete, because 53% of
  problem-language cells have a single variant. Its CIs are very wide (for example C# 1.34–3.28), so it neither
  supports nor contradicts the main result.

## Wording for the paper

Excluding the 88 hand-checked solutions judged not fully equivalent (20 of 231 problems drop out) changes no
language's parity by more than 0.06, leaves every estimate inside the original 95% CI, and preserves the
language ranking (Kendall τ = 0.97). The check covers only the 30 hand-checked problems. The other 201 problems
were not reviewed.
