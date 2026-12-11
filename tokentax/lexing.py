"""Pygments-based lexical analysis: comment stripping, lexical-unit counts, minification.

Lexical units (L) are the non-whitespace tokens produced by the language's Pygments lexer,
with whitespace tokens filtered out (the Lab 0 pitfall) and consecutive string-literal tokens
merged, so that a string literal counts as one unit no matter how the lexer splits its
delimiters, escapes and body. Comments are removed before counting.
"""
from __future__ import annotations

import re
from functools import lru_cache

from pygments.lexers import get_lexer_by_name
from pygments.token import Comment, Error, Name, Operator, Punctuation, String, Text, Whitespace

from .util import languages

_KEEP_COMMENT = (Comment.Preproc, Comment.PreprocFile)  # C/C++ #include, #define ...


@lru_cache(None)
def lexer_for(lang: str, inline: bool = True):
    alias = languages()[lang]["pygments"]
    opts = dict(stripnl=False, ensurenl=False, stripall=False)
    if alias == "php":
        opts["startinline"] = inline  # PHP without an opening tag is lexed as code
    return get_lexer_by_name(alias, **opts)


def tokens(lang: str, text: str):
    inline = not (lang == "php" and "<?" in text)
    return list(lexer_for(lang, inline).get_tokens(text))


def is_ws(ttype, value: str) -> bool:
    # some lexers tag layout with other types (C's newline after a directive is Comment.Preproc)
    return ttype in Whitespace or (value.strip() == "" and ttype not in String)


def is_comment(ttype, docstrings: bool = True) -> bool:
    if ttype in Comment:
        return not any(ttype in k for k in _KEEP_COMMENT)
    return docstrings and ttype in String.Doc


_BLANKS = re.compile(r"\n[ \t]*(?:\n[ \t]*)+\n")


def tidy(text: str) -> str:
    """Strip trailing whitespace and collapse runs of blank lines to one."""
    lines = [ln.rstrip() for ln in text.replace("\r\n", "\n").replace("\r", "\n").split("\n")]
    out, blank = [], False
    for ln in lines:
        if ln == "":
            if not blank and out:
                out.append("")
            blank = True
        else:
            out.append(ln)
            blank = False
    while out and out[-1] == "":
        out.pop()
    return "\n".join(out) + "\n"


def strip_comments(lang: str, text: str, docstrings: bool = True) -> str:
    """Remove comments (and Python-style docstrings) using the Pygments token stream.

    A removed comment is replaced by the newlines it contained (so line structure is kept)
    or by one space if it was inline (so `a/*x*/b` does not become `ab`). Lines left empty
    are collapsed by `tidy`; the formatter that runs afterwards re-normalizes layout.
    """
    out = []
    for ttype, value in tokens(lang, text):
        if is_comment(ttype, docstrings):
            k = value.count("\n")
            out.append("\n" * k if k else " ")
        else:
            out.append(value)
    return tidy(_drop_comment_only_lines("".join(out), text))


def _drop_comment_only_lines(stripped: str, original: str) -> str:
    # Lines that now contain only whitespace are dropped by tidy() as blank lines; nothing
    # else to do. Kept as a hook so the behaviour is documented in one place.
    return stripped


# Multi-character operators, longest first. Pygments is inconsistent here: some lexers emit
# `::` or `<<` as one token, others (C/C++) emit one token per character, and some glue
# punctuation together (`);` in PHP). Every run of adjacent operator/punctuation characters
# is therefore re-split by maximal munch over this table, the same way for every language.
_OPS = sorted({
    ">>>=", "<<=", ">>=", "===", "!==", "**=", "//=", "...", "..=", "::=", "<=>", "?.", "?:", "??=",
    "::", "->", "=>", "<-", "|>", "<|", ">>", "<<", "<=", ">=", "==", "!=", "&&", "||", "++", "--",
    "+=", "-=", "*=", "/=", "%=", "&=", "|=", "^=", "**", "//", "..", "??", ":=", "=~", "!~", "/=",
    "@@", "%%", "<>", "=<", "#{", "${", "\\\\",
}, key=len, reverse=True)
_OPCHARS = set("~!@#$%^&*-+=|\\:;,.<>/?()[]{}")


def _split_ops(run: str) -> int:
    i = n = 0
    while i < len(run):
        for op in _OPS:
            if run.startswith(op, i):
                i += len(op)
                break
        else:
            i += 1
        n += 1
    return n


_PARTS = re.compile(r"\w+|[^\w\s]+")


def _split_ops_and_words(value: str) -> int:
    n = 0
    for m in _PARTS.finditer(value):
        t = m.group()
        n += 1 if (t[0].isalnum() or t[0] == "_") else _split_ops(t)
    return n


