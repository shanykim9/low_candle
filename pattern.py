"""
pattern.py
연속 음봉 패턴 탐지 + 기준고가/기준저가/기준중심가 계산·갱신 로직

용어:
- 기준고가(base_high): 최초 음봉 발생일의 고가
- 기준저가(base_low): 3일째 음봉의 저가 (이후 저가 갱신 가능, 1차 매수 체결 전까지)
- 기준중심가(base_center): (기준고가 + 기준저가) / 2
"""

from dataclasses import dataclass
from typing import Optional
from config import CONSECUTIVE_BEARISH_DAYS


@dataclass
class BearishPattern:
    day1_idx: int          # 최초 음봉 발생일 인덱스
    day3_idx: int          # 3거래일째(패턴 성립일) 인덱스
    base_high: float
    base_low: float
    base_center: float


@dataclass
class EntryResult:
    entry_idx: int              # 1차 매수 체결일 인덱스
    entry_price: float          # 1차 매수 체결가
    final_base_high: float
    final_base_low: float
    final_base_center: float    # 1차 매수 이후로 고정되는 최종 기준중심가


def find_bearish_pattern(df, start_idx: int) -> Optional[BearishPattern]:
    """
    start_idx부터 스캔하여 유효한 3거래일 연속 음봉 패턴을 찾는다.
    - 3일 내내 required_ma_rising(240일·120일선 동시상승)이 유지되어야 함
    - 3일째 저가가 2일째 저가보다 낮아야 패턴 유효
    - 유효하지 않으면 리셋 후 다음 새 음봉 시작점부터 재탐색
    - 못 찾으면 None 반환
    """
    n = len(df)
    close = df["close"].values
    open_ = df["open"].values
    high = df["high"].values
    low = df["low"].values
    rising_ok = df["required_ma_rising"].values

    i = start_idx
    streak_start = None
    streak_len = 0
    base_high = None

    while i < n:
        if not rising_ok[i]:
            streak_start, streak_len, base_high = None, 0, None
            i += 1
            continue

        is_bearish = close[i] < open_[i]
        if not is_bearish:
            streak_start, streak_len, base_high = None, 0, None
            i += 1
            continue

        if streak_len == 0:
            streak_start = i
            streak_len = 1
            base_high = high[i]
        else:
            streak_len += 1

        if streak_len == CONSECUTIVE_BEARISH_DAYS:
            day3 = i
            day2 = i - 1
            if low[day3] < low[day2]:
                base_low = low[day3]
                base_center = (base_high + base_low) / 2
                return BearishPattern(
                    day1_idx=streak_start, day3_idx=day3,
                    base_high=base_high, base_low=base_low, base_center=base_center,
                )
            else:
                # 무효 → 완전 리셋, 다음 새 음봉부터 재탐색
                streak_start, streak_len, base_high = None, 0, None
                i += 1
                continue
        i += 1

    return None


def resolve_entry(df, pattern: BearishPattern) -> Optional[EntryResult]:
    """
    패턴 성립 다음 날부터 하루씩 진행하며:
    - 저가가 기준저가보다 낮으면 기준저가/기준중심가 갱신 (1차 매수 전까지)
    - 종가가 기준중심가 이상이면 그날은 '매수대기캔들' (매수 안 함)
    - 매수대기캔들 다음날 OHLC 중 하나라도 기준중심가 도달 시 1차 매수 체결
      (갭으로 시가가 이미 지나쳐 열리면 시가로 체결)

    데이터 끝까지 못 채우면 None 반환.
    """
    n = len(df)
    open_ = df["open"].values
    high = df["high"].values
    low = df["low"].values
    close = df["close"].values

    base_high = pattern.base_high
    base_low = pattern.base_low
    base_center = pattern.base_center

    waiting_prev_day = False  # 전날이 매수대기캔들이었는지

    i = pattern.day3_idx + 1
    while i < n:
        # 1) 전날이 매수대기캔들이었다면, 오늘 진입 트리거 체크
        if waiting_prev_day:
            if open_[i] >= base_center:
                fill_price = open_[i]  # 갭 상승으로 시가가 이미 목표가 초과
                return EntryResult(i, fill_price, base_high, base_low, base_center)
            elif high[i] >= base_center:
                fill_price = base_center  # 장중 목표가 도달
                return EntryResult(i, fill_price, base_high, base_low, base_center)
            # 진입 실패 시 오늘도 일반 갱신/매수대기 판정 계속 진행

        # 2) 기준저가 갱신 (캔들 색깔 무관)
        if low[i] < base_low:
            base_low = low[i]
            base_center = (base_high + base_low) / 2

        # 3) 매수대기캔들 판정
        waiting_prev_day = close[i] >= base_center

        i += 1

    return None
