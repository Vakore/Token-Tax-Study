# Running the project on an ASUS ROG Zephyrus G14 (Windows 11)

Every G14 generation (2020–2024) has an 8-core / 16-thread Ryzen 9 and 16 or 32 GB of RAM,
which is plenty: the whole RQ1/RQ2 pipeline used under 2 GB of RAM in the reference run. The
NVIDIA GPU is **not** needed. It only matters for the optional MultiPL-E generation step (part 6).

Plan on about 1–1.5 hours for setup plus the pilot, and a few more hours (mostly unattended) for
the full runs.

---

## Part 0 — Before you start (5 min)

1. **Plug in the charger** and set **Armoury Crate → Operating mode → Performance** (or Turbo).
   On battery / Silent mode, the G14 throttles hard and everything takes 2–3× longer.
   Also set Windows **Settings → System → Power → Power mode → Best performance**.
2. Check your RAM: **Task Manager → Performance → Memory** (16 GB or 32 GB).
3. Free disk space: keep **≥ 30 GB free** on C: (WSL + toolchains ~8 GB, data and RQ3 pools up to ~10 GB).
4. Virtualization is on by default on G14s. If step 1.1 below complains about virtualization,
   reboot, press **F2** to enter the BIOS, go to **Advanced → SVM Mode → Enabled**, then save.

## Part 1 — Install WSL2 + Ubuntu (15 min, one reboot)

> **Already have Ubuntu in WSL?** Skip this part. Both Ubuntu 22.04 and 24.04 work: the
> installer pins every formatter and fetches Python 3.12 itself when the system Python is
> older (22.04 ships 3.10), so results are identical on either. Check yours with `lsb_release -d`.

1. Unzip `token-tax.zip` somewhere on Windows, e.g. `C:\Users\<you>\Downloads\token-tax`.
2. Open **PowerShell as Administrator** (Start → type "PowerShell" → right-click → Run as administrator):

   ```powershell
   cd $env:USERPROFILE\Downloads\token-tax
   ```

   ```powershell
   Set-ExecutionPolicy -Scope Process Bypass; .\setup\windows_setup.ps1
   ```

3. If it installs WSL, **reboot**. Then open **Ubuntu 24.04** from the Start menu, pick a Linux
   username and password, close it, and **run the script again** (same two commands).
   On the second run it writes `%USERPROFILE%\.wslconfig` sized for your laptop: 75% of RAM
   (12 GB on a 16 GB G14, 24 GB on a 32 GB one) and all 16 threads.

## Part 2 — Copy the project into Linux and install everything (20–40 min)

Open **Ubuntu 24.04** from the Start menu. Each command below runs in that Ubuntu window.

1. Copy the project into your Linux home. Do not work from `/mnt/c`: it is about 10× slower and causes permission problems.

   ```bash
   sudo apt-get update && sudo apt-get install -y unzip
   ```

   ```bash
   cp /mnt/c/Users/<you>/Downloads/token-tax.zip ~ && cd ~ && unzip -q token-tax.zip && cd token-tax
   ```

   (Replace `<you>` with your Windows user name; `ls /mnt/c/Users` shows it. If you unzipped on
   Windows instead, use `cp -r /mnt/c/Users/<you>/Downloads/token-tax ~/token-tax`.)

