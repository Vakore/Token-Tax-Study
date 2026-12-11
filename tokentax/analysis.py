"""RQ1/RQ2: parity, verbosity/fragmentation decomposition, rank stability, mixed model.

    P[l,t] = T[l,t] / T[py,t] = (L[l] / L[py]) * ((T/L)[l,t] / (T/L)[py,t])
                                 verbosity        fragmentation

computed per problem, combined over problems by geometric mean, with a percentile
bootstrap over problems (10,000 resamples, shared across languages and tokenizers so the
intervals are mutually consistent). Because logs add, geo-mean P = geo-mean V x geo-mean F
holds exactly, also for the aggregated (median-over-variants) Rosetta data.
"""
from __future__ import annotations

import json
import warnings
from itertools import combinations
from pathlib import Path

import numpy as np
import pandas as pd
from scipy.stats import kendalltau

from .util import RESULTS, ensure, languages, stage, tokenizer_specs

REF = "python"


# ----------------------------------------------------------------------------- loading
def _handcheck_filter(df: pd.DataFrame, exclude_variants: str | None, only_problems: str | None) -> pd.DataFrame:
    """Robustness options for the hand check (both off by default).

    exclude_variants: CSV with problem, lang, variant and optionally final_verdict. Rows whose
        final_verdict is "partial" or "no" are dropped (every listed row if the column is absent).
    only_problems: CSV with a problem column; keep only those problems.
    """
    keys = ["problem", "lang", "variant"]
    if exclude_variants:
        ex = pd.read_csv(exclude_variants)
        if "final_verdict" in ex.columns:
            ex = ex[ex["final_verdict"].isin(["partial", "no"])]
        ex = ex[keys].drop_duplicates()
        hit = df[keys].drop_duplicates().merge(ex, on=keys)
        if len(hit) != len(ex):
            raise SystemExit(f"exclude list has {len(ex)} variants but only {len(hit)} are in the counts")
        df = df.merge(ex.assign(_x=1), on=keys, how="left")
        df = df[df["_x"].isna()].drop(columns="_x")
        print(f"[analysis] excluded {len(ex)} hand-checked variant(s) judged partial/no")
    if only_problems:
        keep = set(pd.read_csv(only_problems)["problem"])
        df = df[df["problem"].isin(keep)]
        print(f"[analysis] restricted to {len(keep)} problem(s) from {only_problems}")
    return df


def load_long(source: str, form: str = "formatted", max_err: float | None = 0.0,
              formatted_only: bool = False, tokenizers: list[str] | None = None,
              exclude_variants: str | None = None, only_problems: str | None = None) -> pd.DataFrame:
    df = pd.read_parquet(RESULTS / "counts" / f"{source}.parquet")
    df = _handcheck_filter(df, exclude_variants, only_problems)
    keys = ["problem", "lang", "variant"]
    # Quality filters, decided on the formatted form and applied to every form so that forms
    # stay comparable:
    #  * always: drop solutions that are empty once comments are stripped (L == 0). Rosetta's
    #    "Comments" task and some commented-out Java files consist only of comments; they have
    #    no code to measure and would make ratios infinite.
    #  * max_err: drop variants tree-sitter cannot parse (REPL transcripts, prose, fragments);
    #    languages without a grammar are kept.
    #  * formatted_only: keep only solutions the formatter accepted.
    q = df[df.form == "formatted"].copy()
    keep = q["L"] > 0
    n_empty = int((~keep).sum())
    if max_err is not None:
        keep &= q["ts_error_frac"].isna() | (q["ts_error_frac"] <= max_err)
    if formatted_only:
        keep &= q["fmt_ok"]
    if n_empty:
        print(f"[analysis] dropped {n_empty} solution(s) that are empty after comment stripping")
    df = df.merge(q.loc[keep, keys], on=keys)
    df = df[df.form == form]
    tcols = [c for c in df.columns if c.startswith("T_")]
    if tokenizers:
        tcols = [f"T_{t}" for t in tokenizers if f"T_{t}" in df.columns]
    long = df.melt(id_vars=keys + ["L", "ast_named", "ast_leaves", "bytes", "chars"],
                   value_vars=tcols, var_name="tok", value_name="T")
    long["tok"] = long["tok"].str[2:]
    long = long.dropna(subset=["T"])
    long["T"] = long["T"].astype(float)
    return long


