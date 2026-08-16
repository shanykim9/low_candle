"""
stock_input.py
종목 입력 파싱: 텍스트(쉼표구분) + .md 파일 업로드에서 종목코드 추출, 중복 제거
"""

import re

CODE_PATTERN = re.compile(r"\b\d{6}\b")


def parse_text_codes(text: str) -> list[str]:
    """쉼표로 구분된 텍스트에서 종목코드(6자리 숫자)만 추출. 종목명이 섞여 있으면 그대로 통과."""
    if not text:
        return []
    parts = [p.strip() for p in text.split(",") if p.strip()]
    return parts


def parse_md_codes(md_text: str) -> list[str]:
    """.md 파일 내용에서 6자리 종목코드 패턴을 모두 추출."""
    if not md_text:
        return []
    return CODE_PATTERN.findall(md_text)


def merge_stock_lists(*lists: list[str]) -> list[str]:
    """여러 리스트를 합치고 순서를 유지하며 중복 제거."""
    seen = set()
    result = []
    for lst in lists:
        for item in lst:
            if item not in seen:
                seen.add(item)
                result.append(item)
    return result
