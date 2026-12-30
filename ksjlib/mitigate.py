"""피드백 반영 분석: (1) 형식 오류와 판단 오류 분리, (2) 보정·개선 기법.

새로 모델을 돌리지 않고 results/raw 의 저장된 원문만으로 계산한다.

출력 (results/summary/mitigation/):
  decomp_pointwise.csv / decomp_pairwise.csv   오류 분해
  swap_consistency.csv                          두 순서 일치 시에만 채택
  cascade.csv                                   불일치·실패 시 상위 심판으로 넘기기
  ensemble.csv                                  소형 심판 다수결
  mitigation.md                                 사람이 읽는 요약
"""
from __future__ import annotations

import itertools
from pathlib import Path

import numpy as np
import pandas as pd

from .analyze import _load_raw, discover
from .config import EXP, MODELS, RESULTS_DIR, log
from .data import load_task

B = 1000
SEED = 42
DISPLAY = {m["name"]: m["display"] for m in MODELS}
M_ORDER = {m["name"]: i for i, m in enumerate(MODELS)}
Q_ORDER = {q: i for i, q in enumerate(EXP["quants"])}
QSHORT = {"F16": "FP16", "Q8_0": "Q8", "Q4_K_M": "Q4", "Q3_K_M": "Q3"}


def _ab(x):
    return x if x in ("A", "B") else None


def _flip(x):
    return {"A": "B", "B": "A"}.get(x)


def _name(m, q):
    return f"{DISPLAY.get(m, m)} {QSHORT.get(q, q)}"


# ------------------------------------------------------------------ 로드
def load_all(results_root: Path):
    pt_items = load_task("pointwise")
    pa_items = load_task("pairwise")
    by_item = {}
    for r in pa_items:
        by_item.setdefault(r["item"], {})[r["order"]] = r
    keys = sorted(by_item)
    gold = np.array([by_item[k]["orig"]["gold"] for k in keys], dtype=object)

    cfgs = {}
    for m, q, d in discover(results_root):
        c = {}
        p = d / "pointwise.jsonl"
        if p.exists():
            s = _load_raw(p, "strict")
            r = _load_raw(p, "robust")
            ids = [x["id"] for x in pt_items]
            if all(i in s.index for i in ids):
                c["pt_gold"] = np.array([x["gold"] for x in pt_items], dtype=float)
                c["pt_s"] = np.array([np.nan if s["pred"][i] is None else s["pred"][i] for i in ids], dtype=float)
                c["pt_r"] = np.array([np.nan if r["pred"][i] is None else r["pred"][i] for i in ids], dtype=float)
        p = d / "pairwise.jsonl"
        if p.exists():
            s = _load_raw(p, "strict")
            r = _load_raw(p, "robust")
            if all(by_item[k][o]["id"] in s.index for k in keys for o in ("orig", "swap")):
                for tag, df in (("s", s), ("r", r)):
                    c[f"pa_o_{tag}"] = np.array([_ab(df["pred"][by_item[k]["orig"]["id"]]) for k in keys], dtype=object)
                    c[f"pa_w_{tag}"] = np.array([_ab(df["pred"][by_item[k]["swap"]["id"]]) for k in keys], dtype=object)
        if c:
            cfgs[(m, q)] = c
    order = sorted(cfgs, key=lambda k: (M_ORDER.get(k[0], 99), Q_ORDER.get(k[1], 99)))
    return {k: cfgs[k] for k in order}, gold