2. Run the installer. It asks for your Linux password once (sudo). The OCaml step is the slow
   one (~15 min of compiling). If a step fails, the others still run and a summary at the end
   names what failed; rerunning the script retries only what is missing. Lines like
   `raco setup: docs failure: ... docindex.sqlite` are harmless (Racket's documentation index).

   ```bash
   bash setup/install_wsl.sh
   ```

3. Check the install. Every line should say `ok` (J and APL say "none (by design)"):

   ```bash
   source .venv/bin/activate && python -m tokentax doctor
   ```

   If something says `MISSING` or `FAILS`, just rerun `bash setup/install_wsl.sh`: it skips what
   is already installed. Every new terminal needs `cd ~/token-tax && source .venv/bin/activate`.

4. Optional but recommended: put your keys in `~/.bashrc`, then run `source ~/.bashrc`:

   ```bash
   echo 'export HF_TOKEN=hf_xxx' >> ~/.bashrc            # huggingface.co → Settings → Access Tokens
   echo 'export ANTHROPIC_API_KEY=sk-ant-xxx' >> ~/.bashrc   # only for the Claude tokenizer
   echo 'export GITHUB_TOKEN=ghp_xxx' >> ~/.bashrc        # only for RQ3 --backend github
   ```

## Part 3 — Pilot (~10 min)

```bash
bash scripts/run_pilot.sh
```

This runs every stage on all 164 HumanEval-X problems plus 20 Rosetta tasks, into separate
`data-pilot/` and `results-pilot/` folders. Afterwards:

* Open the reports from Windows: in File Explorer, go to `\\wsl$\Ubuntu-24.04\home\<linux-user>\token-tax\results-pilot\analysis\`.
  Each folder has `report.md` and a `figures/` folder.
* Read `results-pilot/coverage.txt` and decide the final Rosetta language set in
  `config/analysis.yaml`. The default (13 languages, TypeScript excluded) is what the reference run used.
  To edit from Windows, run `code .` (VS Code with the WSL extension) or use `nano config/analysis.yaml`.

## Part 4 — RQ1 + RQ2, the full run (~30–60 min on a G14)

```bash
bash scripts/run_rq1_rq2.sh
```

With Claude's tokenizer as a ninth tokenizer (needs `ANTHROPIC_API_KEY`; counts are cached so reruns are free):

```bash
TOKENIZERS=+claude bash scripts/run_rq1_rq2.sh
```

Outputs go to `results/analysis/<tag>/report.md` and `figures/`, `results/checks/`, and `results/counts/`.
Then do the hand check: open `results/checks/manual_check_rosetta.html` in a browser and fill in
`manual_check_rosetta.csv` (30 problems).

Before the cost step, fill in real prices with dates in `config/prices.yaml`, then rerun:

```bash
python -m tokentax cost rosetta-formatted-median
```

## Part 5 — RQ3, retraining tokenizers (a few hours, mostly unattended)

First a 3-minute smoke test of the whole RQ3 chain:

```bash
TOKENTAX_RQ3=rq3.pilot.yaml python -m tokentax rq3 all --backend github --langs python,java,go,rust,haskell
```

Then pick the data source for the real run.

* **SEART (as in the proposal).** On https://seart-ghs.si.usi.ch, search one language at a time with the filters
  from `config/rq3.yaml` (min stars 10, min commits 50, min contributors 2, exclude forks,
  permissive license). Download the CSV and save it as `~/token-tax/data/rq3/seart/<lang>.csv`
  (`python.csv`, `cpp.csv`, `csharp.csv`, ...; names as in `config/languages.yaml`). Then run:

  ```bash
  BACKEND=seart bash scripts/run_rq3.sh
  ```

* **The Stack (fallback for rare languages).** Accept the terms at
  https://huggingface.co/datasets/bigcode/the-stack-dedup, make sure `HF_TOKEN` is set, then run:

  ```bash
  BACKEND=stack bash scripts/run_rq3.sh
  ```

Check `results/rq3/corpus_manifest.csv` (repeat factors for rare languages) and
`results/rq3/summary.csv`. The 64K-vocabulary training is the most memory-hungry step. If WSL
runs out of memory, lower `total_bytes` in `config/rq3.yaml` (e.g. `100000000`) and run
`python -m tokentax rq3 build` and `python -m tokentax rq3 train` again.

## Part 6 — Optional: generated solutions on the G14's GPU

Only if you decide to use source (c). The Windows NVIDIA driver already exposes CUDA to WSL. Install Ollama inside Ubuntu:

```bash
curl -fsSL https://ollama.com/install.sh | sh
```

```bash
ollama pull qwen2.5-coder:7b-base
```

The 4-bit 7B model fits in the G14's 6–8 GB of VRAM. Generate against Ollama's OpenAI-compatible endpoint:

```bash
python -m tokentax multiple generate --endpoint http://localhost:11434/v1 --model qwen2.5-coder:7b-base
```

Evaluation needs Docker. Install Docker Desktop on Windows and enable *Settings → Resources →
WSL integration → Ubuntu-24.04*, then:

```bash
python -m tokentax multiple evaluate
```

```bash
python -m tokentax multiple collect && python -m tokentax normalize multiple && python -m tokentax measure multiple && python -m tokentax analyze multiple
```

This path was not exercised on the reference machine, so look at a few collected programs before trusting it.

## Reporting resources

For the report, `python -m tokentax resources` totals wall-clock, CPU-hours and API spend per stage.
Record your laptop's exact specs alongside it (run `lscpu | grep "Model name"` and `free -g` in Ubuntu),
the way `docs/REFERENCE_RUN.md` does for the development machine.

## Troubleshooting on Windows/WSL

| symptom | fix |
|---|---|
| `bash\r: No such file` or `$'\r': command not found` | Files got Windows line endings (edited or checked out on Windows). Fix: `sudo apt install dos2unix && find . -name '*.sh' -exec dos2unix {} +` |
| Very slow everything | Project is under `/mnt/c`, or the laptop is on battery/Silent mode |
| `Killed` during `rq3 train` | Out of memory: raise `memory=` in `%USERPROFILE%\.wslconfig`, run `wsl --shutdown` in PowerShell, or lower `total_bytes` |
| `doctor` shows a formatter missing | Rerun `bash setup/install_wsl.sh` |
| HF 429 / slow downloads | Set `HF_TOKEN` |
| Clock skew / TLS errors after sleep | In PowerShell, run `wsl --shutdown` and reopen Ubuntu |
