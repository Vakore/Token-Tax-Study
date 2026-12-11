"""Normalization: comment stripping, standard formatter, conservative minification.

Every solution is stored in four forms:
  raw        the text as found in the source (line endings normalized)
  stripped   comments (and Python docstrings) removed, blank-line runs collapsed
  formatted  `stripped` passed through the language's standard formatter  <- main analysis
  minified   `formatted` with layout whitespace removed where it is safe (see lexing.minify)
If the formatter is missing or rejects the input, `formatted` falls back to `stripped`
and `fmt_status` records why, so the share of formatter-normalized solutions can be
reported per language and the analysis can be restricted to them (`--formatted-only`).
"""
from __future__ import annotations

import hashlib
from functools import lru_cache
import json
import os
import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from tqdm import tqdm

from .lexing import minify, strip_comments, tidy
from .util import CACHE, CORPUS, NORMALIZED, ROOT, ensure, languages, read_jsonl, stage, write_jsonl

TOOLS_BIN = ROOT / "tools" / "bin"
NODE_DIR = ROOT / "tools" / "node"
TIMEOUT = int(os.environ.get("TOKENTAX_FMT_TIMEOUT", "60"))


def _env():
    env = dict(os.environ)
    extra = [str(TOOLS_BIN), str(NODE_DIR / "node_modules" / ".bin"), str(ROOT / "tools" / "nodejs" / "bin"),
             str(ROOT / ".venv" / "bin"),
             str(Path.home() / ".dotnet" / "tools"), str(Path.home() / ".cargo" / "bin"),
             str(Path.home() / ".local" / "bin"), str(Path.home() / ".ghcup" / "bin"),
             str(Path.home() / ".opam" / "default" / "bin")]
    env["PATH"] = os.pathsep.join(extra + [env.get("PATH", "")])
    env.setdefault("DOTNET_CLI_TELEMETRY_OPTOUT", "1")
    return env


ENV = _env()

# name -> (mode, argv, file suffix, accepted return codes)
#   mode "stdin": text on stdin, formatted text on stdout
#   mode "file" : text written to a temp file, formatter rewrites it in place
FORMATTERS = {
    "black":              ("stdin", ["black", "-q", "-"], ".py", {0}),
    "google-java-format": ("stdin", ["google-java-format", "-"], ".java", {0}),
    "prettier-babel":     ("stdin", ["prettier", "--parser", "babel"], ".js", {0}),
    "prettier-ts":        ("stdin", ["prettier", "--parser", "typescript"], ".ts", {0}),
    "prettier-php":       ("stdin", ["prettier", "--parser", "php", "--plugin", "@prettier/plugin-php"], ".php", {0}),
    "clang-format":       ("stdin", ["clang-format", "--style=Google", "--assume-filename=main.cpp"], ".cpp", {0}),
    "gofmt":              ("stdin", ["gofmt"], ".go", {0}),
    "rustfmt":            ("stdin", ["rustfmt", "--edition", "2021", "--emit", "stdout"], ".rs", {0}),
    "csharpier":          ("file", ["csharpier", "format", "{file}"], ".cs", {0}),
    "rufo":               ("stdin", ["rufo"], ".rb", {0, 3}),
    "ktlint":             ("file", ["ktlint", "--format", "--log-level=error", "{file}"], ".kt", {0, 1}),
    "ocamlformat":        ("stdin", ["ocamlformat", "--enable-outside-detected-project", "--impl", "-"], ".ml", {0}),
    "ormolu":             ("stdin", ["ormolu", "--no-cabal"], ".hs", {0}),
    "raco-fmt":           ("file", ["raco", "fmt", "-i", "{file}"], ".rkt", {0}),
}


def formatter_available(name: str) -> bool:
    return name in FORMATTERS and shutil.which(FORMATTERS[name][1][0], path=ENV["PATH"]) is not None


_VERSION_ARGS = {"gofmt": None, "raco-fmt": ["raco", "pkg", "show", "fmt"]}


@lru_cache(None)
def formatter_version(fmt: str) -> str:
    """Version string of a formatter; part of the cache key, so upgrading a formatter
    never reuses output produced by an older version."""
    if fmt not in FORMATTERS or not formatter_available(fmt):
        return "missing"
    argv = _VERSION_ARGS.get(fmt, [FORMATTERS[fmt][1][0], "--version"])
    if argv is None:
        argv = ["go", "version"]
    try:
        p = subprocess.run(argv, capture_output=True, text=True, timeout=60, env=ENV)
        out = (p.stdout + p.stderr).strip().splitlines()
        return " ".join(l for l in out if "JAVA_TOOL_OPTIONS" not in l)[:200]
    except (OSError, subprocess.TimeoutExpired):
        return "unknown"


