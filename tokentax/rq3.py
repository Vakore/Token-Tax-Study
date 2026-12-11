"""RQ3: does a BPE tokenizer trained on a language-balanced code mix reduce fragmentation
for rare languages, at fixed vocabulary size and data volume, and what does it cost the
common ones?

Pipeline (each step is a CLI subcommand, see `python -m tokentax rq3 --help`):
  fetch    build a per-language pool of permissively licensed files
           backends: seart (CSV exported from seart-ghs.si.usi.ch), github (search API),
                     stack (bigcode/the-stack-dedup, gated: needs HF_TOKEN + accepted terms),
                     smol  (bigcode/the-stack-smol, ungated, small; pilot/smoke tests only)
  split    hold out ~10% of repositories per language for evaluation
  dedup    drop training files that overlap HumanEval-X / Rosetta solutions (13-gram test)
  build    for each corpus sample (seed) x mix (natural, balanced): sample B bytes
  train    byte-level BPE, grid vocab x mix x seed (18 tokenizers), identical hyperparameters
  eval     tokens per lexical unit and bytes per token on held-out files and held-out problems
"""
from __future__ import annotations

import csv
import hashlib
import json
import math
import os
import random
import re
import shutil
import subprocess
import tempfile
import time
from collections import defaultdict
from pathlib import Path

import numpy as np
import pandas as pd
from tqdm import tqdm

from .util import (CONFIG, DATA, NORMALIZED, RESULTS, ensure, languages, load_yaml, now_iso,
                   read_jsonl, stage, write_jsonl)

# TOKENTAX_RQ3=rq3.pilot.yaml switches config and working directory (data/rq3-pilot/...)
RQ3_CONFIG = os.environ.get("TOKENTAX_RQ3", "rq3.yaml")
R3 = DATA / Path(RQ3_CONFIG).stem.replace(".", "-")
POOL, SPLIT, CORP, TOKS = R3 / "pool", R3 / "split", R3 / "corpora", R3 / "tokenizers"
SKIP_DIRS = {".git", "node_modules", "vendor", "third_party", "thirdparty", "external", "deps",
             "build", "dist", "target", "_build", ".stack-work", "bower_components"}
PERMISSIVE = {"mit", "apache-2.0", "bsd-2-clause", "bsd-3-clause", "isc", "unlicense", "0bsd",
              "cc0-1.0", "zlib", "bsl-1.0"}


def cfg() -> dict:
    return load_yaml(RQ3_CONFIG)


def _looks_generated(text: str) -> bool:
    lines = text.split("\n")
    if not lines:
        return True
    longest = max(len(l) for l in lines)
    avg = len(text) / len(lines)
    return longest > 1000 or avg > 200 or "@generated" in text[:2000] or "DO NOT EDIT" in text[:2000]


# ----------------------------------------------------------------------------- fetch
def _write_pool(lang: str, docs):
    ensure(POOL)
    return write_jsonl(POOL / f"{lang}.jsonl.gz", docs)


def fetch_stack(lang: str, smol: bool = False):
    from datasets import load_dataset
    c, L = cfg()["filters"], languages()[lang]
    repo = "bigcode/the-stack-smol" if smol else "bigcode/the-stack-dedup"
    data_dir = f"data/{'c++' if smol and lang == 'cpp' else L['stack']}"
    ds = load_dataset(repo, data_dir=data_dir, split="train", streaming=True, token=os.environ.get("HF_TOKEN"))
    budget, total = c["max_bytes_per_lang"], 0

    def gen():
        nonlocal total
        for r in ds:
            text = r.get("content") or ""
            lic = {x.lower() for x in (r.get("max_stars_repo_licenses") or r.get("licenses") or [])}
            # files without license metadata are unlicensed, not permissive: reject them
            if not lic or not (lic & PERMISSIVE):
                continue
            stars = r.get("max_stars_count") or 0
            if not smol and stars < c["min_stars"]:
                continue
            b = len(text.encode("utf-8", "ignore"))
            if b == 0 or b > c["max_file_bytes"] or _looks_generated(text):
                continue
            repo_name = r.get("max_stars_repo_name") or r.get("repository_name") or "unknown"
            yield {"repo": repo_name, "path": r.get("max_stars_repo_path", ""), "license": sorted(lic),
                   "stars": stars, "text": text}
            total += b
            if total >= budget:
                break

    n = _write_pool(lang, gen())
    return {"lang": lang, "files": n, "bytes": total, "backend": repo}