# ------------------------------------------------------------------ (1) 오류 분해
def decomp_pointwise(cfgs):
    rows = []
    for (m, q), c in cfgs.items():
        if "pt_gold" not in c:
            continue
        g, s, r = c["pt_gold"], c["pt_s"], c["pt_r"]
        ok = lambda p: ~np.isnan(p) & (np.abs(p - g) < 1)
        sp, rp = ~np.isnan(s), ~np.isnan(r)
        n = len(g)
        rows.append({
            "model": m, "quant": q, "name": _name(m, q), "n": n,
            "ok_format_ok": float((sp & ok(s)).sum() / n),            # 형식 준수·정답
            "judge_err_format_ok": float((sp & ~ok(s)).sum() / n),    # 형식 준수·판단 오류
            "ok_format_bad": float((~sp & rp & ok(r)).sum() / n),     # 형식 위반·판단 정답(보정으로 회복)
            "judge_err_format_bad": float((~sp & rp & ~ok(r)).sum() / n),  # 형식 위반·판단 오류
            "no_verdict": float((~rp).sum() / n),                     # 판정 자체가 없음
            "acc_strict": float(ok(s).mean()),
            "acc_robust": float(ok(r).mean()),
            "judge_acc": float(ok(r)[rp].mean()) if rp.any() else np.nan,  # 판정이 있는 것 중 정확도 = 순수 판단 능력
            "format_err_share": float((~sp).sum() / max(1, (~ok(s)).sum())),  # 공식 기준 오답 중 형식 문제 비율
        })
    return pd.DataFrame(rows)


def decomp_pairwise(cfgs, gold):
    gold_sw = np.array([_flip(x) for x in gold], dtype=object)
    rows = []
    for (m, q), c in cfgs.items():
        if "pa_o_s" not in c:
            continue
        cnt = {k: 0 for k in ("ok_format_ok", "judge_err_format_ok", "ok_format_bad", "judge_err_format_bad", "no_verdict")}
        for so, ro, gg in ((c["pa_o_s"], c["pa_o_r"], gold), (c["pa_w_s"], c["pa_w_r"], gold_sw)):
            for a, b, g in zip(so, ro, gg):
                if a is not None:
                    cnt["ok_format_ok" if a == g else "judge_err_format_ok"] += 1
                elif b is not None:
                    cnt["ok_format_bad" if b == g else "judge_err_format_bad"] += 1
                else:
                    cnt["no_verdict"] += 1
        n = 2 * len(gold)
        row = {"model": m, "quant": q, "name": _name(m, q), "n": n}
        row.update({k: v / n for k, v in cnt.items()})
        parsed = 1 - row["no_verdict"]
        row["acc_strict"] = row["ok_format_ok"]
        row["acc_robust"] = row["ok_format_ok"] + row["ok_format_bad"]
        row["judge_acc"] = row["acc_robust"] / parsed if parsed > 0 else np.nan
        rows.append(row)
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ 판정 도우미 (robust 판정 사용)
def _item_parts(c):
    """문항별: 원래 순서 판정, 뒤바꾼 순서 판정을 '원래 순서 기준'으로 환산."""
    po = c["pa_o_r"]
    pw = np.array([_flip(x) for x in c["pa_w_r"]], dtype=object)
    return po, pw


def _single_acc_vec(c, gold):
    """한 번 호출(순서 무작위)의 기대 정확도 = 두 순서 정답 여부의 평균 (문항별 0, .5, 1)."""
    po, pw = _item_parts(c)
    return (np.array([a == g for a, g in zip(po, gold)], float) + np.array([b == g for b, g in zip(pw, gold)], float)) / 2


def _consistent(c):
    po, pw = _item_parts(c)
    cons = np.array([a is not None and a == b for a, b in zip(po, pw)])
    return cons, po


# ------------------------------------------------------------------ (3a) 두 순서 일치 시에만 채택
def swap_consistency(cfgs, gold):
    rows = []
    for (m, q), c in cfgs.items():
        if "pa_o_r" not in c:
            continue
        cons, po = _consistent(c)
        base = _single_acc_vec(c, gold).mean()
        acc_c = float(np.mean([po[i] == gold[i] for i in np.where(cons)[0]])) if cons.any() else np.nan
        rows.append({"model": m, "quant": q, "name": _name(m, q),
                     "acc_single": float(base), "coverage": float(cons.mean()),
                     "acc_on_accepted": acc_c, "gain": acc_c - float(base)})
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ (3b) 단계적 심판 (cascade)
def _boot_diff(a, b, rng):
    n = len(a)
    ix = rng.integers(0, n, size=(B, n))
    d = a[ix].mean(1) - b[ix].mean(1)
    return float(np.percentile(d, 2.5)), float(np.percentile(d, 97.5))


