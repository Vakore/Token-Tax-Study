"""Uniform `count(texts) -> list[int]` wrappers around every tokenizer under study.

No special tokens are added (BOS/EOS would add a constant per file and bias parity
toward 1 for short programs). HF tokenizers are loaded at a pinned commit.
"""
from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import statistics
import threading
from functools import lru_cache
from pathlib import Path

from .util import CACHE, CONFIG, ensure, now_iso, tokenizer_specs

os.environ.setdefault("TOKENIZERS_PARALLELISM", "true")


class Tok:
    name: str

    def count(self, texts: list[str]) -> list[int]:
        raise NotImplementedError


class TiktokenTok(Tok):
    def __init__(self, name, spec):
        import tiktoken
        self.name, self.enc = name, tiktoken.get_encoding(spec["encoding"])

    def count(self, texts):
        return [len(x) for x in self.enc.encode_ordinary_batch(texts, num_threads=os.cpu_count() or 4)]


class HFTok(Tok):
    """Hugging Face tokenizer at a pinned revision.

    Loaded with `transformers.AutoTokenizer` (fast). Some older repos (CodeT5) fail to load
    under recent transformers; for those we fall back to the raw byte-level BPE files
    (vocab.json + merges.txt), which is the same RoBERTa-style tokenizer minus special tokens
    -- and special tokens are never added when counting anyway.
    """

    def __init__(self, name, spec):
        self.name, self.fast = name, None
        try:
            from transformers import AutoTokenizer
            self.tok = AutoTokenizer.from_pretrained(spec["repo"], revision=spec.get("revision"), use_fast=True)
            self.tok.model_max_length = 10 ** 9  # silence "sequence longer than" warnings
        except Exception as e:  # noqa: BLE001
            from huggingface_hub import hf_hub_download
            from tokenizers import ByteLevelBPETokenizer
            print(f"[tokenizers] AutoTokenizer failed for {spec['repo']} ({type(e).__name__}); "
                  "using vocab.json + merges.txt")
            v = hf_hub_download(spec["repo"], "vocab.json", revision=spec.get("revision"))
            m = hf_hub_download(spec["repo"], "merges.txt", revision=spec.get("revision"))
            self.fast = ByteLevelBPETokenizer(v, m, add_prefix_space=False)

    def count(self, texts):
        if self.fast is not None:
            return [len(e.ids) for e in self.fast.encode_batch(texts)]
        enc = self.tok(texts, add_special_tokens=False, return_attention_mask=False,
                       return_token_type_ids=False)
        return [len(x) for x in enc["input_ids"]]


class FileTok(Tok):
    """A tokenizer.json produced by RQ3 training."""

    def __init__(self, name, path):
        from tokenizers import Tokenizer
        self.name, self.tok = name, Tokenizer.from_file(str(path))

    def count(self, texts):
        return [len(e.ids) for e in self.tok.encode_batch(texts, add_special_tokens=False)]