def fetch_codeparrot(langs: list[str]):
    """Ungated fallback: codeparrot/github-code-clean (no Kotlin, OCaml or Racket). One pass
    over the mixed-language shards fills every requested language's pool."""
    from datasets import load_dataset
    c = cfg()["filters"]
    want = {languages()[l]["name"]: l for l in langs}
    ds = load_dataset("parquet", split="train", streaming=True,
                      data_files="hf://datasets/codeparrot/github-code-clean/data/train-*.parquet")
    budget = c["max_bytes_per_lang"]
    got = {l: 0 for l in langs}
    bufs = {l: [] for l in langs}
    for r in ds:
        lang = want.get(r.get("language"))
        if lang is None or got[lang] >= budget:
            continue
        if (r.get("license") or "").lower() not in PERMISSIVE:
            continue
        text = r["code"]
        b = len(text.encode("utf-8", "ignore"))
        if b == 0 or b > c["max_file_bytes"] or _looks_generated(text):
            continue
        bufs[lang].append({"repo": r["repo_name"], "path": r["path"], "license": [r["license"]], "text": text})
        got[lang] += b
        if all(v >= budget for v in got.values()):
            break
    out = []
    for lang in langs:
        n = _write_pool(lang, bufs[lang])
        out.append({"lang": lang, "files": n, "bytes": got[lang], "backend": "codeparrot/github-code-clean"})
    return out


def github_search_csv(lang: str, out: Path):
    """Write a SEART-like CSV from the GitHub search API (no commit/contributor filters
    are available there; they are applied only on the SEART path)."""
    import requests
    c = cfg()["filters"]
    gh_lang = {"cpp": "C++", "csharp": "C#"}.get(lang, languages()[lang]["name"])
    headers = {"Accept": "application/vnd.github+json"}
    if os.environ.get("GITHUB_TOKEN"):
        headers["Authorization"] = f"Bearer {os.environ['GITHUB_TOKEN']}"
    rows, seen = [], set()
    for lic in c["licenses"]:
        q = f'language:"{gh_lang}" stars:>={c["min_stars"]} fork:false license:{lic.lower()}'
        for page in range(1, 11):
            r = requests.get("https://api.github.com/search/repositories", headers=headers,
                             params={"q": q, "sort": "stars", "per_page": 100, "page": page}, timeout=60)
            if r.status_code == 403:
                time.sleep(60)
                continue
            r.raise_for_status()
            items = r.json().get("items", [])
            for it in items:
                if it["full_name"] not in seen:
                    seen.add(it["full_name"])
                    rows.append({"name": it["full_name"], "license": lic, "stargazers": it["stargazers_count"],
                                 "isFork": it["fork"], "defaultBranch": it["default_branch"]})
            if len(items) < 100 or len(rows) >= 3 * c["max_repos_per_lang"]:
                break
            time.sleep(2)
    ensure(out.parent)
    with open(out, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=["name", "license", "stargazers", "isFork", "defaultBranch"])
        w.writeheader()
        w.writerows(rows)
    return out


