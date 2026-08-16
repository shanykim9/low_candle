"""
app.py
키움증권 REST API 기반 이동평균선·음봉패턴 매매 시뮬레이터 - Streamlit 대시보드
"""

import datetime
import streamlit as st

from kiwoom_api import KIWOOM_BASE_URL, USE_MOCK
from stock_input import parse_text_codes, parse_md_codes, merge_stock_lists
from runner import PRESET_MONTHS, preset_to_dates
from orchestrator import run_batch
from chart import build_candle_chart

st.set_page_config(page_title="음봉패턴 매매 시뮬레이터", layout="wide")
st.title("📉 이동평균선·음봉패턴 매매 시뮬레이터")

if USE_MOCK:
    st.warning(
        "⚠️ 키움 API 키(.env의 KIWOOM_APP_KEY/KIWOOM_APP_SECRET)가 설정되지 않아 "
        "**모의(Mock) 데이터**로 동작 중입니다. 실제 시뮬레이션을 위해서는 .env에 키를 설정하세요."
    )
else:
    st.caption(f"키움 REST 연결: {KIWOOM_BASE_URL}  (모의투자 키면 .env에 KIWOOM_ENV=paper)")

# ── 1. 종목 입력 ────────────────────────────────────────────
st.header("1. 종목 입력")
col1, col2 = st.columns(2)
with col1:
    text_input = st.text_input("종목코드/종목명 (쉼표로 구분)", placeholder="예: 005930, 000660")
with col2:
    md_file = st.file_uploader(".md 파일 업로드", type=["md"])

text_codes = parse_text_codes(text_input)
md_codes = parse_md_codes(md_file.read().decode("utf-8")) if md_file else []
all_codes = merge_stock_lists(text_codes, md_codes)

if all_codes:
    st.success(f"대상 종목 ({len(all_codes)}개): {', '.join(all_codes)}")

# ── 2. 시뮬레이션 기간 ─────────────────────────────────────
st.header("2. 시뮬레이션 기간")
period_mode = st.radio("기간 설정 방식", ["프리셋", "직접 지정"], horizontal=True)

if period_mode == "프리셋":
    preset = st.selectbox("기간 프리셋", list(PRESET_MONTHS.keys()), index=1)
    sim_start, sim_end = preset_to_dates(preset)
else:
    c1, c2 = st.columns(2)
    with c1:
        start_d = st.date_input("시작일", value=datetime.date.today() - datetime.timedelta(days=365))
    with c2:
        end_d = st.date_input("종료일", value=datetime.date.today())
    sim_start, sim_end = start_d.strftime("%Y%m%d"), end_d.strftime("%Y%m%d")

st.caption(f"시뮬레이션 구간: {sim_start} ~ {sim_end} (이평선 계산을 위해 내부적으로 이전 데이터도 추가 조회)")

# ── 3. 60/40일선 옵션 ───────────────────────────────────────
st.header("3. 60일선 / 40일선 하락 옵션")
ma_option = st.radio("신규 진입 중단 기준", ["60일선만", "40일선만", "둘 다"], horizontal=True)

# ── 실행 ────────────────────────────────────────────────
run_btn = st.button("🚀 시뮬레이션 실행", type="primary", disabled=(len(all_codes) == 0))

if run_btn:
    with st.spinner("시뮬레이션 실행 중..."):
        try:
            results = run_batch(all_codes, sim_start, sim_end, ma_option)
            st.session_state["sim_results"] = results
        except Exception as e:
            st.error(f"실행 실패: {e}")

if "sim_results" in st.session_state:
    results = st.session_state["sim_results"]

    for code, opt_results in results.items():
        stock_name = ""
        for item in opt_results.values():
            stock_name = item.get("stock_name") or stock_name
        title = f"{stock_name} ({code})" if stock_name else code
        st.header(f"📊 {title} 결과")
        labels = list(opt_results.keys())

        tabs = st.tabs([f"{l}일선 기준" for l in labels]) if len(labels) > 1 else [st.container()]

        for tab, label in zip(tabs, labels):
            with tab:
                r = opt_results[label]
                if r["status"] != "ok":
                    st.error(r["message"])
                    continue

                st.subheader("전체 요약 통계")
                st.json(r["summary"])

                st.subheader("매매 이력")
                st.dataframe(r["trade_table"], use_container_width=True)

                st.subheader("손익 요약")
                st.dataframe(r["pnl_table"], use_container_width=True)

                if len(r["cycles"]) > 0:
                    st.subheader("차트")
                    fig = build_candle_chart(r["df"], r["cycles"], title=f"{code} ({label})")
                    st.plotly_chart(fig, use_container_width=True)
                else:
                    st.info("해당 조건으로 성립된 매매 사이클이 없습니다.")