class ClaudeTok(Tok):
    """Claude's tokenizer via the token-counting endpoint, minus the fixed message overhead.

    count_tokens wraps the text in a user message, which adds a constant number of tokens.
    We estimate it as 2*c(s) - c(s+s) over several probe strings s that end in a newline
    (so the doubled string splits at the seam) and subtract the median. Results are cached
    by content hash, so reruns cost nothing and are not rate limited.
    """

    def __init__(self, name, spec):
        from anthropic import Anthropic
        self.name, self.model = name, spec["model"]
        self.client = Anthropic()
        ensure(CACHE)
        self.db = sqlite3.connect(CACHE / "claude_counts.sqlite", check_same_thread=False)
        self.db.execute("create table if not exists c (h text primary key, model text, n int)")
        self.lock = threading.Lock()
        self.overhead = self._overhead()

    def _raw(self, text: str) -> int:
        # The API rejects whitespace-only content (400 "text content blocks must contain non-whitespace
        # text"). Return the overhead so count() yields 0. These are the solutions that are empty after
        # comment stripping, which the analysis drops anyway (L == 0).
        if not text.strip():
            return self.overhead if hasattr(self, "overhead") else 0
        h = hashlib.sha256((self.model + "\0" + text).encode()).hexdigest()
        with self.lock:
            row = self.db.execute("select n from c where h=?", (h,)).fetchone()
        if row:
            return row[0]
        import anthropic
        for attempt in range(6):
            try:
                n = self.client.messages.count_tokens(
                    model=self.model, messages=[{"role": "user", "content": text}]).input_tokens
                break
            except anthropic.RateLimitError:
                import time
                time.sleep(2 ** attempt)
        else:
            raise RuntimeError("count_tokens kept hitting rate limits")
        with self.lock:
            self.db.execute("insert or replace into c values (?,?,?)", (h, self.model, n))
            self.db.commit()
        return n

    def _overhead(self) -> int:
        probes = ["x = 1\n", "def f(a, b):\n    return a + b\n", "for i in range(10):\n    print(i)\n",
                  "int main() { return 0; }\n", "let x = [1; 2; 3]\n"]
        est = [2 * self._raw(s) - self._raw(s + s) for s in probes]
        ov = int(statistics.median(est))
        rec = {"model": self.model, "overhead_estimates": est, "overhead_used": ov, "measured": now_iso()}
        ensure(CACHE)
        (CACHE / "claude_overhead.json").write_text(json.dumps(rec, indent=2))
        print(f"[claude] per-message overhead estimates {est} -> using {ov}")
        return ov

    def count(self, texts):
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(int(os.environ.get("TOKENTAX_CLAUDE_THREADS", "4"))) as ex:
            return [max(0, n - self.overhead) for n in ex.map(self._raw, texts)]


@lru_cache(None)
def load(name: str) -> Tok:
    if name.startswith("file:"):
        p = Path(name[5:])
        return FileTok(p.parent.name, p)
    spec = tokenizer_specs()[name]
    kind = spec["kind"]
    if kind == "tiktoken":
        return TiktokenTok(name, spec)
    if kind == "hf":
        return HFTok(name, spec)
    if kind == "anthropic":
        return ClaudeTok(name, spec)
    raise ValueError(f"unknown tokenizer kind {kind}")


def default_names(spec: str | None = None) -> list[str]:
    """'' / None -> all non-optional; '+claude' -> defaults plus claude; 'a,b' -> exactly a,b."""
    specs = tokenizer_specs()
    base = [n for n, s in specs.items() if not s.get("optional")]
    if not spec:
        return base
    if spec.startswith("+"):
        return base + [x for x in spec[1:].split(",") if x]
    return [x for x in spec.split(",") if x]


def pin() -> dict:
    """Resolve current HF commit shas and tiktoken file hashes into config/tokenizers.lock.json."""
    import tiktoken
    from huggingface_hub import HfApi
    api, lock = HfApi(), {"resolved": now_iso(), "tiktoken_version": tiktoken.__version__, "tokenizers": {}}
    for name, s in tokenizer_specs().items():
        if s["kind"] == "hf":
            info = api.model_info(s["repo"], revision=s.get("revision"))
            lock["tokenizers"][name] = {"repo": s["repo"], "revision": info.sha,
                                        "configured_revision": s.get("revision")}
        elif s["kind"] == "tiktoken":
            enc = tiktoken.get_encoding(s["encoding"])
            h = hashlib.sha256(json.dumps(sorted((k.hex(), v) for k, v in enc._mergeable_ranks.items())).encode()).hexdigest()
            lock["tokenizers"][name] = {"encoding": s["encoding"], "n_vocab": enc.n_vocab, "ranks_sha256": h}
        else:
            lock["tokenizers"][name] = {"model": s.get("model"), "note": "API-side; not pinnable"}
    (CONFIG / "tokenizers.lock.json").write_text(json.dumps(lock, indent=2))
    return lock