def _seart_rows(path: Path):
    c = cfg()["filters"]
    lic_ok = {x.lower() for x in c["licenses"]}
    with open(path, newline="", encoding="utf-8") as f:
        for r in csv.DictReader(f):
            name = r.get("name") or r.get("full_name")
            if not name:
                continue
            def num(k):
                try:
                    return float(r.get(k) or 0)
                except ValueError:
                    return 0
            if str(r.get("isFork", "false")).lower() == "true" and c["exclude_forks"]:
                continue
            if "stargazers" in r and num("stargazers") < c["min_stars"]:
                continue
            if "commits" in r and num("commits") < c["min_commits"]:
                continue
            if "contributors" in r and num("contributors") < c["min_contributors"]:
                continue
            lic = (r.get("license") or "").lower().replace(" license", "").replace(" ", "-")
            # an empty license field means unlicensed, not permissive: reject it
            if not lic or (not any(l in lic for l in lic_ok) and lic not in PERMISSIVE):
                continue
            yield name, lic


def fetch_seart(lang: str, csv_path: Path):
    """Shallow-clone repositories listed in a SEART (or github-backend) CSV and keep the
    files of `lang` (by extension), skipping vendored and generated files."""
    c, exts = cfg()["filters"], tuple("." + e for e in languages()[lang]["ext"])
    repos = list(_seart_rows(csv_path))
    random.Random(680).shuffle(repos)
    repos = repos[: c["max_repos_per_lang"]]
    total, counts = 0, {"repos_listed": len(repos), "repos_cloned": 0, "files": 0}

    def gen():
        nonlocal total
        for name, lic in tqdm(repos, desc=f"clone {lang}"):
            if total >= c["max_bytes_per_lang"]:
                break
            with tempfile.TemporaryDirectory() as td:
                p = subprocess.run(["git", "clone", "-q", "--depth", "1", f"--filter=blob:limit={c['max_file_bytes']}",
                                    f"https://github.com/{name}.git", td + "/r"],
                                   capture_output=True, text=True, timeout=600,
                                   env={**os.environ, "GIT_TERMINAL_PROMPT": "0"})
                if p.returncode != 0:
                    continue
                counts["repos_cloned"] += 1
                repo_bytes, repo_cap = 0, c.get("max_bytes_per_repo", 10 ** 12)
                for root, dirs, files in os.walk(td + "/r"):
                    if repo_bytes >= repo_cap:
                        break
                    dirs[:] = [d for d in dirs if d.lower() not in SKIP_DIRS]
                    for fn in files:
                        if not fn.endswith(exts):
                            continue
                        fp = Path(root) / fn
                        try:
                            b = fp.read_bytes()
                        except OSError:
                            continue
                        if not b or len(b) > c["max_file_bytes"]:
                            continue
                        try:
                            text = b.decode("utf-8")
                        except UnicodeDecodeError:
                            continue
                        if _looks_generated(text):
                            continue
                        if repo_bytes >= repo_cap:
                            break
                        counts["files"] += 1
                        total += len(b)
                        repo_bytes += len(b)
                        yield {"repo": name, "path": str(fp.relative_to(td + "/r")), "license": [lic], "text": text}

    _write_pool(lang, gen())
    return {"lang": lang, "bytes": total, **counts, "backend": f"seart:{csv_path.name}"}


def fetch(backend: str, langs: list[str], seart_dir: Path | None = None):
    with stage(f"rq3:fetch:{backend}", langs=langs):
        report = []
        for lang in langs:
            if backend == "codeparrot":
                report.extend(fetch_codeparrot(langs))
                break
            if backend in ("stack", "smol"):
                report.append(fetch_stack(lang, smol=backend == "smol"))
            elif backend in ("seart", "github"):
                d = seart_dir or (R3 / "seart")
                p = d / f"{lang}.csv"
                if backend == "github" and not p.exists():
                    github_search_csv(lang, p)
                if not p.exists():
                    raise SystemExit(f"missing {p}: export it from https://seart-ghs.si.usi.ch "
                                     f"(language={languages()[lang]['name']}, filters in config/rq3.yaml)")
                report.append(fetch_seart(lang, p))
            print(report[-1])
    ensure(RESULTS / R3.name)
    pd.DataFrame(report).to_csv(RESULTS / R3.name / "repository_counts.csv", index=False)
    return report


# ----------------------------------------------------------------------------- split + dedup
def _h(repo: str) -> int:
    return int(hashlib.sha256(repo.encode()).hexdigest(), 16)


