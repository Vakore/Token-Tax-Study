# Our run (ASUS ROG Zephyrus G14)

All results in `results/` come from this machine, recorded on 2026-11-20. The reference machine is in
`docs/REFERENCE_RUN.md`. Token counts are deterministic and match it. Timings are specific to this machine.

## Machine

| | |
|---|---|
| Laptop | ASUS ROG Zephyrus G14 |
| CPU | AMD Ryzen 7 5800HS with Radeon Graphics, 8 cores / 16 threads (all 16 visible to WSL) |
| RAM visible to WSL | 7.6 GB, plus a 2 GB swap. This is the WSL2 default cap, not the laptop's full RAM. |
| GPU | Not used. It is not visible inside WSL (`nvidia-smi`: "GPU access blocked by the operating system"). |
| OS | Ubuntu 22.04 on WSL2, kernel 6.6.87.2-microsoft-standard-WSL2 |
| Python | 3.12.16 (`.venv`) |
| Disk | 93 GB used of 1007 GB on the WSL virtual disk |

## Compute used (`python -m tokentax resources`)

| Stage group | Runs | Wall-clock (h) | CPU (h) | API spend (USD) |
|---|---|---|---|---|
| corpus | 2 | 0.01 | 0.01 | 0 |
| normalize | 2 | 0.17 | 2.25 | 0 |
| measure | 2 | 0.05 | 0.48 | 0 |
| analysis | 22 | 0.01 | 0.13 | 0 |
| tiers | 1 | 0.00 | 0.00 | 0 |
| rq3 | 62 | 4.90 | 6.64 | 0 |
| **Total** | | **5.14** | **9.52** | **0** |

The rq3 row covers the smoke test, the GitHub run and the SEART run.

Most of the rq3 wall-clock time is cloning repositories, which is limited by the network:
- GitHub fetch: 1 h 53 min.
- SEART fetch: 1 h 43 min.

The other RQ3 stages took about 40 min per run:
- Split and dedup: about 16 min.
- Build: about 2 min.
- Training 18 tokenizers: about 12 min.
- Eval: 4 to 6 min.

Downloading the SEART CSVs took about 40 min and is not counted here.
