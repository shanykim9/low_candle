"""
simulator.py
분할매수(1~3차), 손절/익절, 수수료/세금 반영 손익 계산을 포함한
종목별 매매 사이클 시뮬레이션 엔진
"""

import math
from dataclasses import dataclass, field
from typing import List, Optional

from config import (
    BUY_FEE_RATE, SELL_FEE_RATE, SELL_TAX_RATE,
    BUY_AMOUNT_1ST, BUY_AMOUNT_2ND, BUY_AMOUNT_3RD,
    PROFIT_RATIO_THRESHOLD, PROFIT_RATIO_HIGH_FACTOR,
)
from pattern import find_bearish_pattern, resolve_entry


@dataclass
class Fill:
    tier: int          # 1, 2, 3차
    date: object
    price: float
    qty: int
    amount: float       # 체결금액 (price*qty)
    fee: float


@dataclass
class TradeCycle:
    cycle_no: int
    pattern_day1_date: object
    pattern_day3_date: object
    base_high: float
    base_low: float
    base_center: float
    fills: List[Fill] = field(default_factory=list)
    exit_date: object = None
    exit_reason: str = None       # 'stop_loss' | 'take_profit' | 'open_at_end'
    exit_price: float = None
    exit_qty: int = 0
    sell_fee: float = 0.0
    sell_tax: float = 0.0

    @property
    def total_buy_amount(self):
        return sum(f.amount for f in self.fills)

    @property
    def total_buy_fee(self):
        return sum(f.fee for f in self.fills)

    @property
    def total_qty(self):
        return sum(f.qty for f in self.fills)

    @property
    def gross_pnl(self):
        if self.exit_price is None:
            return None
        proceeds = self.exit_price * self.exit_qty
        return proceeds - self.total_buy_amount

    @property
    def net_pnl(self):
        if self.exit_price is None:
            return None
        proceeds = self.exit_price * self.exit_qty
        total_cost = self.total_buy_amount + self.total_buy_fee + self.sell_fee + self.sell_tax
        return proceeds - total_cost

    @property
    def return_pct(self):
        if self.exit_price is None or self.total_buy_amount == 0:
            return None
        return self.net_pnl / (self.total_buy_amount + self.total_buy_fee) * 100


def _calc_take_profit_price(base_high, base_low):
    ratio = (base_high - base_low) / base_high
    if ratio >= PROFIT_RATIO_THRESHOLD:
        return base_low + (base_high - base_low) * PROFIT_RATIO_HIGH_FACTOR
    return base_high


def _price_touch(day_open, day_high, day_low, target, direction="up"):
    """
    해당 일봉이 target 가격에 도달했는지, 도달했다면 실제 체결가를 반환.
    direction='up'   : 가격이 아래에서 위로 올라가 target에 도달 (예: 1차 매수, 익절)
                        -> 시가가 이미 target을 넘겨 갭상승 출발하면 시가로 체결
    direction='down' : 가격이 위에서 아래로 내려가 target에 도달 (예: 2차/3차 매수)
                        -> 시가가 이미 target 아래로 갭하락 출발하면 시가로 체결
    """
    if direction == "up":
        if day_open >= target:
            return day_open
        if day_high >= target:
            return target
    elif direction == "down":
        if day_open <= target:
            return day_open
        if day_low <= target:
            return target
    return None