def aggregate(long: pd.DataFrame, how: str = "median") -> pd.DataFrame:
    """One value per (problem, lang, tok): median (main) or min over contributor variants."""
    f = {"median": "median", "min": "min"}[how]
    g = long.groupby(["problem", "lang", "tok"], as_index=False)
    return g.agg(T=("T", f), L=("L", f), A=("ast_named", f), bytes=("bytes", f),
                 n_variants=("variant", "nunique"))


def complete_cases(agg: pd.DataFrame, langs: list[str]) -> pd.DataFrame:
    agg = agg[agg.lang.isin(langs)]
    n_tok = agg.tok.nunique()
    cnt = agg.groupby("problem").size()
    full = cnt[cnt == len(langs) * n_tok].index
    return agg[agg.problem.isin(full)]


# ----------------------------------------------------------------------------- bootstrap
def boot_weights(n: int, B: int = 10_000, seed: int = 680) -> np.ndarray:
    """Multinomial resampling weights (B x n), each row sums to 1."""
    rng = np.random.default_rng(seed)
    W = rng.multinomial(n, np.full(n, 1.0 / n), size=B).astype(np.float32)
    return W / n


def geo_ci(logx: np.ndarray, W: np.ndarray):
    """logx: (n, k) per-problem log ratios -> point, lo, hi (geo means, 95% percentile CI)."""
    pt = np.exp(logx.mean(0))
    bs = np.exp(W @ logx)
    lo, hi = np.percentile(bs, [2.5, 97.5], axis=0)
    return pt, lo, hi


# ----------------------------------------------------------------------------- RQ1 / RQ2
def decompose(agg: pd.DataFrame, langs: list[str], B: int = 10_000, unit: str = "L") -> pd.DataFrame:
    """Parity P, verbosity V and fragmentation F with bootstrap CIs, per (lang, tok)."""
    problems = sorted(agg.problem.unique())
    W = boot_weights(len(problems), B)
    out = []
    piv_unit = agg.drop_duplicates(["problem", "lang"]).pivot(index="problem", columns="lang", values=unit)
    piv_unit = piv_unit.loc[problems, langs].astype(float)
    logV = np.log(piv_unit.values) - np.log(piv_unit[[REF]].values)
    for tok, sub in agg.groupby("tok"):
        piv = sub.pivot(index="problem", columns="lang", values="T").loc[problems, langs].astype(float)
        logP = np.log(piv.values) - np.log(piv[[REF]].values)
        logF = logP - logV
        P = geo_ci(logP, W)
        V = geo_ci(logV, W)
        F = geo_ci(logF, W)
        # share of the (log) premium due to verbosity, with its own bootstrap interval
        mP, mV = logP.mean(0), logV.mean(0)
        bP, bV = W @ logP, W @ logV
        with np.errstate(divide="ignore", invalid="ignore"):
            share = np.where(np.abs(mP) > 1e-9, mV / mP, np.nan)
            bshare = np.where(np.abs(bP) > 1e-9, bV / bP, np.nan)
        with np.errstate(all="ignore"), warnings.catch_warnings():
            warnings.simplefilter("ignore", RuntimeWarning)  # Python column is all-NaN by definition
            s_lo, s_hi = np.nanpercentile(bshare, [2.5, 97.5], axis=0)
        tl = piv.values / piv_unit.values
        for j, lang in enumerate(langs):
            out.append(dict(tok=tok, lang=lang, n_problems=len(problems), unit=unit,
                            parity=P[0][j], parity_lo=P[1][j], parity_hi=P[2][j],
                            verbosity=V[0][j], verbosity_lo=V[1][j], verbosity_hi=V[2][j],
                            fragmentation=F[0][j], fragmentation_lo=F[1][j], fragmentation_hi=F[2][j],
                            verbosity_share=share[j], verbosity_share_lo=s_lo[j], verbosity_share_hi=s_hi[j],
                            tokens_per_unit=float(np.exp(np.log(tl[:, j]).mean())),
                            mean_tokens=float(piv.values[:, j].mean())))
    return pd.DataFrame(out)


