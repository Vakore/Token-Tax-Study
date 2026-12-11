"""Paths, config loading, JSONL I/O and resource accounting shared by every stage."""
from __future__ import annotations

import gzip
import json
import os
import platform
import resource
import time
from contextlib import contextmanager
from datetime import datetime, timezone
from functools import lru_cache
from pathlib import Path

import yaml

ROOT = Path(os.environ.get("TOKENTAX_ROOT", Path(__file__).resolve().parent.parent))
CONFIG = ROOT / "config"
DATA = Path(os.environ.get("TOKENTAX_DATA", ROOT / "data"))
RESULTS = Path(os.environ.get("TOKENTAX_RESULTS", ROOT / "results"))
RAW = DATA / "raw"
CORPUS = DATA / "corpus"
NORMALIZED = DATA / "normalized"
CACHE = DATA / "cache"


def ensure(*dirs: Path) -> None:
    for d in dirs:
        d.mkdir(parents=True, exist_ok=True)


@lru_cache(None)
def load_yaml(name: str) -> dict:
    with open(CONFIG / name, encoding="utf-8") as f:
        return yaml.safe_load(f) or {}


def languages() -> dict:
    return load_yaml("languages.yaml")


def tokenizer_specs() -> dict:
    return load_yaml("tokenizers.yaml")["tokenizers"]


def _open(path: Path, mode: str, gz: bool | None = None):
    path = Path(path)
    if gz if gz is not None else path.suffix == ".gz":
        return gzip.open(path, mode + "t", encoding="utf-8")
    return open(path, mode, encoding="utf-8")


def read_jsonl(path: Path):
    with _open(path, "r") as f:
        for line in f:
            if line.strip():
                yield json.loads(line)


def write_jsonl(path: Path, rows) -> int:
    ensure(Path(path).parent)
    n = 0
    tmp = Path(str(path) + ".tmp")
    with _open(tmp, "w", gz=Path(path).suffix == ".gz") as f:
        for r in rows:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")
            n += 1
    tmp.replace(path)
    return n


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _cpu_seconds() -> float:
    s = resource.getrusage(resource.RUSAGE_SELF)
    c = resource.getrusage(resource.RUSAGE_CHILDREN)
    return s.ru_utime + s.ru_stime + c.ru_utime + c.ru_stime


@contextmanager
def stage(name: str, **extra):
    """Record wall-clock and CPU time of a pipeline stage in results/resources.jsonl.

    The proposal requires every figure to report CPU-hours, API spend and wall-clock.
    Stages that spend money add `api_usd` to `extra` via the yielded dict.
    """
    ensure(RESULTS)
    info = {"stage": name, "started": now_iso(), "host": platform.node(),
            "cpus": os.cpu_count(), **extra}
    t0, c0 = time.perf_counter(), _cpu_seconds()
    print(f"[tokentax] >>> {name}", flush=True)
    try:
        yield info
        info["status"] = "ok"
    except BaseException as e:  # noqa: BLE001 - we re-raise
        info["status"] = f"error: {type(e).__name__}: {e}"
        raise
    finally:
        info["wall_s"] = round(time.perf_counter() - t0, 2)
        info["cpu_s"] = round(_cpu_seconds() - c0, 2)
        info.setdefault("api_usd", 0.0)
        with open(RESULTS / "resources.jsonl", "a", encoding="utf-8") as f:
            f.write(json.dumps(info) + "\n")
        print(f"[tokentax] <<< {name}: wall {info['wall_s']}s, cpu {info['cpu_s']}s, {info['status']}",
              flush=True)
