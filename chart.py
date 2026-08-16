"""
chart.py
캔들차트 + 이동평균선 + 사이클별 기준고가/저가/중심가 라인 + 매수/매도 마커
"""

import plotly.graph_objects as go


def build_candle_chart(df, cycles, title="시뮬레이션 차트"):
    fig = go.Figure()

    fig.add_trace(go.Candlestick(
        x=df["date"], open=df["open"], high=df["high"], low=df["low"], close=df["close"],
        name="캔들", increasing_line_color="red", decreasing_line_color="blue",
    ))

    for p, color in [(240, "purple"), (120, "orange"), (60, "green"), (40, "gray")]:
        col = f"ma{p}"
        if col in df.columns:
            fig.add_trace(go.Scatter(x=df["date"], y=df[col], mode="lines",
                                      name=f"{p}일선", line=dict(width=1, color=color)))

    buy_x, buy_y, buy_text = [], [], []
    sell_x, sell_y, sell_text = [], [], []

    for c in cycles:
        # 사이클 구간의 기준선 표시 (패턴성립일 ~ 청산일)
        fig.add_shape(type="line", x0=c.pattern_day3_date, x1=c.exit_date,
                       y0=c.base_high, y1=c.base_high,
                       line=dict(color="firebrick", width=1, dash="dot"))
        fig.add_shape(type="line", x0=c.pattern_day3_date, x1=c.exit_date,
                       y0=c.base_low, y1=c.base_low,
                       line=dict(color="royalblue", width=1, dash="dot"))
        fig.add_shape(type="line", x0=c.pattern_day3_date, x1=c.exit_date,
                       y0=c.base_center, y1=c.base_center,
                       line=dict(color="black", width=1, dash="dash"))

        for f in c.fills:
            buy_x.append(f.date)
            buy_y.append(f.price)
            buy_text.append(f"{c.cycle_no}회차 {f.tier}차매수")

        if c.exit_date is not None:
            sell_x.append(c.exit_date)
            sell_y.append(c.exit_price)
            sell_text.append(f"{c.cycle_no}회차 {c.exit_reason}")

    fig.add_trace(go.Scatter(x=buy_x, y=buy_y, mode="markers", name="매수",
                              marker=dict(symbol="triangle-up", size=10, color="red"),
                              text=buy_text, hoverinfo="text+y"))
    fig.add_trace(go.Scatter(x=sell_x, y=sell_y, mode="markers", name="매도/청산",
                              marker=dict(symbol="triangle-down", size=10, color="blue"),
                              text=sell_text, hoverinfo="text+y"))

    fig.update_layout(title=title, xaxis_rangeslider_visible=False, height=650)
    return fig
