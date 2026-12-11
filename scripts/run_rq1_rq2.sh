#!/usr/bin/env bash
# Full RQ1/RQ2 run: corpora -> normalization -> counts -> analysis -> checks -> figures.
# Add Claude's tokenizer with:  TOKENIZERS=+claude bash scripts/run_rq1_rq2.sh  (needs ANTHROPIC_API_KEY)
# Re-run only the analyses on existing counts (seconds):  SKIP_BUILD=1 bash scripts/run_rq1_rq2.sh
set -euo pipefail
cd "$(dirname "$0")/.."
source .venv/bin/activate
TOK="${TOKENIZERS:-}"
TOKARG=(); [ -n "$TOK" ] && TOKARG=(--tokenizers "$TOK")

R="${TOKENTAX_RESULTS:-results}"
mkdir -p "$R"

if [ -z "${SKIP_BUILD:-}" ]; then
  python -m tokentax pin > "$R/tokenizers.lock.copy.json"
  python -m tokentax tiers > /dev/null
  python -m tokentax corpus humanevalx
  python -m tokentax corpus rosetta            # language set from config/analysis.yaml
  for src in humanevalx rosetta; do
    python -m tokentax normalize "$src"
    python -m tokentax measure "$src" "${TOKARG[@]}"
  done
fi

# Validity check first: languages whose Pygments/tree-sitter verbosity disagrees by >5%
python -m tokentax crosscheck rosetta
EXCL=$(python - <<'PY'
import os, pandas as pd
d = pd.read_csv(os.path.join(os.environ.get("TOKENTAX_RESULTS", "results"), "checks", "crosscheck_rosetta.csv"))
print(",".join(d.loc[d.drop_from_rq2 == True, "lang"]))
PY
)
EXARG=(); [ -n "$EXCL" ] && EXARG=(--exclude-rq2 "$EXCL")
echo "RQ2 exclusions: ${EXCL:-none}"

# Main analyses
python -m tokentax analyze humanevalx
python -m tokentax analyze rosetta "${EXARG[@]}"
# Sensitivity: minimum instead of median over contributor variants; raw and minified forms;
# formatter-normalized solutions only; symbol-heavy languages separately
python -m tokentax analyze rosetta --agg min --no-mixed
for form in raw stripped minified; do
  python -m tokentax analyze rosetta --form "$form" --no-mixed
  python -m tokentax analyze humanevalx --form "$form" --no-mixed
done
python -m tokentax analyze rosetta --formatted-only --tag rosetta-formatted-only --no-mixed
python -m tokentax analyze rosetta --langs python,j,apl --tag symbolic --no-mixed --no-filter

[ -n "${SKIP_BUILD:-}" ] || python -m tokentax manual rosetta   # -> results/checks/manual_check_rosetta.{html,csv}
for tag in humanevalx-formatted-median rosetta-formatted-median symbolic; do
  python -m tokentax plots "$tag"
  python -m tokentax cost "$tag" || true
done
python -m tokentax resources
