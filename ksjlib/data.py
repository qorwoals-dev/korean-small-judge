"""KUDGE 데이터 다운로드와 실험용 문항 파일(jsonl) 생성.

생성 파일 (data/prepared/):
  pointwise.jsonl : 점수형 문항
  pairwise.jsonl  : 쌍대 비교 문항 × 2 (원래 순서 AB, 뒤바꾼 순서 BA)
  challenge.jsonl : Challenge 문항 × 2 (한국어/영어 × Easy/Hard)
"""
from __future__ import annotations

import json

import numpy as np
import pandas as pd
import requests

from .config import (EXP, KUDGE_GH_COMMIT, KUDGE_HF_REVISION, PREP_DATA_DIR, RAW_DATA_DIR, log,
                     sha256_file, write_json)

SOURCES = {
    "kudge-pointwise.csv": f"https://huggingface.co/datasets/HAERAE-HUB/KUDGE/resolve/{KUDGE_HF_REVISION}/kudge-pointwise.csv",
    "kudge-pairwise.csv": f"https://huggingface.co/datasets/HAERAE-HUB/KUDGE/resolve/{KUDGE_HF_REVISION}/kudge-pairwise.csv",
    "kudge-challenge.csv": f"https://raw.githubusercontent.com/guijinSON/kudge/{KUDGE_GH_COMMIT}/data/kudge-challenge.csv",
}

TAG_A = "### Response A:"
TAG_B = "### Response B:"


def download() -> None:
    RAW_DATA_DIR.mkdir(parents=True, exist_ok=True)
    for name, url in SOURCES.items():
        p = RAW_DATA_DIR / name
        if p.exists() and p.stat().st_size > 0:
            continue
        log(f"다운로드: {name}")
        r = requests.get(url, timeout=300)
        r.raise_for_status()
        p.write_bytes(r.content)


def split_pair_prompt(q: str):
    """쌍대 비교 프롬프트를 (앞부분, 응답A 구간, 응답B 구간)으로 나눈다."""
    if q.count(TAG_A) != 1 or q.count(TAG_B) != 1:
        raise ValueError("Response A/B 표지가 정확히 하나씩 있어야 합니다.")
    ia, ib = q.index(TAG_A), q.index(TAG_B)
    if ia > ib:
        raise ValueError("Response A 가 B 보다 앞에 있어야 합니다.")
    return q[:ia], q[ia + len(TAG_A):ib], q[ib + len(TAG_B):]


def _ws(seg: str):
    core = seg.strip()
    lead = seg[: len(seg) - len(seg.lstrip())]
    trail = seg[len(seg.rstrip()):]
    return lead, core, trail


def swap_pair_prompt(q: str) -> str:
    """두 응답의 위치만 맞바꾼 프롬프트를 만든다 (공백 형식은 원래 자리의 것을 유지)."""
    pre, sa, sb = split_pair_prompt(q)
    la, ca, ta = _ws(sa)
    lb, cb, tb = _ws(sb)
    return pre + TAG_A + la + cb + ta + TAG_B + lb + ca + tb


def pair_contents(q: str):
    _, sa, sb = split_pair_prompt(q)
    return sa.strip(), sb.strip()


def _stratified_sample(df: pd.DataFrame, n: int, seed: int) -> pd.DataFrame:
    rng = np.random.default_rng(seed)
    frac = n / len(df)
    parts = []
    for _, g in df.groupby("final_score"):
        k = max(1, int(round(len(g) * frac)))
        parts.append(g.iloc[rng.choice(len(g), size=min(k, len(g)), replace=False)])
    return pd.concat(parts).sort_index()


def _pair_records(df: pd.DataFrame, prefix: str, extra_cols=()) -> list[dict]:
    recs = []
    for i, r in df.reset_index(drop=True).iterrows():
        q = r["judge_query"]
        swapped = swap_pair_prompt(q)
        # 검증: 두 번 바꾸면 원래로 돌아오고, 내용이 정확히 맞바뀌어야 함
        assert pair_contents(swapped) == tuple(reversed(pair_contents(q))), f"{prefix}{i} swap 검증 실패"
        gold = str(r["winner"]).strip()
        assert gold in ("A", "B"), f"{prefix}{i}: winner={gold}"
        item = f"{prefix}{i:04d}"
        base = {k: r[k] for k in extra_cols}
        recs.append({"id": f"{item}-AB", "item": item, "order": "orig", "prompt": q, "gold": gold, **base})
        recs.append({"id": f"{item}-BA", "item": item, "order": "swap", "prompt": swapped,
                     "gold": "B" if gold == "A" else "A", **base})
    return recs


def _write_jsonl(path, recs) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        for r in recs:
            f.write(json.dumps(r, ensure_ascii=False) + "\n")


def prepare() -> dict:
    download()
    pw = pd.read_csv(RAW_DATA_DIR / "kudge-pointwise.csv")
    pa = pd.read_csv(RAW_DATA_DIR / "kudge-pairwise.csv")
    ch = pd.read_csv(RAW_DATA_DIR / "kudge-challenge.csv")

    # --- 점수형
    pw = pw.reset_index(drop=True)
    pw["id"] = [f"pt{i:04d}" for i in range(len(pw))]
    n_sample = EXP.get("pointwise_sample")
    if n_sample:
        pw = _stratified_sample(pw, int(n_sample), int(EXP.get("sample_seed", 2027)))
        log(f"점수형 {len(pw)}건으로 층화 추출 (seed={EXP.get('sample_seed')})")
    pt_recs = [{"id": r["id"], "prompt": r["judge_query"], "gold": float(r["final_score"]),
                "response_model": r["model"]} for _, r in pw.iterrows()]

    # --- 쌍대 비교형 / Challenge
    pa_recs = _pair_records(pa, "pa", extra_cols=("chosen_model", "rejected_model"))
    ch = ch.copy()
    ch["lang"] = ch["subset"].str.split("-").str[0]
    ch["difficulty"] = ch["subset"].str.split("-").str[1]
    ch_recs = _pair_records(ch, "ch", extra_cols=("subset", "lang", "difficulty"))

    _write_jsonl(PREP_DATA_DIR / "pointwise.jsonl", pt_recs)
    _write_jsonl(PREP_DATA_DIR / "pairwise.jsonl", pa_recs)
    _write_jsonl(PREP_DATA_DIR / "challenge.jsonl", ch_recs)

    manifest = {
        "kudge_hf_revision": KUDGE_HF_REVISION,
        "kudge_github_commit": KUDGE_GH_COMMIT,
        "raw_sha256": {p.name: sha256_file(p) for p in sorted(RAW_DATA_DIR.glob("*.csv"))},
        "counts": {
            "pointwise_items": len(pt_recs),
            "pairwise_items": len(pa_recs) // 2,
            "challenge_items": len(ch_recs) // 2,
            "challenge_by_subset": ch["subset"].value_counts().to_dict(),
        },
        "pointwise_sample": n_sample,
    }
    write_json(PREP_DATA_DIR / "manifest.json", manifest)
    log(f"데이터 준비 완료: {manifest['counts']}")
    return manifest


def load_task(task: str) -> list[dict]:
    p = PREP_DATA_DIR / f"{task}.jsonl"
    if not p.exists():
        prepare()
    with open(p, encoding="utf-8") as f:
        return [json.loads(line) for line in f]