def heldout_repos(repos: set[str], frac: float) -> set[str]:
    """Deterministic hash split; with >= 2 repos, at least one on each side."""
    held = {r for r in repos if _h(r) % 10_000 < frac * 10_000}
    ranked = sorted(repos, key=_h)
    if len(repos) >= 2 and not held:
        held = {ranked[0]}
    if len(repos) >= 2 and held == set(repos):
        held = held - {ranked[-1]}
    return held


_TOK = re.compile(r"\w+|[^\w\s]", re.UNICODE)
N = 13


def _ngrams(text: str) -> set[int]:
    t = _TOK.findall(text)
    return {hash(" ".join(t[i:i + N])) for i in range(len(t) - N + 1)}


def _eval_ngrams(lang: str) -> tuple[dict[int, int], dict[int, int]]:
    """n-gram -> eval doc id, and doc id -> number of n-grams, over the parallel corpus."""
    idx, size = {}, {}
    did = 0
    for src in ("humanevalx", "rosetta", "multiple"):
        p = NORMALIZED / f"{src}.jsonl.gz"
        if not p.exists():
            continue
        for r in read_jsonl(p):
            if r["lang"] != lang:
                continue
            g = _ngrams(r["raw"]) | _ngrams(r["formatted"])
            size[did] = max(1, len(g))
            for h in g:
                idx.setdefault(h, did)
            did += 1
    return idx, size


def split_and_dedup(langs: list[str]):
    c = cfg()
    with stage("rq3:split+dedup"):
        stats = []
        for lang in langs:
            idx, size = _eval_ngrams(lang)
            train, held, dropped = [], [], 0
            held_set = heldout_repos({r["repo"] for r in read_jsonl(POOL / f"{lang}.jsonl.gz")},
                                     c["heldout_repo_frac"])
            for r in read_jsonl(POOL / f"{lang}.jsonl.gz"):
                if r["repo"] in held_set:
                    held.append(r)
                    continue
                g = _ngrams(r["text"])
                if g and idx:
                    hits = defaultdict(int)
                    shared = 0
                    for h in g:
                        d = idx.get(h)
                        if d is not None:
                            hits[d] += 1
                            shared += 1
                    if shared / len(g) >= 0.2 or any(v / size[d] >= 0.5 for d, v in hits.items()):
                        dropped += 1
                        continue
                train.append(r)
            ensure(SPLIT)
            write_jsonl(SPLIT / f"{lang}.train.jsonl.gz", train)
            write_jsonl(SPLIT / f"{lang}.heldout.jsonl.gz", held)
            s = dict(lang=lang, train_files=len(train), heldout_files=len(held), dedup_dropped=dropped,
                     train_bytes=sum(len(r["text"].encode()) for r in train),
                     heldout_bytes=sum(len(r["text"].encode()) for r in held),
                     train_repos=len({r["repo"] for r in train}), heldout_repos=len({r["repo"] for r in held}))
            stats.append(s)
            print(s)
    ensure(RESULTS / R3.name)
    pd.DataFrame(stats).to_csv(RESULTS / R3.name / "split_stats.csv", index=False)
    return stats


# ----------------------------------------------------------------------------- build corpora
def natural_shares(langs: list[str]) -> dict[str, float]:
    t = load_yaml("tiers.yaml").get("languages")
    if not t:
        raise SystemExit("config/tiers.yaml is empty: run `python -m tokentax tiers` first")
    tot = sum(t[l]["bytes"] for l in langs)
    return {l: t[l]["bytes"] / tot for l in langs}