def cascade(cfgs, gold, big):
    if big not in cfgs:
        return pd.DataFrame()
    big_vec = _single_acc_vec(cfgs[big], gold)
    rows = []
    rng = np.random.default_rng(SEED)
    for (m, q), c in cfgs.items():
        if (m, q) == big or "pa_o_r" not in c:
            continue
        cons, po = _consistent(c)
        small_vec = _single_acc_vec(c, gold)
        final = np.where(cons, np.array([po[i] == gold[i] for i in range(len(gold))], float), big_vec)
        lo, hi = _boot_diff(final, small_vec, rng)
        lo2, hi2 = _boot_diff(final, big_vec, rng)
        rows.append({"model": m, "quant": q, "name": _name(m, q),
                     "acc_small": float(small_vec.mean()), "acc_big": float(big_vec.mean()),
                     "acc_cascade": float(final.mean()), "escalate_rate": float(1 - cons.mean()),
                     "gain_vs_small": float(final.mean() - small_vec.mean()), "gain_lo": lo, "gain_hi": hi,
                     "diff_vs_big": float(final.mean() - big_vec.mean()), "diff_big_lo": lo2, "diff_big_hi": hi2})
    return pd.DataFrame(rows)


# ------------------------------------------------------------------ (3c) 소형 심판 다수결
def ensemble(cfgs, gold, max_params=4.0, quant="Q4_K_M"):
    params = {mm["name"]: mm["params_b"] for mm in MODELS}
    pool = [k for k in cfgs if k[1] == quant and params.get(k[0], 99) <= max_params and "pa_o_r" in cfgs[k]]
    rows = []
    rng = np.random.default_rng(SEED)
    for r in (3,):
        for combo in itertools.combinations(pool, r):
            per_order = []
            for side in ("o", "w"):
                preds = [cfgs[k][f"pa_{side}_r"] for k in combo]
                gg = gold if side == "o" else np.array([_flip(x) for x in gold], dtype=object)
                vote = []
                for j in range(len(gold)):
                    v = [p[j] for p in preds if p[j] is not None]
                    a, b = v.count("A"), v.count("B")
                    vote.append(None if a == b else ("A" if a > b else "B"))
                per_order.append(np.array([x == g for x, g in zip(vote, gg)], float))
            vec = (per_order[0] + per_order[1]) / 2
            best = max(combo, key=lambda k: _single_acc_vec(cfgs[k], gold).mean())
            best_vec = _single_acc_vec(cfgs[best], gold)
            lo, hi = _boot_diff(vec, best_vec, rng)
            rows.append({"members": " + ".join(_name(*k) for k in combo),
                         "acc_vote": float(vec.mean()), "best_member": _name(*best),
                         "acc_best_member": float(best_vec.mean()),
                         "gain_vs_best": float(vec.mean() - best_vec.mean()), "gain_lo": lo, "gain_hi": hi})
    return pd.DataFrame(rows).sort_values("acc_vote", ascending=False) if rows else pd.DataFrame()


# ------------------------------------------------------------------ 메인
def _pct(x):
    return "-" if pd.isna(x) else f"{100 * x:.1f}"


