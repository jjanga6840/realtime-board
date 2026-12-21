"""아주 간단한 욕설 필터 (전광판 탄막·닉네임용).

- 공백/기호를 지우고, 숫자·기호로 바꿔 쓴 표현(시1발, f@ck 등)을 간단히 되돌려 검사한다.
- 행사장에서 쓰는 가벼운 필터이므로 필요하면 BANNED 목록에 단어를 더하면 된다.
"""
from __future__ import annotations

import re

# 부분 일치로 검사할 단어들 (정규화된 문자열에서 찾는다)
BANNED = [
    # 한국어
    "시발", "씨발", "씨바", "씨빨", "시빨", "씹", "좆", "좃", "조까", "개새끼", "개색끼",
    "새끼", "병신", "븅신", "ㅄ", "ㅂㅅ", "지랄", "엿먹", "니애미", "애미", "애비",
    "창녀", "걸레", "매춘", "섹스", "야동", "포르노", "음란", "자위행위", "미친놈", "미친년",
    "쌍놈", "호로자식", "후레자식", "개년", "등신",
    # 영어
    "fuck", "fck", "shit", "bitch", "asshole", "bastard", "cunt", "dick", "cock",
    "pussy", "porn", "nigger", "nigga", "faggot", "slut", "whore", "rape", "penis",
    "vagina", "boobs", "sex",
]

_LEET = str.maketrans({"0": "o", "1": "i", "3": "e", "4": "a", "5": "s", "7": "t", "@": "a", "$": "s"})
_KEEP = re.compile(r"[^0-9a-z가-힣ㄱ-ㅎㅏ-ㅣ]")


def normalize(text: str) -> str:
    t = (text or "").lower().translate(_LEET)
    return _KEEP.sub("", t)


def contains_profanity(text: str) -> bool:
    norm = normalize(text)
    if not norm:
        return False
    for word in BANNED:
        if word in norm:
            return True
    return False


def clean_text(text: str) -> str:
    """앞뒤 공백 정리 + 연속 공백/줄바꿈을 한 칸으로."""
    return " ".join(str(text or "").split())