def build(langs: list[str] | None = None, total_bytes=None, n_folds: int | None = None):
    c = cfg()
    langs = langs or c["languages"]
    seeds = c["seeds"]
    n_folds = n_folds or len(seeds)
    cap = c["max_repeat"]
    shares = natural_shares(langs)
    with stage("rq3:build") as info:
        # 1) repo-level folds per language -> independent corpus samples
        folds: dict[str, list[list[int]]] = {}
        fold_bytes: dict[str, list[int]] = {}
        for lang in langs:
            docs = list(read_jsonl(SPLIT / f"{lang}.train.jsonl.gz"))
            repos = sorted({d["repo"] for d in docs})
            random.Random(f"folds-{lang}").shuffle(repos)
            fold_of = {r: i % n_folds for i, r in enumerate(repos)}
            fl = [[] for _ in range(n_folds)]
            for i, d in enumerate(docs):
                fl[fold_of[d["repo"]]].append(i)
            folds[lang] = fl
            fold_bytes[lang] = [sum(len(docs[i]["text"].encode()) for i in f) for f in fl]
        avail = {l: min(fold_bytes[l]) for l in langs}
        # 2) data volume B, identical for both mixes
        b_bal = min(len(langs) * cap * avail[l] for l in langs)
        b_nat = min(avail[l] / shares[l] for l in langs if shares[l] > 0)
        feasible = int(min(b_bal, b_nat))
        B = feasible if total_bytes in (None, "auto") else int(total_bytes)
        if B > feasible:
            raise SystemExit(f"total_bytes={B} infeasible; at most {feasible} with max_repeat={cap}")
        targets = {"natural": {l: B * shares[l] for l in langs},
                   "balanced": {l: B / len(langs) for l in langs}}
        manifest = {"built": now_iso(), "total_bytes": B, "feasible_max": feasible, "max_repeat": cap,
                    "natural_shares": shares, "fold_bytes": fold_bytes, "corpora": {}}
        ensure(CORP)
        writers = {}
        for mix in c["mixes"]:
            for k, seed in enumerate(seeds):
                writers[(mix, seed)] = (CORP / f"{mix}-s{seed}.jsonl.gz")
        out_docs = {key: [] for key in writers}
        for lang in langs:
            docs = list(read_jsonl(SPLIT / f"{lang}.train.jsonl.gz"))
            for mix in c["mixes"]:
                for k, seed in enumerate(seeds):
                    pool = list(folds[lang][k])
                    random.Random(f"{mix}-{seed}-{lang}").shuffle(pool)
                    tgt, got, picked, rep = targets[mix][lang], 0, [], 0
                    while got < tgt and pool:
                        for i in pool:
                            if got >= tgt:
                                break
                            size = len(docs[i]["text"].encode())
                            if got + size > tgt * 1.02 and got > 0.9 * tgt:
                                continue  # would overshoot: keep looking for a smaller file
                            if got + size > tgt * 1.02 and size > 0.25 * tgt:
                                continue  # one file must not swallow a small target
                            picked.append(i)
                            got += size
                        rep += 1
                        if rep >= (cap if mix == "balanced" else 1):
                            break
                    out_docs[(mix, seed)].extend({"lang": lang, "text": docs[i]["text"]} for i in picked)
                    manifest["corpora"].setdefault(f"{mix}-s{seed}", {})[lang] = {
                        "target_bytes": int(tgt), "bytes": int(got), "files": len(picked),
                        "repeat_factor": round(got / max(1, fold_bytes[lang][k]), 3)}
        for key, path in writers.items():
            docs = out_docs[key]
            random.Random(str(key)).shuffle(docs)
            write_jsonl(path, docs)
        (CORP / "manifest.json").write_text(json.dumps(manifest, indent=2))
        info["total_bytes"] = B
    rows = [dict(corpus=k, lang=l, **v) for k, d in manifest["corpora"].items() for l, v in d.items()]
    ensure(RESULTS / R3.name)
    pd.DataFrame(rows).to_csv(RESULTS / R3.name / "corpus_manifest.csv", index=False)
    print(f"built corpora with B = {B / 1e6:.1f} MB each (feasible max {feasible / 1e6:.1f} MB)")
    return manifest


