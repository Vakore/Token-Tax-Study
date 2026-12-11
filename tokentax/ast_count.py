"""tree-sitter AST measures: named-node count (the AST alternative to L) and leaf count.

Leaves are terminal syntax nodes, with any node whose type mentions "string" or "char"
counted as one leaf (mirrors how lexical units merge string literals), comments excluded.
The leaf count is a second, independent lexer used to cross-check Pygments (threats section).
"""
from __future__ import annotations

from functools import lru_cache

from .util import languages

_ATOMIC = ("string", "char", "heredoc", "regex", "template_string", "variable_name")
_INTERP = ("interpolat", "substitution")


def _leaves(n) -> int:
    if n.child_count == 0:
        return 1 if n.end_byte > n.start_byte else 0
    return sum(_leaves(c) for c in n.children if "comment" not in c.type)


def _interp_units(n) -> int:
    """Units a string literal adds beyond 1 for its interpolations: each `${expr}` splits the
    literal (one more piece) and contributes the expression's own leaves -- the same count the
    Pygments-based L gives."""
    extra, stack = 0, list(n.children)
    while stack:
        c = stack.pop()
        if any(k in c.type for k in _INTERP):
            extra += max(0, _leaves(c) - 1)
        else:
            stack.extend(c.children)
    return extra


@lru_cache(None)
def parser_for(lang: str):
    name = languages()[lang].get("treesitter")
    if not name:
        return None
    try:
        import tree_sitter_language_pack as tslp
        return tslp.get_parser(name)
    except Exception as e:  # grammar missing / download failed
        print(f"[ast] no tree-sitter grammar for {lang}: {e}")
        return None


def _is_comment(node) -> bool:
    return "comment" in node.type


def ast_counts(lang: str, text: str) -> dict:
    p = parser_for(lang)
    if p is None:
        return {"ast_named": None, "ast_leaves": None, "ts_error": None, "ts_error_frac": None}
    data = text.encode("utf-8")
    tree = p.parse(data)
    named = leaves = 0
    err_bytes = 0
    stack = [tree.root_node]
    while stack:
        n = stack.pop()
        if _is_comment(n):
            continue
        if n.is_error or n.is_missing:
            err_bytes += max(1, n.end_byte - n.start_byte)
            if n.is_error:
                stack.extend(n.children)
            continue
        if n.is_named:
            named += 1
        atomic = n.is_named and any(k in n.type for k in _ATOMIC)
        if n.child_count == 0 or atomic:
            if n.end_byte > n.start_byte:
                leaves += 1 + (_interp_units(n) if atomic else 0)
            continue
        stack.extend(n.children)
    return {
        "ast_named": named,
        "ast_leaves": leaves,
        "ts_error": bool(tree.root_node.has_error),
        "ts_error_frac": round(min(1.0, err_bytes / max(1, len(data))), 4),
    }
