# 이동평균선·음봉패턴 매매 시뮬레이터

## 실행 방법

```bash
# 1) 가상환경(선택) 후 패키지 설치
pip install -r requirements.txt

# 2) 키움 API 키 설정 (.env 파일 생성)
#    KIWOOM_APP_KEY=...
#    KIWOOM_APP_SECRET=...
#    KIWOOM_ENV=paper          # 모의투자용 앱키일 때만 (실전 키면 생략)
#    (키가 없으면 자동으로 모의 데이터 MOCK 모드로 동작 — 로직 검증용)

# 3) 앱 실행
streamlit run app.py
```

## 파일 구조

| 파일 | 역할 |
|---|---|
| `config.py` | 수수료율/세율/매수금액 등 전역 상수 |
| `kiwoom_api.py` | 키움 REST API 인증 + 일봉조회 (+ 캐시, MOCK 모드) |
| `indicators.py` | 이동평균(SMA) 계산 및 상승 판정 |
| `pattern.py` | 3거래일 연속 음봉 패턴 탐지 + 기준고가/저가/중심가 계산·갱신 |
| `simulator.py` | 분할매수(1~3차)/손절/익절/수수료 반영 사이클 시뮬레이션 |
| `stock_input.py` | 텍스트/.md 종목 입력 파싱 |
| `runner.py` | 종목 단위 실행(조회→지표→시뮬레이션) + 결과 표 변환 |
| `orchestrator.py` | 다중종목 × 60/40일선 옵션 조합 실행 |
| `chart.py` | Plotly 캔들차트 + 기준가/매매시점 시각화 |
| `app.py` | Streamlit 대시보드 |

## 주의사항 (실거래 적용 전 확인 필요)

- 모의투자 앱키는 실전 도메인(`api.kiwoom.com`)에서 인증이 거절됩니다. 그때는 `KIWOOM_ENV=paper` 로 `mockapi.kiwoom.com`을 쓰세요.
- `config.py`의 매도 시 증권거래세율(`SELL_TAX_RATE`)은 최신 세율로 확인 후 조정하세요.
- 갭 발생 시 목표가 대신 시가로 체결하는 로직이 반영되어 있어, 극단적 갭 상황에서는
  매수가가 익절가보다 높게 체결되어 손실이 나는 경우가 있을 수 있습니다(명세서 반영에 따른 정상 동작).