def rank_stability(dec: pd.DataFrame, recent_only: bool = False) -> tuple[pd.DataFrame, list[dict]]:
    specs = tokenizer_specs()
    d = dec if not recent_only else dec[dec.tok.map(lambda t: specs.get(t, {}).get("recent", True))]
    piv = d.pivot(index="lang", columns="tok", values="parity")
    piv = piv.drop(index=REF, errors="ignore")
    rows = []
    for a, b in combinations(piv.columns, 2):
        tau, p = kendalltau(piv[a], piv[b])
        rows.append(dict(tok_a=a, tok_b=b, kendall_tau=tau, p=p))
    # "surprising reorderings": cheapest third under one tokenizer, most expensive third under another
    ranks = piv.rank(axis=0)
    n = len(piv)
    lo_cut, hi_cut = n / 3, n - n / 3
    flags = []
    for lang in piv.index:
        cheap = [t for t in piv.columns if ranks.loc[lang, t] <= lo_cut]
        dear = [t for t in piv.columns if ranks.loc[lang, t] > hi_cut]
        if cheap and dear:
            flags.append(dict(lang=lang, cheapest_third_under=cheap, dearest_third_under=dear))
    return pd.DataFrame(rows), flags


def interaction_table(dec: pd.DataFrame) -> pd.DataFrame:
    """Two-way decomposition of the mean log parity matrix (lang x tok) into language main
    effect, tokenizer main effect and interaction; reports variance shares."""
    M = np.log(dec.pivot(index="lang", columns="tok", values="parity").drop(index=REF, errors="ignore"))
    grand = M.values.mean()
    a = M.mean(1).values[:, None] - grand
    b = M.mean(0).values[None, :] - grand
    inter = M.values - grand - a - b
    tot = ((M.values - grand) ** 2).sum()
    res = pd.DataFrame(inter, index=M.index, columns=M.columns)
    res.attrs["shares"] = {"language": float((a ** 2).sum() * M.shape[1] / tot),
                           "tokenizer": float((b ** 2).sum() * M.shape[0] / tot),
                           "interaction": float((inter ** 2).sum() / tot)}
    return res


def mixed_model(agg: pd.DataFrame, max_rows: int | None = None) -> dict:
    """log T ~ language * tokenizer + (1 | problem); LRT of the interaction (ML fits)."""
    import statsmodels.formula.api as smf
    from scipy.stats import chi2
    d = agg.copy()
    d["logT"] = np.log(d["T"])
    if max_rows and len(d) > max_rows:
        keep = d.problem.drop_duplicates().sample(frac=max_rows / len(d), random_state=0)
        d = d[d.problem.isin(keep)]
    lang_term = f"C(lang, Treatment('{REF}'))"
    full = smf.mixedlm(f"logT ~ {lang_term} * C(tok)", d, groups=d["problem"]).fit(reml=False, method="lbfgs")
    add = smf.mixedlm(f"logT ~ {lang_term} + C(tok)", d, groups=d["problem"]).fit(reml=False, method="lbfgs")
    lr = 2 * (full.llf - add.llf)
    df_diff = len(full.fe_params) - len(add.fe_params)
    inter = full.fe_params[[k for k in full.fe_params.index if ":" in k]]
    return {
        "n_rows": int(len(d)), "n_problems": int(d.problem.nunique()),
        "llf_full": float(full.llf), "llf_additive": float(add.llf),
        "lr_stat": float(lr), "df": int(df_diff), "p_value": float(chi2.sf(lr, df_diff)),
        "problem_re_var": float(full.cov_re.iloc[0, 0]), "resid_var": float(full.scale),
        "max_abs_interaction_pct": float((np.exp(inter.abs().max()) - 1) * 100) if len(inter) else 0.0,
        "interaction_terms_pct": {k: float((np.exp(v) - 1) * 100) for k, v in inter.items()},
        "aic_full": float(full.aic) if np.isfinite(full.aic) else None,
        "aic_additive": float(add.aic) if np.isfinite(add.aic) else None,
    }


