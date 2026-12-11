"""Command-line entry point: `python -m tokentax <command> ...` (see README.md)."""
from __future__ import annotations

import argparse
import json
import sys

from .util import load_yaml


def _langs(s: str | None, key: str) -> list[str]:
    return s.split(",") if s else load_yaml("analysis.yaml")[key]


def main(argv=None):
    A = load_yaml("analysis.yaml")
    ap = argparse.ArgumentParser(prog="tokentax", description=__doc__)
    sp = ap.add_subparsers(dest="cmd", required=True)

    sp.add_parser("doctor", help="check formatters, grammars and tokenizers")
    sp.add_parser("pin", help="resolve tokenizer revisions into config/tokenizers.lock.json")
    sp.add_parser("tiers", help="resource tiers from The Stack byte shares (metadata only)")
    p = sp.add_parser("coverage", help="Rosetta tasks shared by growing language sets (pilot)")
    p.add_argument("--langs"); p.add_argument("--min-tasks", type=int, default=150)

    p = sp.add_parser("corpus", help="build a parallel corpus")
    p.add_argument("source", choices=["humanevalx", "rosetta", "symbolic"])
    p.add_argument("--langs"); p.add_argument("--revision", help="RosettaCodeData commit")
    p.add_argument("--max-tasks", type=int, help="pilot: random sample of tasks shared by the Rosetta set")

    p = sp.add_parser("normalize", help="strip comments, run formatters, minify")
    p.add_argument("source"); p.add_argument("--jobs", type=int); p.add_argument("--limit", type=int)

    p = sp.add_parser("measure", help="count tokens / bytes / lexical units / AST nodes")
    p.add_argument("source"); p.add_argument("--tokenizers", help="'a,b' exact, '+claude' adds to defaults")
    p.add_argument("--jobs", type=int); p.add_argument("--langs")

    p = sp.add_parser("analyze", help="RQ1/RQ2 tables, bootstrap CIs, mixed model")
    p.add_argument("source"); p.add_argument("--langs"); p.add_argument("--form", default="formatted",
                   choices=["raw", "stripped", "formatted", "minified"])
    p.add_argument("--agg", default="median", choices=["median", "min"])
    p.add_argument("--max-err", type=float, default=None); p.add_argument("--no-filter", action="store_true")
    p.add_argument("--formatted-only", action="store_true"); p.add_argument("--B", type=int)
    p.add_argument("--tokenizers"); p.add_argument("--tag"); p.add_argument("--no-mixed", action="store_true")
    p.add_argument("--exclude-rq2", help="languages flagged by crosscheck (comma list)")
    p.add_argument("--exclude-variants", help="hand-check CSV; drop variants whose final_verdict is partial/no")
    p.add_argument("--only-problems", help="CSV with a problem column; analyse only those problems")

    p = sp.add_parser("crosscheck", help="Pygments vs tree-sitter (drop rule for RQ2)")
    p.add_argument("source"); p.add_argument("--langs"); p.add_argument("--n", type=int, default=200)
    p = sp.add_parser("manual", help="export ~30 problems for the hand equivalence check")
    p.add_argument("source"); p.add_argument("--langs"); p.add_argument("--n", type=int, default=30)
    p = sp.add_parser("plots", help="figures for an analysis tag")
    p.add_argument("tag"); p.add_argument("--tok", default="o200k")
    p = sp.add_parser("cost", help="dollars and files per 128K context for an analysis tag")
    p.add_argument("tag"); p.add_argument("--allow-unverified", action="store_true")
    p = sp.add_parser("resources", help="sum CPU-hours / wall-clock / API spend from results/resources.jsonl")

    p = sp.add_parser("rq3", help="tokenizer retraining experiment")
    p.add_argument("step", choices=["fetch", "split", "build", "train", "eval", "all"])
    p.add_argument("--backend", default="seart", choices=["seart", "github", "stack", "smol", "codeparrot"])
    p.add_argument("--langs"); p.add_argument("--total-bytes"); p.add_argument("--vocab")
    p.add_argument("--seart-dir")

    p = sp.add_parser("multiple", help="optional generated-solution source (MultiPL-E)")
    p.add_argument("step", choices=["generate", "evaluate", "collect"])
    p.add_argument("--langs"); p.add_argument("--endpoint", default="http://localhost:8000/v1")
    p.add_argument("--model", default="Qwen/Qwen2.5-Coder-7B"); p.add_argument("--n", type=int, default=5)
    p.add_argument("--temperature", type=float, default=0.8)

    a = ap.parse_args(argv)

    if a.cmd == "doctor":
        from .normalize import doctor
        from .util import languages
        print("formatters:")
        for k, v in doctor().items():
            print(f"  {k:12s} {v}")
        from .ast_count import parser_for
        print("tree-sitter grammars:")
        for k in languages():
            print(f"  {k:12s} {'ok' if parser_for(k) else 'none'}")
        from . import tokenizers_ as T
        print("tokenizers:")
        for n in T.default_names():
            try:
                print(f"  {n:12s} ok ({T.load(n).count(['def f(x):\n    return x\n'])[0]} tokens on probe)")
            except Exception as e:
                print(f"  {n:12s} FAIL {type(e).__name__}: {e}")
    elif a.cmd == "pin":
        from .tokenizers_ import pin
        print(json.dumps(pin(), indent=2))
    elif a.cmd == "tiers":
        from .checks import tiers
        print(json.dumps(tiers(), indent=2))
    elif a.cmd == "coverage":
        from .corpus import coverage
        from .util import languages
        cands = a.langs.split(",") if a.langs else [l for l, c in languages().items() if c["group"] == "main"]
        for r in coverage(cands, a.min_tasks):
            print(r)
        sym = coverage(load_yaml("analysis.yaml")["symbolic"], 0)
        print("symbolic set:", sym[-1])
    elif a.cmd == "corpus":
        from . import corpus
        if a.source == "humanevalx":
            corpus.humanevalx()
        else:
            main_set = _langs(a.langs, "rosetta")
            langs = sorted(set(main_set) | set(A["symbolic"]))
            corpus.rosetta(langs, A["rosetta_max_bytes"], a.revision, a.max_tasks, main_set)
    elif a.cmd == "normalize":
        from .normalize import normalize_source
        normalize_source(a.source, a.jobs, a.limit)
    elif a.cmd == "measure":
        from .measure import measure_source
        from .tokenizers_ import default_names
        measure_source(a.source, default_names(a.tokenizers), jobs=a.jobs,
                       langs=a.langs.split(",") if a.langs else None)
    elif a.cmd == "analyze":
        from .analysis import run
        key = a.source if a.source in A else "rosetta"
        max_err = None if a.no_filter else (a.max_err if a.max_err is not None else A["rosetta_max_error_frac"])
        run(a.source, _langs(a.langs, key), a.form, a.agg, max_err, a.formatted_only,
            a.B or A["bootstrap_resamples"], a.tokenizers.split(",") if a.tokenizers else None, a.tag,
            not a.no_mixed, a.exclude_rq2.split(",") if a.exclude_rq2 else None,
            a.exclude_variants, a.only_problems)
    elif a.cmd == "crosscheck":
        from .checks import crosscheck
        crosscheck(a.source, _langs(a.langs, a.source if a.source in A else "rosetta"), a.n)
    elif a.cmd == "manual":
        from .checks import manual_sample
        print(manual_sample(a.source, _langs(a.langs, a.source if a.source in A else "rosetta"), a.n))
    elif a.cmd == "plots":
        from .plots import run
        run(a.tag, a.tok)
    elif a.cmd == "cost":
        from .cost import run
        run(a.tag, a.allow_unverified)
    elif a.cmd == "resources":
        import pandas as pd
        from .util import RESULTS
        d = pd.read_json(RESULTS / "resources.jsonl", lines=True)
        d["group"] = d.stage.str.split(":").str[0]
        g = d.groupby("group").agg(runs=("stage", "size"), wall_h=("wall_s", "sum"), cpu_h=("cpu_s", "sum"),
                                   api_usd=("api_usd", "sum"))
        g[["wall_h", "cpu_h"]] /= 3600
        print(g.round(4).to_string()); print("TOTAL", g[["wall_h", "cpu_h", "api_usd"]].sum().round(4).to_dict())
    elif a.cmd == "rq3":
        from . import rq3
        langs = a.langs.split(",") if a.langs else rq3.cfg()["languages"]
        steps = ["fetch", "split", "build", "train", "eval"] if a.step == "all" else [a.step]
        for s in steps:
            if s == "fetch":
                from pathlib import Path
                rq3.fetch(a.backend, langs, Path(a.seart_dir) if a.seart_dir else None)
            elif s == "split":
                rq3.split_and_dedup(langs)
            elif s == "build":
                rq3.build(langs, a.total_bytes)
            elif s == "train":
                rq3.train([int(v) for v in a.vocab.split(",")] if a.vocab else None)
            elif s == "eval":
                rq3.evaluate(langs)
    elif a.cmd == "multiple":
        from . import multiple
        langs = _langs(a.langs, "multiple")
        if a.step == "generate":
            multiple.generate(langs, a.endpoint, a.model, a.n, a.temperature)
        elif a.step == "evaluate":
            multiple.evaluate(langs)
        else:
            multiple.collect(langs)


if __name__ == "__main__":
    sys.exit(main())
