"""
indicators.py
이동평균선(SMA) 계산 및 "상승" 판정 로직
"""

import pandas as pd
from config import MA_PERIODS, REQUIRED_RISING_MAS


def add_moving_averages(df: pd.DataFrame, periods=None) -> pd.DataFrame:
    """
    종가 기준 단순이동평균(SMA)을 계산하여 컬럼(ma240, ma120, ma60, ma40 등)을 추가한다.
    df는 date 오름차순 정렬되어 있어야 한다.
    """
    periods = periods or MA_PERIODS
    df = df.sort_values("date").reset_index(drop=True).copy()
    for p in periods:
        df[f"ma{p}"] = df["close"].rolling(window=p, min_periods=p).mean()
    return df


def add_ma_rising_flags(df: pd.DataFrame, periods=None) -> pd.DataFrame:
    """
    각 이평선에 대해 '상승' 여부(당일 MA >= 전일 MA)를 불리언 컬럼(ma240_rising 등)으로 추가한다.
    NaN(데이터 부족 구간)은 False로 처리한다.
    """
    periods = periods or MA_PERIODS
    df = df.copy()
    for p in periods:
        col = f"ma{p}"
        rising = df[col] >= df[col].shift(1)
        df[f"ma{p}_rising"] = rising.fillna(False)
    return df


def add_required_rising_flag(df: pd.DataFrame, required_periods=None) -> pd.DataFrame:
    """
    '필수 매매조건' — REQUIRED_RISING_MAS (기본: 240일선·120일선)이 동시에 상승 상태인지
    나타내는 컬럼 'required_ma_rising'을 추가한다.
    """
    required_periods = required_periods or REQUIRED_RISING_MAS
    df = df.copy()
    cond = pd.Series(True, index=df.index)
    for p in required_periods:
        cond &= df[f"ma{p}_rising"]
    df["required_ma_rising"] = cond
    return df


def prepare_indicators(df: pd.DataFrame) -> pd.DataFrame:
    """MA 계산 + 상승 플래그 + 필수조건 플래그를 한 번에 적용하는 편의 함수."""
    df = add_moving_averages(df)
    df = add_ma_rising_flags(df)
    df = add_required_rising_flag(df)
    return df
