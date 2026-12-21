"""결과 분석: 지표 계산, 부트스트랩 신뢰구간, 논문용 표·그림 생성.

출력 (results/summary/):
  metrics.csv              구성별 모든 지표 (+95% 신뢰구간)
  diff_vs_baseline.csv     F16 대비 차이와 대응 부트스트랩 신뢰구간
  tables.md                사람이 읽는 요약표
  paper_tab_agreement.tex  논문 표 2 본문 행
  paper_tab_position.tex   논문 표 3 본문 행
  paper_tab_langgap.tex    논문 표 4 본문 행
  fig_qwen3_pairwise.png   그림 1
  fig_qwen3_pairwise_pgfplots.tex  그림 1 좌표 (논문 tikz 에 붙여넣기)
  kudge_reference.csv      KUDGE 원 논문 저장소의 대형 심판 결과(참고용)
"""
from __future__ import annotations

import json
from pathlib import Path

import numpy as np
import pandas as pd

from .config import EXP, MODELS, RESULTS_DIR, ROOT, log
from .data import load_task
from .parse import parse as parse_verdict

SUMMARY = RESULTS_DIR / "summary"
MODE = "strict"


# ------------------------------------------------------------------ 결과 읽기
def _load_raw(path: Path, mode: str | None = None) -> pd.DataFrame:
    rows = []
    with open(path, encoding="utf-8") as f:
        for line in f:
            try:
                rows.append(json.loads(line))
            except json.JSONDecodeError:
                pass
    if not rows:
        return pd.DataFrame()
    df = pd.DataFrame(rows)
    # 같은 id 가 여러 번 있으면(재시도) 오류 없는 마지막 기록을 우선
    df["_ok"] = df["error_kind"].isna()
    df["_ord"] = np.arange(len(df))
    df = df.sort_values(["_ok", "_ord"]).groupby("id", as_index=False).tail(1)
    df = df.drop(columns=["_ok", "_ord"]).set_index("id")
    if mode is not None and "raw" in df.columns:  # 저장된 원문에서 판정을 다시 추출
        task = path.stem
        df["pred"] = [parse_verdict(task, r, mode) for r in df["raw"]]
    return df


def discover(results_root: Path) -> list[tuple[str, str, Path]]:
    out = []
    if not results_root.exists():
        return out
    for d in sorted(results_root.iterdir()):
        if d.is_dir() and "__" in d.name:
            m, q = d.name.split("__", 1)
            out.append((m, q, d))
    return out


# ------------------------------------------------------------------ 지표
def _pearson(x, y):
    if len(x) < 3 or np.std(x) == 0 or np.std(y) == 0:
        return np.nan
    return float(np.corrcoef(x, y)[0, 1])


def pointwise_arrays(df: pd.DataFrame, items: list[dict]):
    gold = np.array([r["gold"] for r in items], dtype=float)
    vals = []
    for r in items:
        v = df["pred"].get(r["id"]) if r["id"] in df.index else None
        vals.append(np.nan if v is None or (isinstance(v, float) and np.isnan(v)) else v)
    pred = np.array(vals, dtype=float)
    present = np.array([r["id"] in df.index for r in items])
    return gold, pred, present


def pointwise_metrics(gold, pred) -> dict:
    parsed = ~np.isnan(pred)
    correct = parsed & (np.abs(pred - gold) < 1)  # |차이| ≤ 0.5 (KUDGE off-by-0.5 와 동일)
    return {
        "pt_acc": float(correct.mean()),                                   # 실패=오답
        "pt_acc_parsed": float(correct[parsed].mean()) if parsed.any() else np.nan,  # KUDGE 방식(실패 제외)
        "pt_pearson": _pearson(gold[parsed], pred[parsed]),
        "pt_mae": float(np.abs(pred[parsed] - gold[parsed]).mean()) if parsed.any() else np.nan,
        "pt_fail": float(1 - parsed.mean()),
    }


