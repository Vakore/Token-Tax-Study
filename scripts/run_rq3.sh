#!/usr/bin/env bash
# RQ3 retraining experiment. Choose the data backend:
#   BACKEND=seart  (default) put SEART exports in data/rq3/seart/<lang>.csv first (see README)
#   BACKEND=github uses the GitHub search API (set GITHUB_TOKEN)
#   BACKEND=stack  bigcode/the-stack-dedup (accept terms on HF, then `huggingface-cli login` or HF_TOKEN)
# Needs the normalized parallel corpora (run_rq1_rq2.sh) for deduplication and held-out problems.
set -euo pipefail
cd "$(dirname "$0")/.."
source .venv/bin/activate
BACKEND="${BACKEND:-seart}"
python -m tokentax rq3 fetch --backend "$BACKEND"
python -m tokentax rq3 split
python -m tokentax rq3 build          # B chosen automatically (largest feasible), see corpus_manifest.csv
python -m tokentax rq3 train          # 3 vocab x 2 mixes x 3 samples = 18 tokenizers
python -m tokentax rq3 eval
python -m tokentax resources
