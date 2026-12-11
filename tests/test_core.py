import ast

import numpy as np
import pandas as pd

from tokentax.analysis import decompose
from tokentax.lexing import lexical_units, minify, strip_comments


def test_decomposition_is_exact():
    rng = np.random.default_rng(0)
    rows = []
    for p in range(30):
        for lang in ["python", "java", "go"]:
            L = int(rng.integers(20, 200))
            for tok in ["a", "b"]:
                rows.append(dict(problem=p, lang=lang, tok=tok, L=L, A=L, T=int(L * rng.uniform(0.8, 2.0))))
    d = decompose(pd.DataFrame(rows), ["python", "java", "go"], B=200)
    assert np.allclose(d.parity, d.verbosity * d.fragmentation)
    assert np.allclose(d[d.lang == "python"].parity, 1.0)


def test_strip_comments_keeps_preprocessor():
    src = "#include <vector>\n// hello\nint f(){ /* x */ return 1; }\n"
    out = strip_comments("cpp", src)
    assert "#include" in out and "hello" not in out and "x */" not in out


def test_python_docstring_removed_and_strings_kept():
    src = 'def f():\n    """doc"""\n    s = "keep"  # c\n    return s\n'
    out = strip_comments("python", src)
    assert "doc" not in out and '"keep"' in out and "# c" not in out


def test_minified_python_still_parses():
    src = ("def f(a, b):\n    if a > b:\n        return [x for x in range(a) if x % 2 == 0]\n"
           "    else:\n        return {'k': (a, b)}\n\n\nclass C:\n    def g(self):\n        return not -1\n")
    ast.parse(minify("python", src))


def test_lexical_units_merge_strings():
    assert lexical_units("python", 'x = "a\\nb"\n')["L"] == 3