def _cache_path(fmt: str, text: str) -> Path:
    h = hashlib.sha256((fmt + "\0" + formatter_version(fmt) + "\0" + text).encode()).hexdigest()
    return CACHE / "fmt" / h[:2] / f"{h}.json"


def run_formatter(fmt: str, text: str) -> tuple[str | None, str]:
    """Return (formatted_text or None, status)."""
    if fmt not in FORMATTERS:
        return None, "no-formatter"
    if not formatter_available(fmt):
        return None, "formatter-missing"
    cp = _cache_path(fmt, text)
    if cp.exists():
        d = json.loads(cp.read_text())
        return d["out"], d["status"]
    mode, argv, suffix, ok_rc = FORMATTERS[fmt]
    cwd = str(NODE_DIR) if fmt.startswith("prettier") and NODE_DIR.exists() else None
    out, status = None, "ok"
    try:
        if mode == "stdin":
            p = subprocess.run(argv, input=text, capture_output=True, text=True, timeout=TIMEOUT,
                               env=ENV, cwd=cwd)
            if p.returncode in ok_rc and p.stdout.strip():
                out = p.stdout
            else:
                status = f"rejected(rc={p.returncode}): {p.stderr.strip()[:200]}"
        else:
            with tempfile.TemporaryDirectory() as td:
                f = Path(td) / f"Main{suffix}"
                f.write_text(text, encoding="utf-8")
                p = subprocess.run([a.replace("{file}", str(f)) for a in argv], capture_output=True,
                                   text=True, timeout=TIMEOUT, env=ENV, cwd=td)
                err = (p.stderr + p.stdout)
                parse_failed = "Not a valid Kotlin file" in err or "Parse error" in err
                if p.returncode in ok_rc and not parse_failed:
                    out = f.read_text(encoding="utf-8")
                else:
                    status = f"rejected(rc={p.returncode}): {err.strip()[:200]}"
    except subprocess.TimeoutExpired:
        status = "timeout"
    except OSError as e:
        status = f"oserror: {e}"
    if out is not None:
        out = tidy(out)
    ensure(cp.parent)
    cp.write_text(json.dumps({"out": out, "status": status}))
    return out, status


# Formatters with slow start-up (JVM, .NET) are run once per batch of files. A file counts
# as rejected if its name appears on a stderr/stdout line matching the failure pattern.
BATCH = {
    "google-java-format": (["google-java-format", "--replace"], ".java", r"error:"),
    "ktlint": (["ktlint", "--format", "--log-level=error"], ".kt", r"Not a valid Kotlin file|Parse error"),
    "csharpier": (["csharpier", "format"], ".cs", r"[Ee]rror|[Ff]ailed"),
}


def _prep(rec: dict) -> str:
    raw = rec["text"].replace("\r\n", "\n").replace("\r", "\n")
    return raw if raw.endswith("\n") else raw + "\n"


def prefill_batch(fmt: str, texts: list[str], chunk: int = 200, jobs: int = 2) -> None:
    """Format many texts with one process per chunk and store results in the cache."""
    import re
    argv, suffix, fail_pat = BATCH[fmt]
    todo = sorted({t for t in texts if not _cache_path(fmt, t).exists()})
    if not todo or not formatter_available(fmt):
        return
    fail_re = re.compile(fail_pat)
    name_re = re.compile(rf"F\d{{5}}{re.escape(suffix)}")

    def run_chunk(part: list[str]):
        with tempfile.TemporaryDirectory() as td:
            files = []
            for i, t in enumerate(part):
                f = Path(td) / f"F{i:05d}{suffix}"
                f.write_text(t, encoding="utf-8")
                files.append(f)
            try:
                p = subprocess.run(argv + [f.name for f in files], capture_output=True, text=True,
                                   timeout=TIMEOUT * 20, env=ENV, cwd=td)
                log = p.stdout + "\n" + p.stderr
            except subprocess.TimeoutExpired:
                log = None
            bad = set()
            if log is not None:
                for line in log.splitlines():
                    if fail_re.search(line):
                        bad.update(name_re.findall(line))
            for f, t in zip(files, part):
                if log is None:
                    out, status = None, "timeout(batch)"
                elif f.name in bad:
                    out, status = None, "rejected(batch)"
                else:
                    out, status = tidy(f.read_text(encoding="utf-8")), "ok"
                cp = _cache_path(fmt, t)
                ensure(cp.parent)
                cp.write_text(json.dumps({"out": out, "status": status}))

    parts = [todo[i:i + chunk] for i in range(0, len(todo), chunk)]
    with ThreadPoolExecutor(jobs) as ex:
        list(tqdm(ex.map(run_chunk, parts), total=len(parts), desc=f"batch {fmt}"))