def pair_arrays(df: pd.DataFrame, items: list[dict]):
    """문항 단위 배열: gold(원래 순서 기준), 원래/뒤바꾼 순서의 예측."""
    by_item = {}
    for r in items:
        by_item.setdefault(r["item"], {})[r["order"]] = r
    keys = sorted(by_item)
    gold, p_orig, p_swap, meta = [], [], [], []
    for k in keys:
        o, s = by_item[k]["orig"], by_item[k]["swap"]
        gold.append(o["gold"])
        p_orig.append(_ab(df["pred"].get(o["id"])) if o["id"] in df.index else None)
        p_swap.append(_ab(df["pred"].get(s["id"])) if s["id"] in df.index else None)
        meta.append({x: o.get(x) for x in ("subset", "lang", "difficulty")})
    return np.array(gold, dtype=object), np.array(p_orig, dtype=object), np.array(p_swap, dtype=object), meta, keys


def _ab(x):
    return x if x in ("A", "B") else None


def _flip(x):
    return {"A": "B", "B": "A"}.get(x)


def pair_metrics(gold, p_orig, p_swap, prefix: str) -> dict:
    gold_swap = np.array([_flip(g) for g in gold], dtype=object)
    ok_o = np.array([p is not None and p == g for p, g in zip(p_orig, gold)])
    ok_s = np.array([p is not None and p == g for p, g in zip(p_swap, gold_swap)])
    parsed_o = np.array([p is not None for p in p_orig])
    parsed_s = np.array([p is not None for p in p_swap])
    both = parsed_o & parsed_s
    # 위치 일관성: 두 순서에서 같은 '응답'을 골랐는가 (원래 순서 기준으로 환산)
    same = np.array([b and (po == _flip(ps)) for b, po, ps in zip(both, p_orig, p_swap)])
    incons = both & ~same
    first_pos = np.array([po == "A" for po in p_orig])  # 일관되지 않으면 두 번 다 같은 글자 → 'A'면 첫 자리 선호
    n = len(gold)
    out = {
        f"{prefix}_acc": float((ok_o.mean() + ok_s.mean()) / 2),          # 두 순서 평균, 실패=오답
        f"{prefix}_acc_orig": float(ok_o.mean()),
        f"{prefix}_acc_orig_parsed": float(ok_o[parsed_o].mean()) if parsed_o.any() else np.nan,  # KUDGE 방식
        f"{prefix}_pc": float(same.mean()),                               # 위치 일관성 (실패=비일관)
        f"{prefix}_pc_parsed": float(same[both].mean()) if both.any() else np.nan,
        f"{prefix}_first_pos": float(first_pos[incons].mean()) if incons.any() else np.nan,
        f"{prefix}_both_correct": float((ok_o & ok_s).mean()),
        f"{prefix}_fail": float(1 - (parsed_o.sum() + parsed_s.sum()) / (2 * n)),
        f"{prefix}_n": n,
    }
    # Cohen's kappa (원래 순서, 판정 실패 제외)
    if parsed_o.sum() > 5:
        y = np.array([g == "A" for g in gold[parsed_o]], dtype=float)
        x = np.array([p == "A" for p in p_orig[parsed_o]], dtype=float)
        po = (x == y).mean()
        pe = x.mean() * y.mean() + (1 - x.mean()) * (1 - y.mean())
        out[f"{prefix}_kappa"] = float((po - pe) / (1 - pe)) if pe < 1 else np.nan
    return out


# ------------------------------------------------------------------ 부트스트랩
def _boot_idx(n, B, rng):
    return rng.integers(0, n, size=(B, n))


def boot_ci(stat_fn, n, B, rng):
    vals = np.array([stat_fn(ix) for ix in _boot_idx(n, B, rng)], dtype=float)
    vals = vals[~np.isnan(vals)]
    if len(vals) == 0:
        return np.nan, np.nan
    return float(np.percentile(vals, 2.5)), float(np.percentile(vals, 97.5))


