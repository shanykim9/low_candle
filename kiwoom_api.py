"""
kiwoom_api.py
키움증권 REST API 인증 및 일봉 데이터 조회 모듈

- .env에 KIWOOM_APP_KEY / KIWOOM_APP_SECRET 가 있으면 REAL 모드.
- 키가 없으면 로직 검증용 MOCK 일봉을 생성한다.
- 조회 결과는 로컬 캐시(CSV)에 저장하여 반복 실행 시 API 재호출을 방지한다.
"""

import os
import re
import time
import datetime
from pathlib import Path

import requests
import pandas as pd
from dotenv import load_dotenv

ENV_PATH = Path(__file__).parent / ".env"
load_dotenv(ENV_PATH)

CACHE_DIR = Path(__file__).parent / "data_cache"
CACHE_DIR.mkdir(exist_ok=True)

KIWOOM_APP_KEY = (os.getenv("KIWOOM_APP_KEY") or "").strip() or None
KIWOOM_APP_SECRET = (os.getenv("KIWOOM_APP_SECRET") or "").strip() or None
KIWOOM_ENV = (os.getenv("KIWOOM_ENV") or "real").strip().lower()

_DEFAULT_HOSTS = {
    "real": "https://api.kiwoom.com",
    "paper": "https://mockapi.kiwoom.com",
    "mock": "https://mockapi.kiwoom.com",
    "demo": "https://mockapi.kiwoom.com",
}
KIWOOM_BASE_URL = (os.getenv("KIWOOM_BASE_URL") or "").strip() or _DEFAULT_HOSTS.get(
    KIWOOM_ENV, "https://api.kiwoom.com"
)

USE_MOCK = not (KIWOOM_APP_KEY and KIWOOM_APP_SECRET)

TOKEN_PATH = "/oauth2/token"
CHART_PATH = "/api/dostk/chart"
STKINFO_PATH = "/api/dostk/stkinfo"
CHART_API_ID = "ka10081"
MASTER_API_ID = "ka10099"

REQUEST_DELAY_SECONDS = 0.25
MAX_CHART_PAGES = 20
MASTER_CACHE_PATH = CACHE_DIR / "stock_master.csv"
MASTER_CACHE_MAX_AGE_SEC = 24 * 3600

# 종목명 입력 시 API 종목리스트 조회 전 빠른 매핑
BUILTIN_NAME_TO_CODE = {
    "삼성전자": "005930",
    "SK하이닉스": "000660",
    "에스케이하이닉스": "000660",
    "하이닉스": "000660",
}


class KiwoomAPIError(Exception):
    """키움 API 관련 예외 (인증 실패, 종목코드 오류, 상장폐지/거래정지 등)"""
    pass


def _norm_name(text: str) -> str:
    s = (text or "").strip().upper()
    s = s.replace("주식회사", "").replace("(주)", "")
    return re.sub(r"[\s\-_.]", "", s)


def _abs_num(value) -> float:
    if value is None or value == "":
        raise ValueError("empty")
    text = str(value).replace(",", "").strip()
    if text.startswith("+"):
        text = text[1:]
    return abs(float(text))