def normalize_record(rec: dict) -> dict:
    lang, raw = rec["lang"], _prep(rec)
    fmt = languages()[lang].get("formatter")
    stripped = strip_comments(lang, raw)
    formatted, status = run_formatter(fmt, stripped) if fmt else (None, "no-formatter")
    if formatted is None and lang == "python":
        # Removing a docstring can leave an empty body; retry with docstrings kept.
        alt = strip_comments(lang, raw, docstrings=False)
        f2, s2 = run_formatter(fmt, alt)
        if f2 is not None:
            stripped, formatted, status = alt, f2, "ok(docstrings-kept)"
    fmt_ok = formatted is not None
    if not fmt_ok:
        formatted = stripped
    out = {k: v for k, v in rec.items() if k != "text"}
    out.update(raw=raw, stripped=stripped, formatted=formatted, minified=minify(lang, formatted),
               fmt_ok=fmt_ok, fmt_status=status)
    return out


def normalize_source(source: str, jobs: int | None = None, limit: int | None = None) -> Path:
    src = CORPUS / f"{source}.jsonl.gz"
    dst = NORMALIZED / f"{source}.jsonl.gz"
    recs = list(read_jsonl(src))
    if limit:
        recs = recs[:limit]
    jobs = jobs or max(1, (os.cpu_count() or 2))
    with stage(f"normalize:{source}", n=len(recs)):
        cfg = languages()
        for fmt in BATCH:
            texts = [strip_comments(r["lang"], _prep(r)) for r in recs if cfg[r["lang"]].get("formatter") == fmt]
            prefill_batch(fmt, texts, jobs=max(1, jobs // 2))
        with ThreadPoolExecutor(jobs) as ex:
            rows = list(tqdm(ex.map(normalize_record, recs), total=len(recs), desc=f"normalize {source}"))
        write_jsonl(dst, rows)
    _report(rows, source)
    return dst


def _report(rows, source):
    from collections import Counter
    tot, ok = Counter(), Counter()
    for r in rows:
        tot[r["lang"]] += 1
        ok[r["lang"]] += r["fmt_ok"]
    print(f"\nformatter coverage for {source}:")
    for lang in sorted(tot):
        print(f"  {lang:12s} {ok[lang]:6d}/{tot[lang]:<6d} ({100 * ok[lang] / tot[lang]:5.1f}%)")


SMOKE = {
    "python": "def f(x):\n  return x+1\n",
    "java": "class A { int f(int x){return x+1;} }\n",
    "javascript": "const f=(x)=>{return x+1}\n",
    "typescript": "const f=(x:number):number=>{return x+1}\n",
    "cpp": "int f(int x){return x+1;}\n",
    "go": "package main\nfunc f(x int) int {return x+1}\n",
    "rust": "fn f(x: i32)->i32{x+1}\n",
    "csharp": "class A { int F(int x){return x+1;} }\n",
    "php": "<?php\nfunction f($x){return $x+1;}\n",
    "ruby": "def f(x)\n  x+1\nend\n",
    "kotlin": "fun f(x: Int): Int { return x+1 }\n",
    "ocaml": "let f x = x+1\n",
    "haskell": "f :: Int -> Int\nf x = x+1\n",
    "racket": "#lang racket\n(define (f x) (+ x 1))\n",
}


def doctor() -> dict:
    """Check every formatter on a tiny snippet; returns {lang: status}."""
    res = {}
    for lang, cfg in languages().items():
        fmt = cfg.get("formatter")
        if not fmt:
            res[lang] = "none (by design)"
            continue
        if not formatter_available(fmt):
            res[lang] = f"MISSING ({FORMATTERS[fmt][1][0]})"
            continue
        cp = _cache_path(fmt, SMOKE[lang])
        if cp.exists():
            cp.unlink()
        out, status = run_formatter(fmt, SMOKE[lang])
        res[lang] = "ok" if out else f"FAILS: {status}"
    return res
