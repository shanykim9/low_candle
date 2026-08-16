"""
orchestrator.py
여러 종목 x (60일선/40일선/미적용) 옵션 조합을 순회 실행하고 결과를 모으는 최상위 함수
"""

from kiwoom_api import KiwoomAPIError, KiwoomClient
from runner import run_single_stock, cycles_to_trade_table, cycles_to_pnl_table, summarize_cycles


def run_batch(stock_codes: list[str], sim_start: str, sim_end: str,
              ma_option: str, stock_names: dict = None) -> dict:
    """
    Args:
        stock_codes: 종목코드 리스트
        ma_option: '60일선만' | '40일선만' | '둘 다'
        stock_names: {코드: 종목명} (선택)

    Returns:
        {
          stock_code: {
             '60': {status, message, trade_table, pnl_table, summary} (60일선 결과, 해당 시),
             '40': {...} (40일선 결과, 해당 시),
          }, ...
        }
    """
    stock_names = stock_names or {}
    client = KiwoomClient()

    if ma_option == "60일선만":
        halt_periods = {"60": 60}
    elif ma_option == "40일선만":
        halt_periods = {"40": 40}
    else:  # 둘 다
        halt_periods = {"60": 60, "40": 40}

    results = {}
    seen_codes = set()
    for query in stock_codes:
        try:
            code, resolved_name = client.resolve_stock(query)
        except KiwoomAPIError as e:
            results[query] = {
                label: {"status": "error", "message": str(e), "stock_name": ""}
                for label in halt_periods
            }
            continue

        if code in seen_codes:
            continue
        seen_codes.add(code)
        name = stock_names.get(code) or resolved_name or stock_names.get(query, "")
        results[code] = {}
        for label, halt_period in halt_periods.items():
            r = run_single_stock(client, code, sim_start, sim_end, ma_halt_period=halt_period)
            if r["status"] != "ok":
                results[code][label] = {
                    "status": "error", "message": r["message"], "stock_name": name,
                }
                continue
            results[code][label] = {
                "status": "ok",
                "stock_name": name,
                "df": r["df"],
                "cycles": r["cycles"],
                "trade_table": cycles_to_trade_table(r["cycles"], code, name),
                "pnl_table": cycles_to_pnl_table(r["cycles"], code, name),
                "summary": summarize_cycles(r["cycles"]),
            }
    return results