# ----------------------------------------------------------------------------- driver
def run(source: str, langs: list[str], form: str = "formatted", agg_how: str = "median",
        max_err: float | None = 0.0, formatted_only: bool = False, B: int = 10_000,
        tokenizers: list[str] | None = None, tag: str | None = None, mixed: bool = True,
        exclude_rq2: list[str] | None = None, exclude_variants: str | None = None,
        only_problems: str | None = None) -> Path:
    tag = tag or f"{source}-{form}-{agg_how}"
    outdir = RESULTS / "analysis" / tag
    ensure(outdir)
    with stage(f"analysis:{tag}"):
        long = load_long(source, form, max_err if source != "humanevalx" else None, formatted_only, tokenizers,
                         exclude_variants, only_problems)
        agg = complete_cases(aggregate(long, agg_how), langs)
        if agg.empty:
            raise SystemExit(f"no problem has all of {langs} after filtering")
        langs = [l for l in langs if l in set(agg.lang)]
        agg.to_csv(outdir / "per_problem.csv.gz", index=False)
        dec = decompose(agg, langs, B, unit="L")
        dec_ast = decompose(agg.dropna(subset=["A"]), langs, B, unit="A") if agg["A"].notna().all() else None
        if exclude_rq2:
            dec["rq2_excluded"] = dec.lang.isin(exclude_rq2)
        dec.to_csv(outdir / "decomposition_L.csv", index=False)
        if dec_ast is not None:
            dec_ast.to_csv(outdir / "decomposition_AST.csv", index=False)
        taus, flags = rank_stability(dec)
        taus_r, flags_r = rank_stability(dec, recent_only=True)
        taus.to_csv(outdir / "rank_tau_all.csv", index=False)
        taus_r.to_csv(outdir / "rank_tau_recent.csv", index=False)
        inter = interaction_table(dec)
        inter.to_csv(outdir / "interaction_log_parity.csv")
        summary = {
            "source": source, "form": form, "aggregate": agg_how, "languages": langs,
            "bootstrap_resamples": B,
            "n_problems": int(agg.problem.nunique()), "tokenizers": sorted(agg.tok.unique()),
            "variants_per_cell_median": float(agg.n_variants.median()),
            "kendall_tau_all_mean": float(taus.kendall_tau.mean()),
            "kendall_tau_recent_mean": float(taus_r.kendall_tau.mean()) if len(taus_r) else None,
            "reorderings_all": flags, "reorderings_recent": flags_r,
            "variance_shares_log_parity": inter.attrs["shares"],
        }
        if mixed:
            try:
                summary["mixed_model"] = mixed_model(agg, max_rows=60_000)
            except Exception as e:  # convergence problems should not kill the run
                summary["mixed_model"] = {"error": f"{type(e).__name__}: {e}"}
        (outdir / "summary.json").write_text(json.dumps(summary, indent=2, default=str))
        _markdown(outdir, dec, dec_ast, summary)
    print(f"analysis written to {outdir}")
    return outdir


def _fmt(x, lo, hi):
    return f"{x:.3f} [{lo:.3f}, {hi:.3f}]"