# ------------------------------------------------------------------ 메인
def analyze(results_root: Path | None = None, summary_dir: Path | None = None,
            mode: str = "strict") -> pd.DataFrame:
    global SUMMARY, MODE
    MODE = mode
    results_root = results_root or RESULTS_DIR / "raw"
    SUMMARY = summary_dir or (RESULTS_DIR / "summary")
    SUMMARY.mkdir(parents=True, exist_ok=True)
    B = int(EXP["bootstrap"]["n"])
    seed = int(EXP["bootstrap"]["seed"])
    model_order = {m["name"]: i for i, m in enumerate(MODELS)}
    display = {m["name"]: m["display"] for m in MODELS}
    params = {m["name"]: m["params_b"] for m in MODELS}
    q_order = {q: i for i, q in enumerate(EXP["quants"])}

    items = {t: load_task(t) for t in ("pointwise", "pairwise", "challenge")}
    rows, arrays = [], {}
    for mname, quant, d in discover(results_root):
        row = {"model": mname, "display": display.get(mname, mname), "params_b": params.get(mname),
               "quant": quant}
        arr = {}
        rng = np.random.default_rng(seed)
        # 점수형
        p = d / "pointwise.jsonl"
        if p.exists():
            df = _load_raw(p, mode)
            gold, pred, present = pointwise_arrays(df, items["pointwise"])
            row["pt_coverage"] = float(present.mean())
            if present.any():
                g, pr = gold[present], pred[present]
                row.update(pointwise_metrics(g, pr))
                lo, hi = boot_ci(lambda ix: pointwise_metrics(g[ix], pr[ix])["pt_acc"], len(g), B, rng)
                row["pt_acc_lo"], row["pt_acc_hi"] = lo, hi
                lo, hi = boot_ci(lambda ix: _pearson(g[ix][~np.isnan(pr[ix])], pr[ix][~np.isnan(pr[ix])]),
                                 len(g), B, rng)
                row["pt_pearson_lo"], row["pt_pearson_hi"] = lo, hi
                arr["pt"] = (np.array([r["id"] for r, ok in zip(items["pointwise"], present) if ok]), g, pr)
        # 쌍대 비교형
        p = d / "pairwise.jsonl"
        if p.exists():
            df = _load_raw(p, mode)
            gold, po, ps, _, keys = pair_arrays(df, items["pairwise"])
            present = np.array([(f"{k}-AB" in df.index) and (f"{k}-BA" in df.index) for k in keys])
            row["pa_coverage"] = float(present.mean())
            if present.any():
                g, a, b = gold[present], po[present], ps[present]
                row.update(pair_metrics(g, a, b, "pa"))
                for key in ("pa_acc", "pa_pc"):
                    lo, hi = boot_ci(lambda ix, key=key: pair_metrics(g[ix], a[ix], b[ix], "pa")[key], len(g), B, rng)
                    row[f"{key}_lo"], row[f"{key}_hi"] = lo, hi
                arr["pa"] = (np.array(keys)[present], g, a, b)
        # Challenge (언어 × 난이도)
        p = d / "challenge.jsonl"
        if p.exists():
            df = _load_raw(p, mode)
            gold, po, ps, meta, keys = pair_arrays(df, items["challenge"])
            present = np.array([(f"{k}-AB" in df.index) and (f"{k}-BA" in df.index) for k in keys])
            subsets = np.array([m["subset"] for m in meta])
            row["ch_coverage"] = float(present.mean())
            for sub in ("Korean-Easy", "English-Easy", "Korean-Hard", "English-Hard"):
                mask = present & (subsets == sub)
                if mask.any():
                    tag = "ch_" + sub.replace("-", "_").lower()
                    row.update(pair_metrics(gold[mask], po[mask], ps[mask], tag))
                    arr[tag] = (gold[mask], po[mask], ps[mask])
            for diff in ("easy", "hard"):
                ke, ee = f"ch_korean_{diff}", f"ch_english_{diff}"
                if ke in arr and ee in arr:
                    row[f"gap_{diff}"] = row[f"{ee}_acc"] - row[f"{ke}_acc"]

                    def gap_stat(_ix, ke=ke, ee=ee):
                        gk, ak, bk = arr[ke]
                        ge, ae, be = arr[ee]
                        i1 = rng.integers(0, len(gk), len(gk))
                        i2 = rng.integers(0, len(ge), len(ge))
                        return (pair_metrics(ge[i2], ae[i2], be[i2], "x")["x_acc"]
                                - pair_metrics(gk[i1], ak[i1], bk[i1], "x")["x_acc"])
                    row[f"gap_{diff}_lo"], row[f"gap_{diff}_hi"] = boot_ci(gap_stat, 1, B, rng)
        meta_p = d / "meta.json"
        if meta_p.exists():
            meta = json.loads(meta_p.read_text(encoding="utf-8"))
            row["gpu"] = meta.get("gpu")
            row["n_parallel"] = meta.get("n_parallel")
            row["llama_cpp_tag"] = (meta.get("llama_cpp") or {}).get("tag")
        rows.append(row)
        arrays[(mname, quant)] = arr

    if not rows:
        log("분석할 결과가 없습니다. results/raw/ 아래에 결과 폴더가 있는지 확인하세요.")
        return pd.DataFrame()
    res = pd.DataFrame(rows)
    res["_m"] = res["model"].map(model_order).fillna(99)
    res["_q"] = res["quant"].map(q_order).fillna(99)
    res = res.sort_values(["_m", "_q"]).drop(columns=["_m", "_q"]).reset_index(drop=True)
    res.to_csv(SUMMARY / "metrics.csv", index=False, encoding="utf-8-sig")

    diffs = _diff_vs_baseline(res, arrays, B, seed)
    diffs.to_csv(SUMMARY / "diff_vs_baseline.csv", index=False, encoding="utf-8-sig")
    _write_tables(res, diffs)
    _write_paper_snippets(res)
    _write_figure(res)
    _write_kudge_reference()
    log(f"분석 완료 → {SUMMARY}")
    return res


