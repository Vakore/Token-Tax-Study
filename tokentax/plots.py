"""Report figures (matplotlib PNG + SVG). Palette: validated reference palette
(categorical blue/orange/aqua; diverging blue<->red with a gray neutral at parity 1)."""
from __future__ import annotations

import json

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402
from matplotlib.colors import LinearSegmentedColormap, TwoSlopeNorm  # noqa: E402

from .util import RESULTS, ensure, languages  # noqa: E402

SURFACE, INK, INK2, MUTED, GRID, AXIS = "#fcfcfb", "#0b0b0b", "#52514e", "#898781", "#e1e0d9", "#c3c2b7"
SERIES = ["#2a78d6", "#eb6834", "#1baf7a", "#eda100", "#e87ba4", "#008300", "#6250d6", "#e34948"]
DIVERGING = LinearSegmentedColormap.from_list(
    "parity", ["#104281", "#3987e5", "#9ec5f4", "#f0efec", "#f3b0ad", "#e34948", "#8f1f1e"])

plt.rcParams.update({
    "figure.facecolor": SURFACE, "axes.facecolor": SURFACE, "savefig.facecolor": SURFACE,
    "axes.edgecolor": AXIS, "axes.labelcolor": INK2, "xtick.color": MUTED, "ytick.color": INK2,
    "text.color": INK, "axes.grid": False, "grid.color": GRID, "grid.linewidth": 0.6,
    "axes.spines.top": False, "axes.spines.right": False, "font.size": 9, "axes.titlesize": 10,
    "axes.titleweight": "bold", "axes.titlelocation": "left", "legend.frameon": False,
})


def _names():
    return {k: v["name"] for k, v in languages().items()}


def _save(fig, path):
    fig.savefig(path.with_suffix(".png"), dpi=200, bbox_inches="tight")
    fig.savefig(path.with_suffix(".svg"), bbox_inches="tight")
    plt.close(fig)


def _legend_below(ax, ncol):
    ax.legend(loc="upper center", bbox_to_anchor=(0.5, -0.32 if ax.get_xlabel() else -0.15),
              ncol=ncol, fontsize=8, handlelength=1.2, columnspacing=1.4)


def _order(dec):
    return dec.groupby("lang").parity.apply(lambda x: np.exp(np.log(x).mean())).sort_values().index.tolist()


def heatmap(dec: pd.DataFrame, value: str, title: str, path):
    order = _order(dec)
    M = dec.pivot(index="lang", columns="tok", values=value).loc[order]
    cols = M.mean(0).sort_values().index
    M = M[cols]
    L = np.log2(M.values)
    lim = max(np.abs(L).max(), 0.05)
    fig, ax = plt.subplots(figsize=(1.0 + 0.85 * M.shape[1], 0.9 + 0.36 * M.shape[0]))
    im = ax.imshow(L, cmap=DIVERGING, norm=TwoSlopeNorm(0, -lim, lim), aspect="auto")
    names = _names()
    ax.set_yticks(range(len(M.index)), [names.get(l, l) for l in M.index])
    ax.set_xticks(range(len(cols)), cols, rotation=30, ha="right")
    for i in range(M.shape[0]):
        for j in range(M.shape[1]):
            v = M.values[i, j]
            ax.text(j, i, f"{v:.2f}", ha="center", va="center", fontsize=7.5,
                    color="#ffffff" if abs(np.log2(v)) > 0.6 * lim else INK)
    ax.tick_params(length=0)
    for s in ax.spines.values():
        s.set_visible(False)
    cb = fig.colorbar(im, ax=ax, fraction=0.04, pad=0.02)
    ticks = np.linspace(-lim, lim, 5)
    cb.set_ticks(ticks, labels=[f"{2 ** t:.2f}x" for t in ticks])
    cb.outline.set_visible(False)
    cb.ax.tick_params(colors=MUTED, length=0)
    ax.set_title(title)
    _save(fig, path)