def _markdown(outdir: Path, dec: pd.DataFrame, dec_ast, s: dict):
    names = {k: v["name"] for k, v in languages().items()}
    lines = [f"# {s['source']} / {s['form']} / {s['aggregate']}", "",
             f"{s['n_problems']} problems x {len(s['languages'])} languages x {len(s['tokenizers'])} tokenizers. "
             f"Geometric means over problems, 95% bootstrap CIs ({s['bootstrap_resamples']:,} resamples).", ""]
    piv = dec.assign(cell=[_fmt(a, b, c) for a, b, c in zip(dec.parity, dec.parity_lo, dec.parity_hi)]) \
             .pivot(index="lang", columns="tok", values="cell")
    order = dec.groupby("lang").parity.apply(lambda x: np.exp(np.log(x).mean())).sort_values().index
    piv = piv.loc[order].rename(index=names)
    lines += ["## RQ1 - parity vs Python (T_lang / T_python)", "", piv.to_markdown(), ""]
    lines += [f"Mean Kendall tau of language ordering: all tokenizers {s['kendall_tau_all_mean']:.3f}, "
              f"recent tokenizers {s['kendall_tau_recent_mean']:.3f}.", ""]
    if s["reorderings_recent"]:
        lines += ["Reorderings among recent tokenizers (cheapest third under one, dearest third under another):", ""]
        lines += [f"- {names.get(f['lang'], f['lang'])}: cheap under {f['cheapest_third_under']}, "
                  f"dear under {f['dearest_third_under']}" for f in s["reorderings_recent"]] + [""]
    vs = s["variance_shares_log_parity"]
    lines += [f"Variance of mean log parity: language {vs['language']:.1%}, tokenizer {vs['tokenizer']:.1%}, "
              f"interaction {vs['interaction']:.1%}.", ""]
    v = dec.drop_duplicates("lang").set_index("lang")
    lines += ["## RQ2 - verbosity factor (tokenizer-independent, L_lang / L_python)", "",
              "| language | verbosity [95% CI] |", "|---|---|"]
    lines += [f"| {names.get(l, l)} | {_fmt(v.loc[l, 'verbosity'], v.loc[l, 'verbosity_lo'], v.loc[l, 'verbosity_hi'])} |"
              for l in order] + [""]
    fp = dec.assign(cell=[_fmt(a, b, c) for a, b, c in zip(dec.fragmentation, dec.fragmentation_lo, dec.fragmentation_hi)]) \
            .pivot(index="lang", columns="tok", values="cell").loc[order].rename(index=names)
    lines += ["## RQ2 - fragmentation factor ((T/L)_lang / (T/L)_python)", "", fp.to_markdown(), ""]
    sh = dec.pivot(index="lang", columns="tok", values="verbosity_share").loc[order].rename(index=names)
    lines += ["## RQ2 - share of log premium due to verbosity (log V / log P)", "",
              "Values near 1: premium is verbosity; near 0: fragmentation; outside [0,1]: the factors "
              "pull in opposite directions. Undefined when parity is ~1.", "", sh.round(2).to_markdown(), ""]
    if dec_ast is not None:
        va = dec_ast.drop_duplicates("lang").set_index("lang")
        lines += ["## RQ2 robustness - verbosity with AST nodes in place of L", "",
                  "| language | verbosity_AST [95% CI] |", "|---|---|"]
        lines += [f"| {names.get(l, l)} | {_fmt(va.loc[l, 'verbosity'], va.loc[l, 'verbosity_lo'], va.loc[l, 'verbosity_hi'])} |"
                  for l in order] + [""]
    mm = s.get("mixed_model")
    if mm and "error" not in mm:
        lines += ["## Mixed-effects model: log T ~ language x tokenizer + (1 | problem)", "",
                  f"LRT for the interaction: chi2({mm['df']}) = {mm['lr_stat']:.1f}, p = {mm['p_value']:.3g}; "
                  f"largest interaction term {mm['max_abs_interaction_pct']:.1f}% "
                  f"({mm['n_rows']} rows, {mm['n_problems']} problems).", ""]
    elif mm:
        lines += [f"Mixed model failed: {mm['error']}", ""]
    (outdir / "report.md").write_text("\n".join(lines))