def _diff_vs_baseline(res, arrays, B, seed) -> pd.DataFrame:
    base_q = EXP["baseline_quant"]
    out = []
    for (m, q), arr in arrays.items():
        if q == base_q or (m, base_q) not in arrays:
            continue
        base = arrays[(m, base_q)]
        rng = np.random.default_rng(seed)
        row = {"model": m, "quant": q, "baseline": base_q}
        if "pt" in arr and "pt" in base:
            ids_q, gq, pq = arr["pt"]
            ids_b, gb, pb = base["pt"]
            common = np.intersect1d(ids_q, ids_b)
            iq = pd.Index(ids_q).get_indexer(common)
            ib = pd.Index(ids_b).get_indexer(common)
            g, x, y = gq[iq], pq[iq], pb[ib]

            def d_acc(ix):
                return pointwise_metrics(g[ix], x[ix])["pt_acc"] - pointwise_metrics(g[ix], y[ix])["pt_acc"]
            row["d_pt_acc"] = d_acc(np.arange(len(g)))
            row["d_pt_acc_lo"], row["d_pt_acc_hi"] = boot_ci(d_acc, len(g), B, rng)
        if "pa" in arr and "pa" in base:
            kq, gq, aq, bq = arr["pa"]
            kb, gb, ab, bb = base["pa"]
            common = np.intersect1d(kq, kb)
            iq = pd.Index(kq).get_indexer(common)
            ib = pd.Index(kb).get_indexer(common)
            for key in ("pa_acc", "pa_pc"):
                def d(ix, key=key):
                    return (pair_metrics(gq[iq][ix], aq[iq][ix], bq[iq][ix], "pa")[key]
                            - pair_metrics(gb[ib][ix], ab[ib][ix], bb[ib][ix], "pa")[key])
                row[f"d_{key}"] = d(np.arange(len(common)))
                row[f"d_{key}_lo"], row[f"d_{key}_hi"] = boot_ci(d, len(common), B, rng)
        out.append(row)
    df = pd.DataFrame(out)
    for c in [c for c in df.columns if c.startswith("d_") and not c.endswith(("_lo", "_hi"))]:
        df[c.replace("d_", "sig_")] = ~((df[f"{c}_lo"] <= 0) & (df[f"{c}_hi"] >= 0))
    return df


def _pct(x, nd=1):
    return "" if pd.isna(x) else f"{100 * x:.{nd}f}"


def _r(x):
    return "" if pd.isna(x) else f"{x:.2f}".replace("0.", ".", 1) if x >= 0 else f"{x:.2f}".replace("-0.", "-.", 1)