# ----------------------------------------------------------------------------- train
def train(vocab_sizes=None, mixes=None, seeds=None, force=False):
    from tokenizers import Tokenizer, decoders, models, pre_tokenizers, trainers
    c = cfg()
    grid = [(v, m, s) for v in (vocab_sizes or c["vocab_sizes"]) for m in (mixes or c["mixes"])
            for s in (seeds or c["seeds"])]
    for vocab, mix, seed in grid:
        name = f"v{vocab // 1000}k-{mix}-s{seed}"
        out = TOKS / name
        if (out / "tokenizer.json").exists() and not force:
            print(f"skip {name} (exists)")
            continue
        ensure(out)
        corpus = CORP / f"{mix}-s{seed}.jsonl.gz"
        with stage(f"rq3:train:{name}") as info:
            tok = Tokenizer(models.BPE())
            tok.pre_tokenizer = pre_tokenizers.ByteLevel(add_prefix_space=False, use_regex=True)
            tok.decoder = decoders.ByteLevel()
            tr = trainers.BpeTrainer(vocab_size=vocab, min_frequency=c["min_frequency"],
                                     special_tokens=c["special_tokens"],
                                     initial_alphabet=pre_tokenizers.ByteLevel.alphabet(), show_progress=True)
            t0 = time.perf_counter()
            tok.train_from_iterator((d["text"] for d in read_jsonl(corpus)), trainer=tr)
            tok.save(str(out / "tokenizer.json"))
            info.update(vocab=vocab, mix=mix, seed=seed, actual_vocab=tok.get_vocab_size())
        (out / "meta.json").write_text(json.dumps({"vocab": vocab, "mix": mix, "seed": seed,
                                                   "corpus": corpus.name, "train_seconds": time.perf_counter() - t0,
                                                   "trained": now_iso()}, indent=2))


# ----------------------------------------------------------------------------- evaluate
def _eval_sets(langs, n_files, seed=680):
    from .lexing import lexical_units, strip_comments
    sets = []
    for lang in langs:
        held = list(read_jsonl(SPLIT / f"{lang}.heldout.jsonl.gz"))
        random.Random(seed).shuffle(held)
        for r in held[:n_files]:
            t = strip_comments(lang, r["text"])
            if t.strip():
                sets.append({"set": "heldout_repos", "lang": lang, "id": f"{r['repo']}:{r['path']}", "text": t})
    for src in ("humanevalx", "rosetta"):
        p = NORMALIZED / f"{src}.jsonl.gz"
        if p.exists():
            for r in read_jsonl(p):
                if r["lang"] in langs:
                    sets.append({"set": f"heldout_problems:{src}", "lang": r["lang"],
                                 "id": f"{r['problem']}:{r['variant']}", "text": r["formatted"]})
    from multiprocessing import Pool
    with Pool() as pool:
        L = pool.starmap(_L, [(d["lang"], d["text"]) for d in sets], chunksize=64)
    for d, l in zip(sets, L):
        d["L"], d["bytes"] = l, len(d["text"].encode())
    return sets


def _L(lang, text):
    from .lexing import lexical_units
    return lexical_units(lang, text)["L"]


