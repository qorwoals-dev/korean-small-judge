"""심판 출력에서 판정을 뽑아내는 함수.

KUDGE 공식 코드와 같은 규칙을 따른다.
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


_LENIENT = [
    re.compile(r"\[RESULT\]\s*\(?\s*([1-5])"),
    re.compile(r"(?:Score|score|점수)\s*[:：]?\s*\**\s*([1-5])(?!\d)"),
    re.compile(r"(?<!\d)([1-5])\s*점"),
    re.compile(r"\(\s*([1-5])\s*\)\s*$"),
]


def parse_pointwise_lenient(text: str | None) -> int | None:
    """보조 지표용 느슨한 추출: 공식 형식이 없으면 'Score: 4', '4점', 끝의 '(4)' 등을 순서대로 찾는다."""
    t = strip_think(text).strip()
    for pat in _LENIENT:
        m = pat.findall(t)
        if m:
            return int(m[-1])
    return None


def parse_pairwise(text: str | None) -> str | None:
    m = _PAIR.findall(strip_think(text))
    return m[-1] if m else None


def parse(task: str, text: str | None):
    return parse_pointwise(text) if task == "pointwise" else parse_pairwise(text)