def simulate_stock(df, stock_code: str, ma_halt_period: Optional[int] = None) -> List[TradeCycle]:
    """
    단일 종목에 대해 시뮬레이션 기간 전체에 걸쳐 여러 매매 사이클을 실행한다.

    Args:
        df: prepare_indicators() 적용된 DataFrame (date 오름차순)
        stock_code: 종목코드 (로그/표시용)
        ma_halt_period: 60 또는 40 (신규진입 중단 기준 이평선 기간). None이면 미적용.

    Returns:
        TradeCycle 리스트
    """
    n = len(df)
    date = df["date"].values
    open_ = df["open"].values
    high = df["high"].values
    low = df["low"].values
    close = df["close"].values

    halt_col = f"ma{ma_halt_period}_rising" if ma_halt_period else None

    cycles: List[TradeCycle] = []
    cycle_no = 0
    search_idx = 0

    while search_idx < n:
        pattern = find_bearish_pattern(df, search_idx)
        if pattern is None:
            break

        entry = resolve_entry(df, pattern)
        if entry is None:
            break  # 데이터 끝까지 진입 트리거가 발생하지 않음

        # 신규진입(1차) 중단 옵션 체크: 진입일에 halt 이평선이 이미 하락 상태면 이 패턴은 매수 자체를 하지 않음
        if halt_col is not None and not df[halt_col].values[entry.entry_idx]:
            # 1차 매수 자체가 신규 진입이므로 중단 대상 -> 이 사이클은 스킵하고 다음 탐색으로
            search_idx = entry.entry_idx + 1
            continue

        cycle_no += 1
        cycle = TradeCycle(
            cycle_no=cycle_no,
            pattern_day1_date=date[pattern.day1_idx],
            pattern_day3_date=date[pattern.day3_idx],
            base_high=entry.final_base_high,
            base_low=entry.final_base_low,
            base_center=entry.final_base_center,
        )

        base_high = entry.final_base_high
        base_low = entry.final_base_low
        base_center = entry.final_base_center
        tier2_price = (base_center + base_low) / 2
        tier3_price = base_low + (base_center - base_low) / 4
        take_profit_price = _calc_take_profit_price(base_high, base_low)

        # 1차 매수 체결
        qty1 = math.floor(BUY_AMOUNT_1ST / entry.entry_price)
        fee1 = entry.entry_price * qty1 * BUY_FEE_RATE
        cycle.fills.append(Fill(1, date[entry.entry_idx], entry.entry_price, qty1,
                                 entry.entry_price * qty1, fee1))

        tier2_filled = False
        tier3_filled = False
        exit_done = False
        halted = False  # 이 시점 이후 신규진입(2,3차) 중단 여부

        i = entry.entry_idx + 1
        while i < n:
            o, h, l, c = open_[i], high[i], low[i], close[i]

            if halt_col is not None and not df[halt_col].values[i]:
                halted = True

            # 손절/익절 동시 충족 시 익절 우선 처리하므로 익절부터 체크
            tp_fill = _price_touch(o, h, l, take_profit_price, "up")
            stop_triggered = (i > entry.entry_idx) and (close[i - 1] < base_low)

            if tp_fill is not None:
                remaining_qty = cycle.total_qty
                cycle.exit_date = date[i]
                cycle.exit_reason = "take_profit"
                cycle.exit_price = tp_fill
                cycle.exit_qty = remaining_qty
                cycle.sell_fee = tp_fill * remaining_qty * SELL_FEE_RATE
                cycle.sell_tax = tp_fill * remaining_qty * SELL_TAX_RATE
                exit_done = True
                break

            if stop_triggered:
                # 다음날 시가에 전량 매도
                sell_price = o
                remaining_qty = cycle.total_qty
                cycle.exit_date = date[i]
                cycle.exit_reason = "stop_loss"
                cycle.exit_price = sell_price
                cycle.exit_qty = remaining_qty
                cycle.sell_fee = sell_price * remaining_qty * SELL_FEE_RATE
                cycle.sell_tax = sell_price * remaining_qty * SELL_TAX_RATE
                exit_done = True
                break

            # 2차/3차 매수 (halted 이후에는 신규 진입 중단, 단 이미 체결된 차수는 유지)
            if not halted:
                if not tier2_filled:
                    fp = _price_touch(o, h, l, tier2_price, "down")
                    if fp is not None:
                        qty2 = math.floor(BUY_AMOUNT_2ND / fp)
                        if qty2 > 0:
                            fee2 = fp * qty2 * BUY_FEE_RATE
                            cycle.fills.append(Fill(2, date[i], fp, qty2, fp * qty2, fee2))
                        tier2_filled = True
                if not tier3_filled:
                    fp = _price_touch(o, h, l, tier3_price, "down")
                    if fp is not None:
                        qty3 = math.floor(BUY_AMOUNT_3RD / fp)
                        if qty3 > 0:
                            fee3 = fp * qty3 * BUY_FEE_RATE
                            cycle.fills.append(Fill(3, date[i], fp, qty3, fp * qty3, fee3))
                        tier3_filled = True

            i += 1

        if not exit_done:
            # 시뮬레이션 기간 종료 시까지 미청산 -> 마지막 종가 기준 평가(참고용, 미확정 손익)
            cycle.exit_date = date[-1]
            cycle.exit_reason = "open_at_end"
            cycle.exit_price = close[-1]
            cycle.exit_qty = cycle.total_qty
            cycle.sell_fee = close[-1] * cycle.total_qty * SELL_FEE_RATE
            cycle.sell_tax = close[-1] * cycle.total_qty * SELL_TAX_RATE

        cycles.append(cycle)
        # 재탐색은 이번 사이클 청산일 다음날부터
        search_idx = (i + 1) if exit_done else n

    return cycles