class KiwoomClient:
    def __init__(self):
        self.app_key = KIWOOM_APP_KEY
        self.app_secret = KIWOOM_APP_SECRET
        self.base_url = KIWOOM_BASE_URL.rstrip("/")
        self.access_token = None
        self.token_expires_at = 0
        self._stock_master = None

    # ── 인증 ────────────────────────────────────────────
    def authenticate(self):
        """OAuth 접근토큰 발급. USE_MOCK=True면 더미 토큰 반환."""
        if USE_MOCK:
            self.access_token = "MOCK_TOKEN"
            self.token_expires_at = time.time() + 3600
            return self.access_token

        if self.access_token and time.time() < self.token_expires_at - 60:
            return self.access_token

        url = f"{self.base_url}{TOKEN_PATH}"
        payload = {
            "grant_type": "client_credentials",
            "appkey": self.app_key,
            "secretkey": self.app_secret,
        }
        headers = {"Content-Type": "application/json;charset=UTF-8"}
        try:
            resp = requests.post(url, headers=headers, json=payload, timeout=15)
        except requests.RequestException as e:
            raise KiwoomAPIError(f"인증 요청 실패: {e}") from e

        try:
            data = resp.json()
        except ValueError:
            raise KiwoomAPIError(
                f"인증 응답이 JSON이 아닙니다 (HTTP {resp.status_code})."
            )

        token = data.get("token")
        return_code = data.get("return_code")
        return_msg = data.get("return_msg") or ""

        if not token or return_code not in (0, "0", None):
            hint = ""
            if "mockapi" not in self.base_url:
                hint = " 모의투자용 앱키라면 .env에 KIWOOM_ENV=paper 를 넣으세요."
            else:
                hint = " 실전투자용 앱키라면 .env에서 KIWOOM_ENV=paper 를 제거하세요."
            detail = return_msg or f"HTTP {resp.status_code}, keys={list(data.keys())}"
            raise KiwoomAPIError(f"인증 실패: {detail}.{hint}")

        self.access_token = token
        expires_dt = data.get("expires_dt")
        try:
            self.token_expires_at = datetime.datetime.strptime(
                str(expires_dt), "%Y%m%d%H%M%S"
            ).timestamp()
        except (TypeError, ValueError):
            self.token_expires_at = time.time() + 3600
        return self.access_token

    def _post(self, path: str, api_id: str, body: dict, cont_yn: str = "N", next_key: str = ""):
        self.authenticate()
        headers = {
            "Content-Type": "application/json;charset=UTF-8",
            "authorization": f"Bearer {self.access_token}",
            "api-id": api_id,
            "cont-yn": cont_yn or "N",
            "next-key": next_key or "",
        }
        try:
            resp = requests.post(
                f"{self.base_url}{path}", headers=headers, json=body, timeout=20,
            )
        except requests.RequestException as e:
            raise KiwoomAPIError(f"API 호출 실패 ({api_id}): {e}") from e

        try:
            data = resp.json()
        except ValueError:
            raise KiwoomAPIError(
                f"API 응답이 JSON이 아닙니다 ({api_id}, HTTP {resp.status_code})."
            )

        return_code = data.get("return_code")
        if return_code not in (0, "0", None):
            raise KiwoomAPIError(
                f"[{api_id}] {data.get('return_msg') or f'return_code={return_code}'}"
            )

        cont = (
            resp.headers.get("cont-yn")
            or data.get("cont_yn")
            or data.get("cont-yn")
            or "N"
        )
        nxt = (
            resp.headers.get("next-key")
            or data.get("next_key")
            or data.get("next-key")
            or ""
        )
        return data, str(cont), str(nxt)

    # ── 종목명/코드 해석 ───────────────────────────────────
    def resolve_stock(self, query: str) -> tuple[str, str]:
        """입력값(종목코드 또는 종목명)을 (종목코드, 종목명)으로 변환한다."""
        q = (query or "").strip()
        if not q:
            raise KiwoomAPIError("종목 입력이 비어 있습니다.")

        if q.isdigit():
            code = q.zfill(6)
            name = self._name_for_code(code) or ""
            return code, name

        builtin = BUILTIN_NAME_TO_CODE.get(_norm_name(q))
        if builtin:
            name = self._name_for_code(builtin) or q
            return builtin, name

        master = self._get_stock_master()
        exact = [row for row in master if _norm_name(row["name"]) == _norm_name(q)]
        if len(exact) == 1:
            return exact[0]["code"], exact[0]["name"]
        if len(exact) > 1:
            kospi = [row for row in exact if str(row.get("market", "")).startswith("0")]
            pick = kospi[0] if kospi else exact[0]
            return pick["code"], pick["name"]

        partial = [row for row in master if _norm_name(q) in _norm_name(row["name"])]
        if len(partial) == 1:
            return partial[0]["code"], partial[0]["name"]
        if len(partial) > 1:
            preview = ", ".join(f"{r['name']}({r['code']})" for r in partial[:8])
            raise KiwoomAPIError(
                f"종목명 '{q}'이(가) 여러 건입니다: {preview}. 6자리 종목코드로 입력하세요."
            )
        raise KiwoomAPIError(
            f"종목 '{q}'을(를) 찾을 수 없습니다. 6자리 종목코드로 입력해 보세요. 예: 000660"
        )

    def _name_for_code(self, code: str) -> str:
        try:
            master = self._get_stock_master()
        except KiwoomAPIError:
            return ""
        for row in master:
            if row["code"] == code:
                return row["name"]
        return ""

    def _get_stock_master(self) -> list[dict]:
        if self._stock_master is not None:
            return self._stock_master

        if MASTER_CACHE_PATH.exists():
            age = time.time() - MASTER_CACHE_PATH.stat().st_mtime
            if age < MASTER_CACHE_MAX_AGE_SEC:
                df = pd.read_csv(MASTER_CACHE_PATH, dtype=str)
                self._stock_master = df.to_dict("records")
                return self._stock_master

        if USE_MOCK:
            self._stock_master = [
                {"code": code, "name": name, "market": ""}
                for name, code in BUILTIN_NAME_TO_CODE.items()
            ]
            return self._stock_master

        rows = []
        for mrkt_tp in ("0", "10"):
            data, _, _ = self._post(STKINFO_PATH, MASTER_API_ID, {"mrkt_tp": mrkt_tp})
            items = data.get("list") or []
            for item in items:
                code = str(item.get("code") or item.get("stk_cd") or "").zfill(6)
                name = item.get("name") or item.get("stk_nm") or ""
                if code and name:
                    rows.append({"code": code, "name": name, "market": mrkt_tp})
            time.sleep(REQUEST_DELAY_SECONDS)

        if rows:
            pd.DataFrame(rows).to_csv(MASTER_CACHE_PATH, index=False)
        self._stock_master = rows
        return self._stock_master

    # ── 일봉 데이터 조회 ───────────────────────────────────
    def get_daily_ohlcv(self, stock_code: str, start_date: str, end_date: str,
                         use_cache: bool = True) -> pd.DataFrame:
        """
        종목의 일봉 OHLCV 데이터를 조회한다.

        Args:
            stock_code: 6자리 종목코드 (예: '005930')
            start_date: 'YYYYMMDD'
            end_date: 'YYYYMMDD'
            use_cache: 로컬 캐시 사용 여부

        Returns:
            DataFrame[date, open, high, low, close, volume] (date 오름차순 정렬)
        """
        cache_path = CACHE_DIR / f"{stock_code}_{start_date}_{end_date}.csv"
        if use_cache and cache_path.exists():
            df = pd.read_csv(cache_path, parse_dates=["date"])
            return df

        if USE_MOCK:
            df = self._mock_ohlcv(stock_code, start_date, end_date)
        else:
            df = self._fetch_ohlcv_real(stock_code, start_date, end_date)

        if df.empty:
            raise KiwoomAPIError(
                f"[{stock_code}] 데이터 없음 — 종목코드 오류, 상장폐지, "
                f"또는 거래정지 종목일 수 있습니다."
            )

        df.to_csv(cache_path, index=False)
        return df

    def _fetch_ohlcv_real(self, stock_code, start_date, end_date) -> pd.DataFrame:
        """키움 REST ka10081(주식일봉차트조회)로 일봉을 가져온다."""
        body = {
            "stk_cd": stock_code,
            "base_dt": end_date,
            "upd_stkpc_tp": "1",
        }
        collected = []
        cont_yn, next_key = "N", ""

        for page in range(MAX_CHART_PAGES):
            data, cont_yn, next_key = self._post(
                CHART_PATH, CHART_API_ID, body, cont_yn=cont_yn, next_key=next_key,
            )
            rows = data.get("stk_dt_pole_chart_qry") or []
            collected.extend(rows)

            dts = [str(r.get("dt") or "") for r in rows if r.get("dt")]
            oldest = min(dts) if dts else ""
            if oldest and oldest <= start_date:
                break
            if cont_yn != "Y":
                break
            time.sleep(REQUEST_DELAY_SECONDS)

        records = []
        for row in collected:
            dt = str(row.get("dt") or "")
            if not dt or dt < start_date or dt > end_date:
                continue
            try:
                records.append({
                    "date": pd.to_datetime(dt, format="%Y%m%d"),
                    "open": _abs_num(row.get("open_pric")),
                    "high": _abs_num(row.get("high_pric")),
                    "low": _abs_num(row.get("low_pric")),
                    "close": _abs_num(row.get("cur_prc")),
                    "volume": int(_abs_num(row.get("trde_qty"))),
                })
            except (TypeError, ValueError):
                continue

        if not records:
            return pd.DataFrame(columns=["date", "open", "high", "low", "close", "volume"])

        df = pd.DataFrame(records).drop_duplicates(subset=["date"])
        return df.sort_values("date").reset_index(drop=True)

    def _mock_ohlcv(self, stock_code, start_date, end_date) -> pd.DataFrame:
        """개발/테스트용 모의 일봉 데이터 생성 (재현 가능하도록 종목코드로 시드 고정)."""
        import numpy as np
        start = pd.to_datetime(start_date, format="%Y%m%d")
        end = pd.to_datetime(end_date, format="%Y%m%d")
        dates = pd.bdate_range(start, end)
        if len(dates) == 0:
            return pd.DataFrame(columns=["date", "open", "high", "low", "close", "volume"])

        seed = sum(ord(c) for c in stock_code)
        rng = np.random.default_rng(seed)

        n = len(dates)
        trend = np.linspace(0, rng.uniform(-0.3, 0.5), n)
        noise = rng.normal(0, 0.015, n).cumsum()
        base_price = rng.uniform(10000, 80000)
        close = base_price * (1 + trend + noise)
        close = np.maximum(close, 1000)

        open_ = close * (1 + rng.normal(0, 0.008, n))
        high = np.maximum(open_, close) * (1 + np.abs(rng.normal(0, 0.006, n)))
        low = np.minimum(open_, close) * (1 - np.abs(rng.normal(0, 0.006, n)))
        volume = rng.integers(50_000, 2_000_000, n)

        return pd.DataFrame({
            "date": dates, "open": open_.round(0), "high": high.round(0),
            "low": low.round(0), "close": close.round(0), "volume": volume,
        })


def get_lookback_start_date(sim_start_date: str, buffer_days: int = 240) -> str:
    """이평선 계산을 위해 시뮬레이션 시작일보다 buffer_days 거래일 이전 날짜를 계산 (캘린더일 버퍼 여유 포함)."""
    dt = datetime.datetime.strptime(sim_start_date, "%Y%m%d")
    calendar_buffer = int(buffer_days * 1.6) + 20
    lookback = dt - datetime.timedelta(days=calendar_buffer)
    return lookback.strftime("%Y%m%d")
