#!/usr/bin/env bash
# Pilot (proposal timeline: "corpus, tokenizer pins and a pilot on 20 problems").
# Runs every stage on a small sample into data-pilot/ and results-pilot/ so the real
# run is untouched. ~5-10 minutes on a laptop after setup.
set -euo pipefail
cd "$(dirname "$0")/.."
source .venv/bin/activate
export TOKENTAX_DATA="$PWD/data-pilot" TOKENTAX_RESULTS="$PWD/results-pilot"
N="${PILOT_PROBLEMS:-20}"

python -m tokentax doctor
python -m tokentax pin > /dev/null
mkdir -p "$TOKENTAX_RESULTS"
python -m tokentax coverage | tee "$TOKENTAX_RESULTS/coverage.txt"

# HumanEval-X: all 164 problems are cheap; Rosetta: N tasks shared by the Rosetta set
python -m tokentax corpus humanevalx
python -m tokentax corpus rosetta --max-tasks "$N"
for src in humanevalx rosetta; do
  python -m tokentax normalize "$src"
  python -m tokentax measure "$src"
done
python -m tokentax analyze humanevalx --B 2000
python -m tokentax analyze rosetta --B 2000 --tag rosetta-pilot
python -m tokentax analyze rosetta --langs python,j,apl --B 2000 --tag symbolic-pilot --no-mixed
python -m tokentax crosscheck rosetta
python -m tokentax plots humanevalx-formatted-median
python -m tokentax plots rosetta-pilot
python -m tokentax resources
echo
echo "Pilot done. Look at results-pilot/analysis/*/report.md and the formatter coverage above."
echo "Then fix the Rosetta language set in config/analysis.yaml (see results-pilot/coverage.txt)."
