"""Per-solution measurements: tokens T under every tokenizer, bytes, characters,
lexical units L (Pygments) and AST nodes (tree-sitter), for every text form.

Output: results/counts/<source>.parquet, one row per (solution, form), with one column
T_<tokenizer> per tokenizer (wide layout; analysis melts it).
"""
from __future__ import annotations

import os
from multiprocessing import Pool

import pandas as pd
from tqdm import tqdm

from . import tokenizers_ as toks
from .ast_count import ast_counts
from .lexing import lexical_units
from .util import NORMALIZED, RESULTS, ensure, read_jsonl, stage

FORMS = ("raw", "stripped", "formatted", "minified")
KEYS = ("source", "problem", "lang", "variant")


def _features(args):
    lang, text = args
    d = {"bytes": len(text.encode("utf-8")), "chars": len(text),
         "lines": text.count("\n"), "non_ascii": sum(1 for c in text if ord(c) > 127)}
    d.update(lexical_units(lang, text))
    d.update(ast_counts(lang, text))
    return d


def measure_source(source: str, tokenizers: list[str], forms=FORMS, jobs: int | None = None,
                   claude_forms=("formatted",), langs: list[str] | None = None) -> str:
    recs = list(read_jsonl(NORMALIZED / f"{source}.jsonl.gz"))
    if langs:
        recs = [r for r in recs if r["lang"] in langs]
    rows, texts = [], []
    for r in recs:
        for form in forms:
            rows.append({**{k: r[k] for k in KEYS}, "form": form, "fmt_ok": r["fmt_ok"],
                         "fmt_status": r["fmt_status"][:80]})
            texts.append((r["lang"], r[form]))
    with stage(f"measure:{source}", n_rows=len(rows), tokenizers=tokenizers):
        jobs = jobs or os.cpu_count() or 2
        with Pool(jobs) as pool:
            feats = list(tqdm(pool.imap(_features, texts, chunksize=64), total=len(texts),
                              desc=f"lex/ast {source}"))
        df = pd.DataFrame(rows)
        df = pd.concat([df, pd.DataFrame(feats)], axis=1)
        plain = [t for _, t in texts]
        for name in tokenizers:
            tk = toks.load(name)
            if name == "claude":
                mask = df["form"].isin(claude_forms).to_numpy()
                sub = [t for t, m in zip(plain, mask) if m]
                counts = iter(tk.count(sub))
                df[f"T_{name}"] = [next(counts) if m else pd.NA for m in mask]
                df[f"T_{name}"] = df[f"T_{name}"].astype("Int64")
            else:
                out = []
                for i in tqdm(range(0, len(plain), 2048), desc=f"T {name}"):
                    out.extend(tk.count(plain[i:i + 2048]))
                df[f"T_{name}"] = out
        ensure(RESULTS / "counts")
        path = RESULTS / "counts" / f"{source}.parquet"
        df.to_parquet(path, index=False)
        df.drop(columns=[]).to_csv(RESULTS / "counts" / f"{source}.csv.gz", index=False)
    print(f"wrote {path} ({len(df)} rows)")
    return str(path)