def _write_tables(res: pd.DataFrame, diffs: pd.DataFrame) -> None:
    cols = ["display", "quant", "pt_acc", "pt_acc_parsed", "pt_pearson", "pt_fail", "pa_acc", "pa_acc_orig_parsed",
            "pa_pc", "pa_first_pos", "pa_fail", "gap_easy", "gap_hard"]
    t = res[[c for c in cols if c in res.columns]].copy()
    for c in t.columns:
        if c not in ("display", "quant", "pt_pearson"):
            t[c] = t[c].map(lambda v: _pct(v))
    if "pt_pearson" in t:
        t["pt_pearson"] = t["pt_pearson"].map(_r)
    mode_note = ("판정 추출: **strict** (KUDGE 공식 형식만 인정 — 형식 준수까지 포함한 신뢰도)"
                 if MODE == "strict" else
                 "판정 추출: **robust** (형식을 조금 어긴 명시적 판정도 인정 — 판단 능력 자체)")
    lines = ["# 실험 결과 요약", "", mode_note, "",
             "- pt_acc: 점수형 정확도(|차이|≤0.5, 판정 실패=오답), pt_acc_parsed: KUDGE 방식(실패 제외)",
             "- pa_acc: 쌍대 비교 정확도(두 순서 평균, 실패=오답), pa_acc_orig_parsed: KUDGE 방식",
             "- pa_pc: 위치 일관성, pa_first_pos: 비일관 문항 중 첫 번째 응답 선택 비율",
             "- gap_easy/hard: Challenge 영어 정확도 − 한국어 정확도 (%p)", "",
             t.to_markdown(index=False), ""]
    if not diffs.empty:
        lines += ["# F16 대비 차이 (95% 부트스트랩 신뢰구간이 0을 포함하지 않으면 유의)", ""]
        d = diffs.copy()
        for c in [c for c in d.columns if c.startswith("d_")]:
            d[c] = d[c].map(lambda v: "" if pd.isna(v) else f"{100 * v:+.1f}")
        lines.append(d.to_markdown(index=False))
    (SUMMARY / "tables.md").write_text("\n".join(lines), encoding="utf-8")


def _v(s):
    return f"\\val{{{s}}}" if s != "" else "--"


def _write_paper_snippets(res: pd.DataFrame) -> None:
    quants = EXP["quants"]
    agr, pos, gap = [], [], []
    for m in MODELS:
        sub = res[res["model"] == m["name"]].set_index("quant")
        if sub.empty:
            continue
        name = m["display"]
        cells = []
        for q in quants:
            if q in sub.index:
                r = sub.loc[q]
                cells += [_v(_pct(r.get("pt_acc"))), _v(_r(r.get("pt_pearson"))), _v(_pct(r.get("pa_acc"))),
                          _v(_pct(r.get("pt_fail")))]
            else:
                cells += ["--"] * 4
        agr.append(f"{name} & " + " & ".join(cells) + r" \\")
        pos.append(f"{name} & " + " & ".join(_v(_pct(sub.loc[q].get("pa_pc"))) if q in sub.index else "--"
                                            for q in quants) + r" \\")
        if "gap_easy" in sub.columns:
            gap.append(f"{name} & " + " & ".join(_v(_pct(sub.loc[q].get("gap_easy"))) if q in sub.index else "--"
                                                for q in quants) + r" \\")
    if "gap_easy" in res.columns:
        means = [_v(_pct(res[res["quant"] == q]["gap_easy"].mean())) for q in quants]
        gap.append(r"\midrule")
        gap.append("평균 & " + " & ".join(means) + r" \\")
    head = "% 자동 생성: python ksj.py analyze — 논문 표의 \\midrule 과 \\bottomrule 사이 행을 이것으로 교체\n"
    (SUMMARY / "paper_tab_agreement.tex").write_text(head + "\n".join(agr) + "\n", encoding="utf-8")
    (SUMMARY / "paper_tab_position.tex").write_text(head + "\n".join(pos) + "\n", encoding="utf-8")
    (SUMMARY / "paper_tab_langgap.tex").write_text(head + "\n".join(gap) + "\n", encoding="utf-8")


