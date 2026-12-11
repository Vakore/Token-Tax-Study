"""Parallel corpus construction: HumanEval-X reference solutions and Rosetta Code.

Each record: {source, problem, lang, variant, text, path?}. `problem` is aligned across
languages (HumanEval/<n> or the Rosetta task name), `variant` distinguishes contributor
variants of the same Rosetta task (HumanEval-X has exactly one solution per problem).
"""
from __future__ import annotations

import json
import subprocess
from collections import defaultdict
from pathlib import Path

from .util import CORPUS, RAW, ensure, languages, now_iso, stage, write_jsonl

HUMANEVALX_REPO = "zai-org/humaneval-x"
HUMANEVALX_REV = "62c78627f3072a1454fa0cb0184737cafe5e4198"
ROSETTA_URL = "https://github.com/acmeism/RosettaCodeData"
ROSETTA_DIR = RAW / "rosetta"


# ----------------------------------------------------------------------------- HumanEval-X
def humanevalx() -> Path:
    from huggingface_hub import hf_hub_download

    with stage("corpus:humanevalx") as info:
        rows = []
        for lang, cfg in languages().items():
            sub = cfg.get("humanevalx")
            if not sub:
                continue
            p = hf_hub_download(HUMANEVALX_REPO, f"data/{sub}/data/humaneval.jsonl",
                                repo_type="dataset", revision=HUMANEVALX_REV)
            for line in open(p, encoding="utf-8"):
                r = json.loads(line)
                num = r["task_id"].split("/")[-1]
                # prompt (signature, helpers, doc comment) + reference body. Doc comments
                # and docstrings are removed later by normalization like any other comment.
                text = r["prompt"] + r["canonical_solution"]
                if lang == "go" and not text.lstrip().startswith("package"):
                    text = "package main\n\n" + text
                rows.append(dict(source="humanevalx", problem=f"HumanEval/{num}", lang=lang,
                                 variant="0", text=text))
        out = CORPUS / "humanevalx.jsonl.gz"
        info["n"] = write_jsonl(out, rows)
        _meta("humanevalx", repo=HUMANEVALX_REPO, revision=HUMANEVALX_REV, n=len(rows))
    return out


# ----------------------------------------------------------------------------- Rosetta Code
def _git(*args, cwd=None, check=True):
    return subprocess.run(["git", *args], cwd=cwd, check=check, capture_output=True, text=True).stdout


def rosetta_fetch(langs: list[str], revision: str | None = None) -> str:
    """Blob-less, sparse clone of RosettaCodeData with only the needed language dirs."""
    ensure(RAW)
    if not (ROSETTA_DIR / ".git").exists():
        _git("clone", "--filter=blob:none", "--no-checkout", "--depth", "1", ROSETTA_URL, str(ROSETTA_DIR))
    if revision:
        _git("fetch", "--depth", "1", "origin", revision, cwd=ROSETTA_DIR)
    dirs = sorted({languages()[l]["rosetta"] for l in langs})
    _git("sparse-checkout", "init", "--no-cone", cwd=ROSETTA_DIR)
    patterns = ["/Task/*/00-META.yaml"] + [f"/Task/*/{d}/" for d in dirs]
    _git("sparse-checkout", "set", "--no-cone", *patterns, cwd=ROSETTA_DIR)
    _git("checkout", revision or "HEAD", cwd=ROSETTA_DIR)
    return _git("rev-parse", "HEAD", cwd=ROSETTA_DIR).strip()


def rosetta_listing() -> dict[str, set[str]]:
    """lang-dir -> set of task names, from the git tree (works before checkout)."""
    if not (ROSETTA_DIR / ".git").exists():
        ensure(RAW)
        _git("clone", "--filter=blob:none", "--no-checkout", "--depth", "1", ROSETTA_URL, str(ROSETTA_DIR))
    out = _git("ls-tree", "-r", "--name-only", "HEAD", "--", "Task", cwd=ROSETTA_DIR)
    tasks: dict[str, set[str]] = defaultdict(set)
    for line in out.splitlines():
        p = line.split("/")
        if len(p) == 4:
            tasks[p[2]].add(p[1])
    return tasks


def coverage(candidates: list[str], min_tasks: int = 150) -> list[dict]:
    """Greedy pilot helper: add languages in order of Rosetta coverage and report how many
    tasks every language in the set shares. Used to fix the final language set."""
    tasks = rosetta_listing()
    cfg = languages()
    by = {l: tasks.get(cfg[l]["rosetta"], set()) for l in candidates}
    chosen, shared, table = [], None, []
    remaining = set(candidates)
    if "python" in remaining:
        chosen, shared = ["python"], set(by["python"])
        remaining.discard("python")
        table.append(dict(added="python", n_langs=1, shared_tasks=len(shared), solo_tasks=len(by["python"])))
    while remaining:
        best = max(remaining, key=lambda l: len((shared if shared is not None else by[l]) & by[l]))
        shared = (shared if shared is not None else by[best]) & by[best]
        chosen.append(best)
        remaining.discard(best)
        table.append(dict(added=best, n_langs=len(chosen), shared_tasks=len(shared),
                          solo_tasks=len(by[best]), ok=len(shared) >= min_tasks))
    return table


def rosetta(langs: list[str], max_bytes: int = 20000, revision: str | None = None,
            max_tasks: int | None = None, shared_langs: list[str] | None = None, seed: int = 680) -> Path:
    """Build the Rosetta corpus. With max_tasks (pilot), keep only a random sample of tasks
    that every language in `shared_langs` solves."""
    with stage("corpus:rosetta", langs=langs) as info:
        sha = rosetta_fetch(langs, revision)
        cfg = languages()
        keep_tasks = None
        if max_tasks:
            listing = rosetta_listing()
            shared = set.intersection(*[listing[cfg[l]["rosetta"]] for l in (shared_langs or langs)])
            import random
            keep_tasks = set(random.Random(seed).sample(sorted(shared), min(max_tasks, len(shared))))
        rows = []
        skipped = defaultdict(int)
        for lang in langs:
            d = cfg[lang]["rosetta"]
            for f in sorted((ROSETTA_DIR / "Task").glob(f"*/{d}/*")):
                if not f.is_file():
                    continue
                if keep_tasks is not None and f.parent.parent.name not in keep_tasks:
                    continue
                b = f.read_bytes()
                if len(b) > max_bytes:
                    skipped[f"{lang}:too_large"] += 1
                    continue
                try:
                    text = b.decode("utf-8")
                except UnicodeDecodeError:
                    skipped[f"{lang}:not_utf8"] += 1
                    continue
                if not text.strip():
                    skipped[f"{lang}:empty"] += 1
                    continue
                if lang == "php" and "<?php" not in text and "<?" not in text:
                    text = "<?php\n" + text  # a PHP program starts with an opening tag
                rows.append(dict(source="rosetta", problem=f.parent.parent.name, lang=lang,
                                 variant=f.stem, path=str(f.relative_to(ROSETTA_DIR)), text=text))
        out = CORPUS / "rosetta.jsonl.gz"
        info["n"] = write_jsonl(out, rows)
        _meta("rosetta", url=ROSETTA_URL, commit=sha, max_bytes=max_bytes, skipped=dict(skipped), n=len(rows))
    return out


def _meta(source, **kw):
    ensure(CORPUS)
    (CORPUS / f"{source}.meta.json").write_text(json.dumps({"built": now_iso(), **kw}, indent=2))
