"""GPU 없이 돌아가는 자체 검사: 판정 추출과 순서 바꾸기, 지표 계산."""
from __future__ import annotations

import numpy as np

from .analyze import pair_metrics, pointwise_metrics
from .data import pair_contents, swap_pair_prompt
from .parse import parse_pairwise, parse_pairwise_robust, parse_pointwise, parse_pointwise_robust


def run_selftest(verbose: bool = True) -> None:
    # 판정 추출
    assert parse_pointwise("Feedback: good.\n[RESULT] 4") == 4
    assert parse_pointwise("[RESULT] 2 ... [RESULT]5") == 5
    assert parse_pointwise("<think>[RESULT] 1</think>\nFeedback ... [RESULT] 3") == 3
    assert parse_pointwise("점수는 4점입니다") is None
    # robust: 실제 실패 출력에서 가져온 형식들
    R = parse_pointwise_robust
    assert R("Feedback: ... 부족합니다. [3]") == 3                      # Gemma, Qwen3-4B
    assert R("Feedback: ...필요합\n\n**RESULT**: 3") == 3              # EXAONE
    assert R("...설득\n\n**RESULT: 4**") == 4
    assert R("<think>\n\n</think>\n\nRESULT: 3") == 3                # Qwen3-1.7B Q3
    assert R("Feedback: ... 있는가?\n\nScore 4") == 4                  # Llama
    assert R("Feedback: ...\n\nScore: 3") == 3
    assert R("따라서 4점입니다.") == 4 and R("[RESULT] 2") == 2 and R(float("nan")) is None
    assert R("Feedback: 설명이 3가지 측면에서 부족하다.") is None
    P = parse_pairwise_robust
    assert P("... clearly better.\n\n[B]") == "B" and P("[Response A]") == "A"
    assert P("conclude that:\n\n[ANSWER] B") == "B" and P("[VERDICT]\n\n[Response B]") == "B"
    assert P("### Final Verdict:\n[[C]]") is None and P("Response A is better.") is None
    assert P("[[A]]") == "A"
    # 공식 형식이 앞쪽에 있고 뒤에 긴 글이 이어져도 strict 와 같은 판정
    long_tail = "[[B]]\n" + "추가 설명입니다. " * 60
    assert P(long_tail) == "B" and parse_pairwise(long_tail) == "B"
    assert R("[RESULT] 2\n" + "부연 설명 " * 80) == 2
    assert parse_pairwise("explanation... [[B]]") == "B"
    assert parse_pairwise("[[A]] vs [[B]] final: [[A]]") == "A"
    assert parse_pairwise("<think>\n\n</think>\n\nA is better. [[A]]") == "A"
    assert parse_pairwise("[[C]]") is None
    assert parse_pointwise(float("nan")) is None and parse_pairwise(None) is None

    # 순서 바꾸기
    q = "Judge.\n\n### Instruction: \n Q\n\n### Response A: \n first answer\n\n### Response B: \n second answer"
    s = swap_pair_prompt(q)
    assert pair_contents(s) == ("second answer", "first answer"), pair_contents(s)
    assert swap_pair_prompt(s) == q

    # 지표
    g = np.array([1.0, 3.5, 5.0])
    p = np.array([1.0, 3.0, np.nan])
    m = pointwise_metrics(g, p)
    assert abs(m["pt_acc"] - 2 / 3) < 1e-9 and abs(m["pt_acc_parsed"] - 1.0) < 1e-9
    gold = np.array(["A", "B", "A"], dtype=object)
    po = np.array(["A", "A", None], dtype=object)       # 문항1 정답, 문항2 오답, 문항3 실패
    ps = np.array(["B", "A", "B"], dtype=object)        # 뒤바꾼 순서: 문항1 일관, 문항2 'A' 두 번(첫 자리 선호)
    pm = pair_metrics(gold, po, ps, "x")
    assert abs(pm["x_acc_orig"] - 1 / 3) < 1e-9
    assert abs(pm["x_pc"] - 1 / 3) < 1e-9 and abs(pm["x_pc_parsed"] - 0.5) < 1e-9
    assert pm["x_first_pos"] == 1.0
    if verbose:
        print("자체 검사 통과")


if __name__ == "__main__":
    run_selftest()