def forest(dec: pd.DataFrame, tok: str, path):
    d = dec[dec.tok == tok].set_index("lang")
    order = _order(dec)
    names = _names()
    y = np.arange(len(order))
    fig, ax = plt.subplots(figsize=(6.2, 0.6 + 0.32 * len(order)))
    ax.axvline(1, color=AXIS, lw=1)
    for k, (col, lab, c, off) in enumerate([("parity", f"Parity ({tok})", SERIES[0], -0.14),
                                            ("verbosity", "Verbosity factor (any tokenizer)", SERIES[1], 0.14)]):
        x = d.loc[order, col].values
        lo, hi = d.loc[order, f"{col}_lo"].values, d.loc[order, f"{col}_hi"].values
        ax.hlines(y + off, lo, hi, color=c, lw=2)
        ax.plot(x, y + off, "o", color=c, ms=5, mec=SURFACE, mew=1.5, label=lab)
    ax.set_yticks(y, [names.get(l, l) for l in order])
    ax.set_xscale("log", base=2)
    lo_, hi_ = ax.get_xlim()
    cand = [0.25, 0.33, 0.5, 0.67, 0.75, 1, 1.25, 1.5, 1.75, 2, 2.5, 3, 4, 5, 6, 8]
    ax.set_xticks([t for t in cand if lo_ <= t <= hi_])
    ax.xaxis.set_major_formatter(matplotlib.ticker.FuncFormatter(lambda v, _: f"{v:g}x"))
    ax.xaxis.set_minor_locator(matplotlib.ticker.NullLocator())
    ax.grid(axis="x")
    ax.set_xlabel("relative to Python (log scale), 95% bootstrap CI")
    _legend_below(ax, 2)
    ax.set_title(f"Token premium over Python and its verbosity part ({tok})")
    _save(fig, path)


def decomposition(dec: pd.DataFrame, tok: str, path):
    d = dec[dec.tok == tok].set_index("lang")
    order = [l for l in _order(dec) if l != "python"]
    names = _names()
    y = np.arange(len(order))
    fig, ax = plt.subplots(figsize=(6.2, 0.6 + 0.36 * len(order)))
    v = np.log2(d.loc[order, "verbosity"].values)
    f = np.log2(d.loc[order, "fragmentation"].values)
    p = np.log2(d.loc[order, "parity"].values)
    ax.axvline(0, color=AXIS, lw=1)
    ax.barh(y - 0.19, v, height=0.36, color=SERIES[0], label="verbosity (more lexical units)")
    ax.barh(y + 0.19, f, height=0.36, color=SERIES[1], label="fragmentation (more tokens per unit)")
    ax.plot(p, y, "D", color=INK, ms=4.5, mec=SURFACE, mew=1.2, label="total premium = sum")
    ax.set_yticks(y, [names.get(l, l) for l in order])
    ticks = ax.get_xticks()
    ax.set_xticks(ticks, [f"{2 ** t:.2g}x" for t in ticks])
    ax.grid(axis="x")
    ax.set_xlabel("multiplicative factor vs Python (log2 axis)")
    _legend_below(ax, 3)
    ax.set_title(f"Premium split into verbosity and fragmentation ({tok})")
    _save(fig, path)


def rq3_change(df: pd.DataFrame, path, metric="tokens_per_unit"):
    """df: rows (lang, vocab, seed, rel_change) for balanced vs natural."""
    names = _names()
    langs = df.groupby("lang").rel_change.mean().sort_values().index.tolist()
    vocabs = sorted(df.vocab.unique())
    y = np.arange(len(langs))
    fig, ax = plt.subplots(figsize=(6.4, 0.7 + 0.34 * len(langs)))
    ax.axvspan(-2, 2, color="#f0efec", zorder=0, label="+/-2% equivalence margin")
    ax.axvline(0, color=AXIS, lw=1)
    w = 0.8 / max(1, len(vocabs))
    for k, vsz in enumerate(vocabs):
        g = df[df.vocab == vsz].groupby("lang").rel_change
        m, lo, hi = g.mean().loc[langs] * 100, g.min().loc[langs] * 100, g.max().loc[langs] * 100
        yy = y - 0.4 + w * (k + 0.5)
        ax.hlines(yy, lo, hi, color=SERIES[k], lw=2)
        ax.plot(m, yy, "o", color=SERIES[k], ms=5, mec=SURFACE, mew=1.2, label=f"vocab {vsz // 1000}K")
    ax.set_yticks(y, [names.get(l, l) for l in langs])
    ax.grid(axis="x")
    ax.set_xlabel(f"change in {metric.replace('_', ' ')}, balanced vs natural mix (%)  - lower is better;"
                  " bar = range over 3 corpus samples")
    _legend_below(ax, 4)
    ax.set_title("RQ3: effect of a language-balanced training mix")
    _save(fig, path)


def run(tag: str, tok: str = "o200k"):
    d = RESULTS / "analysis" / tag
    dec = pd.read_csv(d / "decomposition_L.csv")
    figs = d / "figures"
    ensure(figs)
    if tok not in set(dec.tok):
        tok = sorted(dec.tok.unique())[0]
    heatmap(dec, "parity", "Parity vs Python by tokenizer (T_lang / T_python)", figs / "heatmap_parity")
    heatmap(dec, "fragmentation", "Fragmentation factor by tokenizer ((T/L)_lang / (T/L)_python)",
            figs / "heatmap_fragmentation")
    forest(dec, tok, figs / f"forest_{tok}")
    decomposition(dec, tok, figs / f"decomposition_{tok}")
    print(f"figures written to {figs}")
