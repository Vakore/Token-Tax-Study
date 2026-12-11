"""Validity checks from the threats section.

crosscheck : Pygments lexical units vs tree-sitter leaves on up to 200 files per language.
             A language whose verbosity factor differs by more than 5% between the two
             lexers is dropped from RQ2 (kept in RQ1).
manual     : exports ~30 problems side by side, with a CSV checklist, for the hand check of
             algorithmic equivalence.
tiers      : resource tiers from each language's share of The Stack (bytes), computed from
             dataset metadata only, before any measurement.
"""
from __future__ import annotations

import html
import json

import numpy as np
import pandas as pd

from .util import CONFIG, NORMALIZED, RESULTS, ensure, languages, now_iso, read_jsonl, stage

REF = "python"


def crosscheck(source: str, langs: list[str], n: int = 200, threshold: float = 0.05, seed: int = 0) -> pd.DataFrame:
    """Per-file disagreement on a sample of n parse-clean files per language, and the
    disagreement of the verbosity factor (L-based vs tree-sitter-leaf-based) over all
    parse-clean files on problems shared with Python. The RQ2 drop rule uses the latter."""
    df = pd.read_parquet(RESULTS / "counts" / f"{source}.parquet")
    df = df[(df.form == "formatted") & df.lang.isin(langs) & df.ast_leaves.notna()]
    df = df[(df.ts_error_frac.fillna(0) == 0) & (df.ast_leaves > 0) & (df.L > 0)]
    sample = df.sample(frac=1.0, random_state=seed).groupby("lang").head(n)
    sample = sample.assign(rel=(sample.L - sample.ast_leaves) / sample.ast_leaves)
    agg = df.groupby(["problem", "lang"])[["L", "ast_leaves"]].median().reset_index()
    py = agg[agg.lang == REF].set_index("problem")
    rows = []
    for lang, g in sample.groupby("lang"):
        a = agg[agg.lang == lang].set_index("problem").join(py, rsuffix="_py", how="inner")
        if lang == REF:
            vdis, n_shared = 0.0, len(py)
        elif a.empty:
            vdis, n_shared = np.nan, 0
        else:
            v_pyg = np.exp(np.mean(np.log(a.L / a.L_py)))
            v_ts = np.exp(np.mean(np.log(a.ast_leaves / a.ast_leaves_py)))
            vdis, n_shared = float(v_pyg / v_ts - 1), len(a)
        rows.append(dict(lang=lang, n_files=len(g),
                         median_rel_diff_per_file=float(g.rel.median()),
                         median_abs_rel_diff_per_file=float(g.rel.abs().median()),
                         verbosity_disagreement=vdis, n_problems_shared_with_python=n_shared,
                         drop_from_rq2=bool(abs(vdis) > threshold) if not np.isnan(vdis) else None))
    out = pd.DataFrame(rows)
    ensure(RESULTS / "checks")
    out.to_csv(RESULTS / "checks" / f"crosscheck_{source}.csv", index=False)
    print(out.to_string(index=False))
    return out


def manual_sample(source: str, langs: list[str], n: int = 30, seed: int = 680) -> str:
    recs = [r for r in read_jsonl(NORMALIZED / f"{source}.jsonl.gz") if r["lang"] in langs]
    by = {}
    for r in recs:
        by.setdefault(r["problem"], {}).setdefault(r["lang"], []).append(r)
    full = sorted(p for p, d in by.items() if all(l in d for l in langs))
    rng = np.random.default_rng(seed)
    pick = sorted(rng.choice(full, size=min(n, len(full)), replace=False))
    ensure(RESULTS / "checks")
    parts = ["<!doctype html><meta charset=utf-8><title>Manual equivalence check</title>",
             "<style>body{font-family:system-ui;margin:16px}pre{background:#f4f4f2;padding:8px;overflow:auto;"
             "font-size:12px}details{margin:4px 0}</style>",
             f"<h1>Manual equivalence check: {source}</h1><p>{len(pick)} problems. Record verdicts in "
             f"manual_check_{source}.csv (equivalent = same algorithm and same I/O behaviour).</p>"]
    rows = []
    for p in pick:
        parts.append(f"<h2>{html.escape(p)}</h2>")
        for l in langs:
            r = sorted(by[p][l], key=lambda r: len(r["formatted"]))[len(by[p][l]) // 2]  # median-length variant
            parts.append(f"<details><summary>{languages()[l]['name']} ({r['variant']})</summary>"
                         f"<pre>{html.escape(r['formatted'])}</pre></details>")
            rows.append(dict(problem=p, lang=l, variant=r["variant"], equivalent="", note=""))
    (RESULTS / "checks" / f"manual_check_{source}.html").write_text("\n".join(parts), encoding="utf-8")
    pd.DataFrame(rows).to_csv(RESULTS / "checks" / f"manual_check_{source}.csv", index=False)
    return str(RESULTS / "checks" / f"manual_check_{source}.html")


def tiers(cuts=(0.05, 0.01)) -> dict:
    """high >= 5% of the candidate-set bytes, low < 1%, else mid (cut points fixed in advance)."""
    from huggingface_hub import HfApi
    api = HfApi()
    with stage("tiers"):
        sizes = {}
        for lang, cfg in languages().items():
            files = api.list_repo_tree("bigcode/the-stack-dedup", repo_type="dataset",
                                       path_in_repo=f"data/{cfg['stack']}")
            sizes[lang] = sum(getattr(f, "size", 0) or 0 for f in files)
        tot = sum(sizes.values())
        out = {"computed": now_iso(), "source": "bigcode/the-stack-dedup parquet shard sizes (compressed bytes)",
               "rule": f"high >= {cuts[0]:.0%} of candidate-set bytes, low < {cuts[1]:.0%}, else mid",
               "languages": {}}
        for lang, b in sorted(sizes.items(), key=lambda kv: -kv[1]):
            share = b / tot
            tier = "high" if share >= cuts[0] else ("low" if share < cuts[1] else "mid")
            out["languages"][lang] = {"bytes": b, "share": round(share, 6), "tier": tier}
    import yaml
    (CONFIG / "tiers.yaml").write_text(
        "# Generated by `python -m tokentax tiers` -- do not edit by hand.\n" + yaml.safe_dump(out, sort_keys=False))
    return out
