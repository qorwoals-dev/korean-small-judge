"""판정 추출 실패 원인 진단: 구성·과제별 실패 문항의 출력 끝부분과 종료 이유를 모은다."""
from __future__ import annotations

import json
from collections import Counter

from .config import RESULTS_DIR, log
from .analyze import _load_raw, discover


def inspect(n_samples: int = 4, tail: int = 400) -> None:
    out = ["# 판정 추출 실패 진단", "",
           "finish_reason=length 이면 max_tokens(512)에 걸려 판정 전에 잘린 것,",
           "stop 이면 모델이 끝까지 썼지만 형식([RESULT] N / [[A]])이 달랐던 것.", ""]
    for m, q, d in discover(RESULTS_DIR / "raw"):
        for task in ("pointwise", "pairwise", "challenge"):
            p = d / f"{task}.jsonl"
            if not p.exists():
                continue
            df = _load_raw(p)
            fail = df[df["pred"].isna()]
            if fail.empty:
                continue
            reasons = Counter(str(x) for x in fail.get("finish_reason", []))
            toks = fail["completion_tokens"].dropna()
            out.append(f"## {m} / {q} / {task}: 실패 {len(fail)}/{len(df)}")
            out.append(f"- 종료 이유: {dict(reasons)}, 출력 토큰 평균 {toks.mean():.0f}" if len(toks) else
                       f"- 종료 이유: {dict(reasons)}")
            for i, (rid, r) in enumerate(fail.head(n_samples).iterrows()):
                raw = r.get("raw")
                raw = raw if isinstance(raw, str) else f"(출력 없음: {r.get('error_kind')} {str(r.get('error'))[:150]})"
                out.append(f"\n**{rid}** (finish={r.get('finish_reason')}, tokens={r.get('completion_tokens')})\n")
                out.append("```\n…" + raw[-tail:].replace("```", "'''") + "\n```")
            out.append("")
    path = RESULTS_DIR / "summary" / "fail_samples.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(out), encoding="utf-8")
    log(f"저장: {path}")