def run(results_root: Path | None = None, out_dir: Path | None = None, big=("qwen3-8b", "Q4_K_M")):
    results_root = results_root or RESULTS_DIR / "raw"
    out = out_dir or RESULTS_DIR / "summary" / "mitigation"
    out.mkdir(parents=True, exist_ok=True)
    cfgs, gold = load_all(results_root)
    log(f"구성 {len(cfgs)}개 로드")
    dpt = decomp_pointwise(cfgs)
    dpa = decomp_pairwise(cfgs, gold)
    sc = swap_consistency(cfgs, gold)
    cas = cascade(cfgs, gold, big)
    ens = ensemble(cfgs, gold)
    for df, nm in ((dpt, "decomp_pointwise"), (dpa, "decomp_pairwise"), (sc, "swap_consistency"),
                   (cas, "cascade"), (ens, "ensemble")):
        df.to_csv(out / f"{nm}.csv", index=False, encoding="utf-8-sig")

    L = ["# 피드백 반영 분석\n", "## 1. 점수형 오류 분해 (전체 문항 대비 %)\n",
         "| 구성 | 형식O·정답 | 형식O·판단오류 | 형식X·정답(보정 회복) | 형식X·판단오류 | 판정 없음 | 공식 정확도 | 보정 정확도 | 순수 판단 정확도 |",
         "|---|---|---|---|---|---|---|---|---|"]
    for _, r in dpt.iterrows():
        L.append(f"| {r['name']} | {_pct(r.ok_format_ok)} | {_pct(r.judge_err_format_ok)} | {_pct(r.ok_format_bad)} | "
                 f"{_pct(r.judge_err_format_bad)} | {_pct(r.no_verdict)} | {_pct(r.acc_strict)} | {_pct(r.acc_robust)} | {_pct(r.judge_acc)} |")
    L += ["\n## 2. 쌍대비교 오류 분해 (두 순서 판정 대비 %)\n",
          "| 구성 | 형식O·정답 | 형식O·판단오류 | 형식X·정답 | 형식X·판단오류 | 판정 없음 | 순수 판단 정확도 |", "|---|---|---|---|---|---|---|"]
    for _, r in dpa.iterrows():
        L.append(f"| {r['name']} | {_pct(r.ok_format_ok)} | {_pct(r.judge_err_format_ok)} | {_pct(r.ok_format_bad)} | "
                 f"{_pct(r.judge_err_format_bad)} | {_pct(r.no_verdict)} | {_pct(r.judge_acc)} |")
    L += ["\n## 3. 두 순서 일치 시에만 채택\n", "| 구성 | 1회 호출 정확도 | 채택률 | 채택분 정확도 | 향상 |", "|---|---|---|---|---|"]
    for _, r in sc.iterrows():
        L.append(f"| {r['name']} | {_pct(r.acc_single)} | {_pct(r.coverage)} | {_pct(r.acc_on_accepted)} | {100*r.gain:+.1f} |")
    if len(cas):
        L += [f"\n## 4. 단계적 심판 (불일치·실패 → {_name(*big)})\n",
              "| 소형 심판 | 소형 단독 | 넘긴 비율 | 단계적 | 소형 대비 [95% CI] | 상위 단독 대비 [95% CI] |", "|---|---|---|---|---|---|"]
        for _, r in cas.iterrows():
            L.append(f"| {r['name']} | {_pct(r.acc_small)} | {_pct(r.escalate_rate)} | {_pct(r.acc_cascade)} | "
                     f"{100*r.gain_vs_small:+.1f} [{100*r.gain_lo:+.1f}, {100*r.gain_hi:+.1f}] | "
                     f"{100*r.diff_vs_big:+.1f} [{100*r.diff_big_lo:+.1f}, {100*r.diff_big_hi:+.1f}] |")
        L.append(f"\n상위 심판 단독 정확도: {_pct(cas.acc_big.iloc[0])}")
    if len(ens):
        L += ["\n## 5. 소형 심판 3개 다수결 (Q4, 4B 이하)\n", "| 조합 | 다수결 | 최고 단일 | 최고 단일 대비 [95% CI] |", "|---|---|---|---|"]
        for _, r in ens.iterrows():
            L.append(f"| {r['members']} | {_pct(r.acc_vote)} | {r['best_member']} {_pct(r.acc_best_member)} | "
                     f"{100*r.gain_vs_best:+.1f} [{100*r.gain_lo:+.1f}, {100*r.gain_hi:+.1f}] |")
    (out / "mitigation.md").write_text("\n".join(L) + "\n", encoding="utf-8")
    log(f"저장: {out}")
    return dpt, dpa, sc, cas, ens