def lexical_units(lang: str, text: str) -> dict:
    """Count lexical units L (whitespace filtered, comments excluded, strings merged,
    operator/punctuation runs re-split by maximal munch)."""
    n_units = n_err = n_raw = 0
    prev_string = False
    oprun = ""
    pending_hash = False  # C/C++/C# `#` + directive name (`#include`) is one unit

    def flush():
        nonlocal oprun, n_units
        if oprun:
            n_units += _split_ops(oprun)
            oprun = ""

    for ttype, value in tokens(lang, text):
        if is_ws(ttype, value) or value == "":
            flush()
            prev_string = False
            continue
        if is_comment(ttype, docstrings=False) and ttype not in String:
            flush()
            prev_string = False
            continue
        n_raw += 1
        if ttype in Error:
            n_err += 1
        if ttype in String:
            flush()
            if not prev_string:
                n_units += 1
            prev_string = True
            continue
        prev_string = False
        if pending_hash:
            pending_hash = False
            if ttype in Comment.Preproc and value.isalpha():
                continue  # already counted with the '#'
        if ttype in Comment.Preproc and value == "#":
            flush()
            n_units += 1
            pending_hash = True
            continue
        if ttype in Name.Namespace and len(value) > 1 and not value.isidentifier():
            flush()  # `java.util.*`, `a.b.c`: count the parts, as a parser does
            n_units += _split_ops_and_words(value)
            continue
        if (ttype in Operator or ttype in Punctuation or ttype in Text) and set(value) <= _OPCHARS:
            oprun += value
            continue
        flush()
        n_units += 1
    flush()
    return {"L": n_units, "L_unmerged": n_raw, "lex_errors": n_err}


# ----------------------------------------------------------------------------- minification
_WORD = re.compile(r"[\w$]", re.UNICODE)
_NONCOMBINING = set("()[]{},;\"'`")


def _wordish(ch: str) -> bool:
    return bool(_WORD.match(ch)) or (ord(ch) > 127 and ch.isalnum())


def _space_needed(a: str, b: str) -> bool:
    """Would deleting the space between chars a and b risk merging two tokens?"""
    if a in _NONCOMBINING or b in _NONCOMBINING:
        return False
    wa, wb = _wordish(a), _wordish(b)
    if wa != wb:          # identifier next to an operator: `x = 1` -> `x=1`
        return False
    return True           # word-word (`return x`) or op-op (`a - -b`) keep one space


def minify(lang: str, text: str) -> str:
    """Conservative minification of comment-stripped code (newlines are always kept).

    full  : drop intra-line spaces where safe, remove indentation (Python keeps one space
            per block level), keep C/C# preprocessor lines intact apart from space runs.
    light : remove indentation, collapse runs of spaces to one.
    lines : only trailing whitespace and blank lines are removed (layout-sensitive: Haskell).
    """
    level = languages()[lang]["minify"]
    if level == "lines":
        return "\n".join(ln.rstrip() for ln in text.split("\n") if ln.strip()) + "\n"

    # Build a stream of ('t', text) / ('s', None) / ('n', indent_width) items.
    items: list[tuple[str, object]] = [("n", 0)]
    merged: list[tuple[object, str]] = []
    for ttype, value in tokens(lang, text):  # merge adjacent whitespace tokens ("\n" + "    ")
        if merged and is_ws(ttype, value) and is_ws(*merged[-1]):
            merged[-1] = (Whitespace, merged[-1][1] + value)
        else:
            merged.append((ttype, value))
    for ttype, value in merged:
        if not value:
            continue
        if is_ws(ttype, value):
            if "\n" in value:
                tail = value.rsplit("\n", 1)[1]
                items.append(("n", len(tail.expandtabs(4))))
            else:
                items.append(("s", None))
        else:
            # a non-whitespace token may itself end with a newline (some lexers do this)
            if value.endswith("\n") and ttype not in String:
                items.append(("t", value.rstrip("\n")))
                items.append(("n", 0))
            else:
                items.append(("t", value))

    lines: list[list[tuple[str, object]]] = []
    indents: list[int] = []
    for kind, val in items:
        if kind == "n":
            lines.append([])
            indents.append(val)  # type: ignore[arg-type]
        else:
            lines[-1].append((kind, val))

    out_lines = []
    stack = [0]
    python_like = lang == "python"
    for ind, line in zip(indents, lines):
        toks = [t for t in line]
        while toks and toks[0][0] == "s":
            toks.pop(0)
        while toks and toks[-1][0] == "s":
            toks.pop()
        if not toks:
            continue
        first = toks[0][1]
        preproc = lang in ("cpp", "csharp") and str(first).startswith("#")
        buf = []
        for i, (kind, val) in enumerate(toks):
            if kind == "t":
                buf.append(val)
                continue
            if buf and buf[-1] == " ":
                continue
            prev = buf[-1][-1] if buf and buf[-1] else ""
            nxt = next((v for k, v in toks[i + 1:] if k == "t"), "")
            if not prev or not nxt:
                continue
            if level == "light" or preproc or _space_needed(prev, nxt[0]):
                buf.append(" ")
        body = "".join(buf)
        if python_like:
            while ind < stack[-1]:
                stack.pop()
            if ind > stack[-1]:
                stack.append(ind)
            body = " " * (len(stack) - 1) + body
        out_lines.append(body)
    return "\n".join(out_lines) + "\n"
