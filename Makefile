# Convenience targets; each wraps a script or CLI command (see README.md).
.PHONY: setup setup-python doctor pilot rq12 rq3 test clean-results
setup:        ; bash setup/install_wsl.sh
setup-python: ; bash setup/install_wsl.sh --python
doctor:       ; .venv/bin/python -m tokentax doctor
pilot:        ; bash scripts/run_pilot.sh
rq12:         ; bash scripts/run_rq1_rq2.sh
rq3:          ; bash scripts/run_rq3.sh
test:         ; .venv/bin/python -m pytest -q tests
clean-results:; rm -rf results/analysis results/counts results/checks
