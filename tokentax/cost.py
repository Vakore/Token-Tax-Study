"""Convert token counts to dollars and to files per context window (dated list prices)."""
from __future__ import annotations

import numpy as np
import pandas as pd

from .util import RESULTS, ensure, load_yaml


def run(tag: str, allow_unverified: bool = False) -> pd.DataFrame:
    cfg = load_yaml("prices.yaml")
    ctx = cfg.get("context_window", 128000)
    d = RESULTS / "analysis" / tag
    agg = pd.read_csv(d / "per_problem.csv.gz")
    mean_T = agg.groupby(["lang", "tok"]).T.mean().rename("mean_tokens_per_file").reset_index()
    mean_T["files_per_context"] = ctx / mean_T.mean_tokens_per_file
    rows = []
    for m in cfg["models"]:
        if m.get("usd_per_mtok_input") is None or (not m.get("recorded") and not allow_unverified):
            print(f"[cost] skipping {m['model']}: price not recorded (fill config/prices.yaml)")
            continue
        sub = mean_T[mean_T.tok == m["tokenizer"]].copy()
        if sub.empty:
            continue
        sub["model"] = m["model"]
        sub["usd_per_1k_files"] = sub.mean_tokens_per_file * 1000 * m["usd_per_mtok_input"] / 1e6
        sub["price_recorded"] = m.get("recorded")
        rows.append(sub)
    out = mean_T if not rows else mean_T.merge(pd.concat(rows)[["lang", "tok", "model", "usd_per_1k_files", "price_recorded"]],
                                               on=["lang", "tok"], how="left")
    ensure(d)
    out.to_csv(d / "cost.csv", index=False)
    print(out.round(4).to_string(index=False))
    return out