def _write_figure(res: pd.DataFrame) -> None:
    quants = EXP["quants"]
    q3 = [m for m in MODELS if m["name"].startswith("qwen3")]
    lines = ["% 자동 생성: 논문 그림 1 의 \\addplot coordinates 를 이것으로 교체"]
    try:
        import matplotlib
        matplotlib.use("Agg")
        import matplotlib.pyplot as plt
        fig, ax = plt.subplots(figsize=(4.2, 3.0), dpi=200)
    except Exception:  # noqa: BLE001
        ax = None
    for m in q3:
        sub = res[res["model"] == m["name"]].set_index("quant")
        xs = [q for q in quants if q in sub.index and not pd.isna(sub.loc[q].get("pa_acc", np.nan))]
        ys = [100 * sub.loc[q]["pa_acc"] for q in xs]
        if not xs:
            continue
        coords = " ".join(f"({q.replace('_', chr(92) + '_')},{y:.1f})" for q, y in zip(xs, ys))
        lines.append(f"% {m['display']}\n\\addplot coordinates {{{coords}}};")
        if ax is not None:
            ax.plot(xs, ys, marker="o", label=m["display"])
    (SUMMARY / "fig_qwen3_pairwise_pgfplots.tex").write_text("\n".join(lines) + "\n", encoding="utf-8")
    if ax is not None:
        ax.axhline(50, color="gray", lw=1, ls="--", label="random")
        ax.set_xlabel("precision")
        ax.set_ylabel("pairwise accuracy (%)")
        ax.grid(alpha=0.3)
        ax.legend(fontsize=7)
        plt.tight_layout()
        plt.savefig(SUMMARY / "fig_qwen3_pairwise.png")
        plt.close()


def _write_kudge_reference() -> None:
    src = ROOT / "third_party" / "kudge" / "reference_results.csv"
    if src.exists():
        (SUMMARY / "kudge_reference.csv").write_bytes(src.read_bytes())


# ------------------------------------------------------------------ 형식 준수 · robust 추출 검증
def format_report(results_root: Path | None = None, out_dir: Path | None = None, n_audit: int = 60) -> None:
    """strict 와 robust 의 판정 실패율을 나란히 보여 주고, robust 로만 추출된 사례를 무작위로 모은다."""
    results_root = results_root or RESULTS_DIR / "raw"
    out_dir = out_dir or RESULTS_DIR / "summary"
    out_dir.mkdir(parents=True, exist_ok=True)
    fence = "`" * 3
    rows, audit = [], []
    rng = np.random.default_rng(0)
    for m, q, d in discover(results_root):
        for task in ("pointwise", "pairwise", "challenge"):
            p = d / f"{task}.jsonl"
            if not p.exists():
                continue
            df = _load_raw(p)
            raws = list(df["raw"]) if "raw" in df.columns else [None] * len(df)
            strict = [parse_verdict(task, r, "strict") for r in raws]
            robust = [parse_verdict(task, r, "robust") for r in raws]
            n = len(df)
            fs = sum(v is None for v in strict) / n
            fr = sum(v is None for v in robust) / n
            trunc = float((df["finish_reason"] == "length").mean()) if "finish_reason" in df.columns else np.nan
            disagree = sum(a is not None and b is not None and a != b for a, b in zip(strict, robust))
            rows.append({"model": m, "quant": q, "task": task, "n": n,
                         "fail_strict": round(100 * fs, 1), "fail_robust": round(100 * fr, 1),
                         "truncated_512": round(100 * trunc, 1), "strict_robust_disagree": disagree})
            only = [i for i, (a, b) in enumerate(zip(strict, robust)) if a is None and b is not None]
            for i in rng.permutation(only)[:3]:
                raw = raws[i]
                audit.append((m, q, task, df.index[i], robust[i], raw[-220:] if isinstance(raw, str) else ""))
    pd.DataFrame(rows).to_csv(out_dir / "format_compliance.csv", index=False, encoding="utf-8-sig")
    order = rng.permutation(len(audit))
    lines = ["# robust 추출 검증용 표본", "",
             "strict 로는 실패했고 robust 로만 추출된 사례입니다. '추출값'이 출력 끝의 실제 판정과 같은지 확인하세요.", ""]
    for k in order[:n_audit]:
        m, q, task, rid, val, tail = audit[k]
        lines += [f"## {m}/{q}/{task} {rid} → 추출값 **{val}**", fence, "…" + tail.replace(fence, "'" * 3), fence, ""]
    (out_dir / "robust_audit.md").write_text("\n".join(lines), encoding="utf-8")