def evaluate(langs=None, reference_tokenizers=("cl100k", "o200k", "starcoder2", "qwen25coder"), B=2000):
    from . import tokenizers_ as toks
    c = cfg()
    langs = langs or c["languages"]
    with stage("rq3:eval"):
        sets = _eval_sets(langs, c["eval_files_per_lang"])
        texts = [d["text"] for d in sets]
        base = pd.DataFrame([{k: d[k] for k in ("set", "lang", "id", "L", "bytes")} for d in sets])
        names = sorted(p.parent.name for p in TOKS.glob("*/tokenizer.json"))
        res = {}
        for n in names:
            res[n] = toks.load(f"file:{TOKS / n / 'tokenizer.json'}").count(texts)
        for n in reference_tokenizers:
            try:
                res[f"ref:{n}"] = toks.load(n).count(texts)
            except Exception as e:
                print(f"reference tokenizer {n} unavailable: {e}")
        T = pd.DataFrame(res)
        per_file = pd.concat([base, T], axis=1)
        ensure(RESULTS / R3.name)
        per_file.to_parquet(RESULTS / R3.name / "eval_per_file.parquet", index=False)

        # per (set, lang, tokenizer): tokens per lexical unit and bytes per token (ratio of sums)
        rows = []
        for (s, lang), g in per_file.groupby(["set", "lang"]):
            for n in T.columns:
                rows.append(dict(set=s, lang=lang, tokenizer=n, tokens_per_unit=g[n].sum() / g.L.sum(),
                                 bytes_per_token=g.bytes.sum() / g[n].sum(), n_files=len(g)))
        metrics = pd.DataFrame(rows)
        metrics.to_csv(RESULTS / R3.name / "metrics.csv", index=False)

        # paired comparison balanced vs natural at matched vocab and corpus sample
        rng = np.random.default_rng(680)
        comp = []
        for (s, lang), g in per_file.groupby(["set", "lang"]):
            idx = rng.integers(0, len(g), size=(B, len(g)))
            Lv = g.L.to_numpy(float)
            for vocab in c["vocab_sizes"]:
                for seed in c["seeds"]:
                    nb, nn = f"v{vocab // 1000}k-balanced-s{seed}", f"v{vocab // 1000}k-natural-s{seed}"
                    if nb not in g or nn not in g:
                        continue
                    tb, tn = g[nb].to_numpy(float), g[nn].to_numpy(float)
                    rel = tb.sum() / tn.sum() - 1
                    boot = tb[idx].sum(1) / tn[idx].sum(1) - 1
                    comp.append(dict(set=s, lang=lang, vocab=vocab, seed=seed, rel_change=rel,
                                     ci_lo=np.percentile(boot, 2.5), ci_hi=np.percentile(boot, 97.5),
                                     tpu_balanced=tb.sum() / Lv.sum(), tpu_natural=tn.sum() / Lv.sum()))
        comp = pd.DataFrame(comp)
        comp.to_csv(RESULTS / R3.name / "paired_changes.csv", index=False)
        summ = _summarize(comp)
        summ.to_csv(RESULTS / R3.name / "summary.csv", index=False)
        print(summ.round(4).to_string(index=False))
        try:
            from .plots import rq3_change
            for s in comp.set.unique():
                rq3_change(comp[comp.set == s], RESULTS / R3.name / f"rq3_change_{s.replace(':', '_')}")
        except Exception as e:
            print(f"plot failed: {e}")
    return summ


def _summarize(comp: pd.DataFrame, margin=0.02) -> pd.DataFrame:
    """Per (set, lang, vocab): all three per-sample changes, their mean and range. A gain or
    loss is claimed only if every sample agrees in sign and |mean| exceeds the spread of
    either arm across samples; 'equivalent' if every sample's CI lies within +/-2%."""
    out = []
    for (s, lang, vocab), g in comp.groupby(["set", "lang", "vocab"]):
        mean = g.rel_change.mean()
        spread_arm = max(g.tpu_balanced.max() / g.tpu_balanced.min() - 1,
                         g.tpu_natural.max() / g.tpu_natural.min() - 1)
        same_sign = (g.rel_change > 0).all() or (g.rel_change < 0).all()
        claim = "none"
        if same_sign and abs(mean) > spread_arm:
            claim = "gain (fewer tokens)" if mean < 0 else "loss (more tokens)"
        equiv = bool(((g.ci_lo > -margin) & (g.ci_hi < margin)).all())
        out.append(dict(set=s, lang=lang, vocab=vocab, n_samples=len(g),
                        changes=";".join(f"{x:+.4f}" for x in g.sort_values("seed").rel_change),
                        mean_change=mean, min_change=g.rel_change.min(), max_change=g.rel_change.max(),
                        arm_spread=spread_arm, claim=claim, equivalent_within_2pct=equiv))
    tiers = load_yaml("tiers.yaml").get("languages", {})
    df = pd.DataFrame(out)
    if len(df):
        df["tier"] = df.lang.map(lambda l: tiers.get(l, {}).get("tier"))
    return df
