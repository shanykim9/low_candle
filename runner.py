"""
runner.py
종목별 데이터 조회 -> 지표계산 -> 시뮬레이션 실행 -> 결과 집계/표 변환까지 묶는 상위 실행 모듈
"""

import datetime
import pandas as pd

from kiwoom_api import KiwoomClient, KiwoomAPIError, get_lookback_start_date
from indicators import prepare_indicators
from simulator import simulate_stock
from config import MIN_REQUIRED_ROWS

PRESET_MONTHS = {
    "6개월": 6, "1년": 12, "1년 6개월": 18, "2년": 24,
    "3년": 36, "4년": 48, "5년": 60,
}


def preset_to_dates(preset_label: str, end_date: datetime.date = None):
    end_date = end_date or datetime.date.today()
    months = PRESET_MONTHS[preset_label]
    start_date = end_date - datetime.timedelta(days=int(months * 30.44))
    return start_date.strftime("%Y%m%d"), end_date.strftime("%Y%m%d")


def run_single_stock(client: KiwoomClient, stock_code: str, sim_start: str, sim_end: str,
                      ma_halt_period=None):
    """
    한 종목에 대해 (필요 시 240일 이평 버퍼 포함) 데이터를 조회하고
    시뮬레이션 기간(sim_start~sim_end) 구간만 잘라서 시뮬레이션을 실행한다.

    Returns dict: {status: 'ok'|'error', message, df(지표포함, 조회 전체구간), cycles}
    """
    lookback_start = get_lookback_start_date(sim_start)
    try:
        raw = client.get_daily_ohlcv(stock_code, lookback_start, sim_end)
    except KiwoomAPIError as e:
        return {"status": "error", "message": str(e), "df": None, "cycles": []}

    if len(raw) < MIN_REQUIRED_ROWS:
        return {
            "status": "error",
            "message": f"[{stock_code}] 데이터 부족(상장 240거래일 미만 등)으로 이평선 계산 불가 (조회된 행수: {len(raw)})",
            "df": None, "cycles": [],
        }

    df = prepare_indicators(raw)

    sim_start_ts = pd.to_datetime(sim_start, format="%Y%m%d")
    sim_df = df[df["date"] >= sim_start_ts].reset_index(drop=True)
    if sim_df.empty:
        return {"status": "error", "message": f"[{stock_code}] 시뮬레이션 구간에 데이터가 없습니다.",
                "df": df, "cycles": []}

    cycles = simulate_stock(sim_df, stock_code, ma_halt_period=ma_halt_period)
    return {"status": "ok", "message": "", "df": sim_df, "cycles": cycles}


def cycles_to_trade_table(cycles, stock_code: str, stock_name: str = "") -> pd.DataFrame:
    """매매 이력 테이블 (요구사항 8-1)"""
    rows = []
    for c in cycles:
        fills_by_tier = {f.tier: f for f in c.fills}
        row = {
            "종목코드": stock_code, "종목명": stock_name, "사이클": c.cycle_no,
            "패턴성립일": c.pattern_day3_date, "기준고가": c.base_high,
            "기준저가": c.base_low, "기준중심가": round(c.base_center, 1),
        }
        for tier in (1, 2, 3):
            f = fills_by_tier.get(tier)
            row[f"{tier}차매수일"] = f.date if f else None
            row[f"{tier}차매수가"] = f.price if f else None
            row[f"{tier}차매수량"] = f.qty if f else None
            row[f"{tier}차매수금액"] = round(f.amount) if f else None
        row["청산사유"] = c.exit_reason
        row["청산일"] = c.exit_date
        row["청산가"] = c.exit_price
        row["매도수량"] = c.exit_qty
        rows.append(row)
    return pd.DataFrame(rows)


def cycles_to_pnl_table(cycles, stock_code: str, stock_name: str = "") -> pd.DataFrame:
    """손익 요약 테이블 (요구사항 8-2)"""
    rows = []
    for c in cycles:
        rows.append({
            "종목코드": stock_code, "종목명": stock_name, "사이클": c.cycle_no,
            "세전손익": round(c.gross_pnl) if c.gross_pnl is not None else None,
            "매수수수료": round(c.total_buy_fee),
            "매도수수료+세금": round(c.sell_fee + c.sell_tax),
            "세후순손익": round(c.net_pnl) if c.net_pnl is not None else None,
            "수익률(%)": round(c.return_pct, 2) if c.return_pct is not None else None,
            "청산사유": c.exit_reason,
        })
    return pd.DataFrame(rows)


def summarize_cycles(cycles) -> dict:
    """전체 요약 통계 (요구사항 8-3)"""
    closed = [c for c in cycles if c.exit_reason in ("stop_loss", "take_profit")]
    if not closed:
        return {
            "총매매사이클수": len(cycles), "승률(%)": None, "총순손익": 0,
            "평균수익률(%)": None, "최대손실사이클": None, "최대이익사이클": None,
        }
    wins = [c for c in closed if c.exit_reason == "take_profit"]
    total_net = sum(c.net_pnl for c in closed)
    avg_return = sum(c.return_pct for c in closed) / len(closed)
    worst = min(closed, key=lambda c: c.net_pnl)
    best = max(closed, key=lambda c: c.net_pnl)
    return {
        "총매매사이클수": len(cycles),
        "승률(%)": round(len(wins) / len(closed) * 100, 1),
        "총순손익": round(total_net),
        "평균수익률(%)": round(avg_return, 2),
        "최대손실사이클": f"{worst.cycle_no}회차 ({round(worst.net_pnl):,}원)",
        "최대이익사이클": f"{best.cycle_no}회차 ({round(best.net_pnl):,}원)",
    }
