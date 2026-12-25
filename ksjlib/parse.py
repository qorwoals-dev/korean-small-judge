"""심판 출력에서 판정을 뽑아내는 함수.

strict(기본): KUDGE 공식 코드와 같은 규칙.
  - 점수형: 마지막 "[RESULT] N" 의 N (1~5)
  - 쌍대 비교: 마지막 "[[A]]" 또는 "[[B]]"
추가로 사고 모델의 <think>...</think> 부분은 판정 추출 전에 제거한다.
"""
from __future__ import annotations

import re

_THINK = re.compile(r"<think>.*?</think>", re.S)
_POINT = re.compile(r"\[RESULT\]\s*\(?\s*([1-5])")
_PAIR = re.compile(r"\[\[\s*([AB])\s*\]\]")


def strip_think(text) -> str:
    # 서버 오류 등으로 출력이 없으면 None 또는 NaN(float) 이 들어올 수 있음
    if not isinstance(text, str) or not text:
        return ""
    text = _THINK.sub("", text)
    if "</think>" in text:  # 여는 태그 없이 닫는 태그만 있는 경우
        text = text.split("</think>")[-1]
    return text


def parse_pointwise(text: str | None) -> int | None:
    m = _POINT.findall(strip_think(text))
    return int(m[-1]) if m else None


def parse_pairwise(text: str | None) -> str | None:
    m = _PAIR.findall(strip_think(text))
    return m[-1] if m else None


# ---------------------------------------------------------------- 강건한(robust) 추출
# 소형 모델은 판단은 내리지만 공식 형식을 조금씩 어긴다 (예: "**RESULT**: 3", "RESULT: 4",
# "Score: 3", 끝의 "[3]", "[Response A]", "[ANSWER] B"). 판단 능력과 형식 준수를 분리해
# 보기 위해, 공식 형식이 없을 때만 출력의 '끝부분'에서 명시적인 판정 표지를 우선순위대로 찾는다.
# 따라서 robust 의 판정 실패율은 항상 strict 이하이다.
# (본문 서술 "A가 더 낫다" 같은 문장은 해석하지 않는다.)
_TAIL = 250
_POINT_ROBUST = [
    re.compile(r"\[RESULT\]\s*\(?\s*([1-5])"),                       # 공식 형식
    re.compile(r"RESULT\W{0,6}?([1-5])(?![\d.])", re.I),                 # **RESULT**: 3, RESULT: 4
    re.compile(r"(?:Score|점수)\s*\**\s*[:：]?\s*\**\s*([1-5])(?![\d.])", re.I),
    re.compile(r"\[\s*([1-5])\s*\]\W*$"),                              # 끝의 [3]
    re.compile(r"\(\s*([1-5])\s*\)\W*$"),                              # 끝의 (3)
    re.compile(r"(?<![\d.])([1-5])\s*점(?!수)"),                          # 4점
]
_PAIR_ROBUST = [
    re.compile(r"\[\[\s*([AB])\s*\]\]"),                              # 공식 형식
    re.compile(r"\[\s*(?:Response|Assistant|응답)?\s*([AB])\s*\]"),     # [A], [Response A]
    re.compile(r"\[(?:ANSWER|VERDICT|FINAL)[^\]]*\]\W*(?:Response|Assistant)?\s*([AB])\b", re.I),
]


def parse_pointwise_robust(text) -> int | None:
    v = parse_pointwise(text)          # 공식 형식이 있으면 그대로 (strict 와 항상 일치)
    if v is not None:
        return v
    t = strip_think(text).strip()[-_TAIL:]
    for pat in _POINT_ROBUST:
        m = pat.findall(t)
        if m:
            return int(m[-1])
    return None


def parse_pairwise_robust(text) -> str | None:
    v = parse_pairwise(text)           # 공식 형식이 있으면 그대로 (strict 와 항상 일치)
    if v is not None:
        return v
    t = strip_think(text).strip()[-_TAIL:]
    for pat in _PAIR_ROBUST:
        m = pat.findall(t)
        if m:
            return m[-1].upper()
    return None


def parse(task: str, text, mode: str = "strict"):
    if mode == "robust":
        return parse_pointwise_robust(text) if task == "pointwise" else parse_pairwise_robust(text)
    return parse_pointwise(text) if task == "pointwise" else parse_pairwise(text)
