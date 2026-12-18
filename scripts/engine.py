import json
import os
import re
import time
import warnings
from datetime import datetime, timedelta, timezone

import numpy as np
import pandas as pd
import requests
import yfinance as yf
from bs4 import BeautifulSoup

warnings.filterwarnings("ignore")

KST = timezone(timedelta(hours=9))
DEFAULT_TARGET_TRADE_DATE = "auto"
MARKET_CLOSE_CUTOFF_KST = (15, 40)  # KST 15:40 이후부터 당일 장마감 확정 데이터로 판별

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Referer": "https://stock.naver.com/",
}

STOCK_API_HEADERS = {
    "User-Agent": HEADERS["User-Agent"],
    "Referer": "https://stock.naver.com/",
    "Accept": "application/json, text/plain, */*",
}

SOSOK_TO_MARKET_TYPE = {
    "01": "KOSPI",
    "02": "KOSDAQ",
    "03": "FUT",
    "KOSPI": "KOSPI",
    "KOSDAQ": "KOSDAQ",
    "FUT": "FUT",
    "FUTURES": "FUT",
}

INST_GUBUN_CODES = ("1000", "2000", "3000", "3100", "4000", "5000", "6000", "7000")
FOREIGN_GUBUN_CODES = ("9000", "9001")
PENSION_GUBUN_CODES = ("6000", "7000")


def _now_kst():
    return datetime.now(KST)


def _latest_closed_kst_trade_date(now_kst=None):
    """
    KST 현재 시각 기준 최신 유효 장마감 거래일(상한일) 자동 판별:
    - 평일(월~금) 15:40 KST 이후: 당일 장마감 기준
    - 평일(월~금) 15:40 KST 이전(장전/장중): 직전 평일(금요일 포함) 장마감 기준
    - 주말(토/일): 직전 금요일 장마감 기준
    ※ 공휴일은 실제 거래일 데이터(df.index <= target_ts) 필터로 직전 유효 거래일에 자동 정렬됩니다.
    """
    now = now_kst or _now_kst()
    cutoff_h, cutoff_m = MARKET_CLOSE_CUTOFF_KST
    d = now.date()

    if d.weekday() == 5:  # 토요일
        d = d - timedelta(days=1)
    elif d.weekday() == 6:  # 일요일
        d = d - timedelta(days=2)
    else:
        if (now.hour, now.minute) < (cutoff_h, cutoff_m):
            d = d - timedelta(days=1)
            while d.weekday() >= 5:
                d = d - timedelta(days=1)

    return pd.Timestamp(datetime(d.year, d.month, d.day))


def resolve_target_trade_date(target_date=None):
    """
    수집 기준일 결정:
    - 기본값('auto' 또는 빈 문자열): KST 현재 시각 기준 최신 장마감 거래일 자동 판별
      (장중/장전에는 직전 거래일, 장마감 15:40 KST 이후에는 당일)
    - 명시적 YYYY-MM-DD(또는 TARGET_TRADE_DATE 환경변수) 지정 시 해당 날짜 기준 고정
    """
    raw = (
        target_date
        if target_date is not None
        else os.environ.get("TARGET_TRADE_DATE", DEFAULT_TARGET_TRADE_DATE)
    )
    raw_str = str(raw or "").strip()
    if not raw_str or raw_str.lower() == "auto":
        return _latest_closed_kst_trade_date()
    dt = _parse_kr_date(raw_str)
    if dt is None:
        return _latest_closed_kst_trade_date()
    return pd.Timestamp(dt)


def _to_float(val, default=np.nan):
    if val is None:
        return default
    s = (
        str(val)
        .strip()
        .replace(",", "")
        .replace("%", "")
        .replace("배", "")
        .replace("원", "")
        .replace("억", "")
    )
    s = re.sub(r"[^0-9.\-+]", "", s)
    if s in ("", "-", "+", ".", "-.", "+."):
        return default
    try:
        return float(s)
    except Exception:
        return default


def _parse_kr_date(val):
    """YYYYMMDD / YYYY-MM-DD / YYYY.MM.DD / YY.MM.DD 등 다양한 날짜 포맷 안전 파싱"""
    if val is None:
        return None
    s = str(val).strip()
    if not s:
        return None
    m8 = re.match(r"^(\d{4})(\d{2})(\d{2})$", s)
    if m8:
        try:
            return datetime(int(m8.group(1)), int(m8.group(2)), int(m8.group(3)))
        except ValueError:
            return None
    m_full = re.match(r"^(\d{4})[.\-/](\d{1,2})[.\-/](\d{1,2})", s)
    if m_full:
        try:
            return datetime(int(m_full.group(1)), int(m_full.group(2)), int(m_full.group(3)))
        except ValueError:
            return None
    m_short = re.match(r"^(\d{2})[.\-/](\d{1,2})[.\-/](\d{1,2})", s)
    if m_short:
        try:
            return datetime(2000 + int(m_short.group(1)), int(m_short.group(2)), int(m_short.group(3)))
        except ValueError:
            return None
    return None


def _decode_naver_html(res):
    """구형 네이버 금융 HTML(EUC-KR) 및 신형 UTF-8 페이지 인코딩 안전 디코딩"""
    ct = (res.headers.get("Content-Type") or "").lower()
    if "euc-kr" in ct or "cp949" in ct:
        res.encoding = "cp949"
        return res.text
    if "utf-8" in ct:
        res.encoding = "utf-8"
        return res.text
    try:
        return res.content.decode("utf-8")
    except UnicodeDecodeError:
        return res.content.decode("cp949", errors="replace")


def fetch_naver_index_prices(session, code="KOSPI", pages=15, page_size=60):
    """
    네이버 증권 지수 일봉 시계열 수집 (종가 + 거래량 + 거래대금)
    1순위: stock.naver.com 신규 JSON API (거래량·거래대금 포함)
    2순위: m.stock.naver.com 모바일 JSON API (종가 백업)
    """
    records = []
    cursor = None
    max_pages = max(10, int(pages))
    for page_idx in range(max_pages):
        url = f"https://stock.naver.com/api/stockSecurity/indices/v2/domestic/{code}/daily-prices?size=100"
        if cursor:
            url += f"&cursor={cursor}"
        try:
            res = session.get(url, headers=STOCK_API_HEADERS, timeout=12)
            if res.status_code != 200:
                if page_idx == 0:
                    print(f"    [로그] 지수({code}) 신규 API HTTP {res.status_code}: {res.text[:160]}")
                break
            data = res.json()
            items = data.get("items") if isinstance(data, dict) else None
            if page_idx == 0 and items:
                print(
                    f"    [원문샘플] 지수({code}) keys={list(items[0].keys())} | "
                    f"row0={json.dumps(items[0], ensure_ascii=False)[:180]}"
                )
            if not items:
                break
            for item in items:
                dt = _parse_kr_date(item.get("tradingDateKst"))
                close_v = _to_float(item.get("closingPrice"))
                if dt is None or np.isnan(close_v) or close_v <= 0:
                    continue
                vol_v = _to_float(item.get("tradingVolume"), default=np.nan)
                val_raw = _to_float(item.get("tradingValue"), default=np.nan)
                val_tril = (val_raw / 1e12) if (not np.isnan(val_raw) and val_raw > 0) else np.nan
                records.append(
                    {
                        "Date": pd.Timestamp(dt),
                        "close": close_v,
                        "volume": vol_v,
                        "value_raw": val_raw,
                        "val_tril": val_tril,
                    }
                )
            if not data.get("hasNext") or not data.get("cursor"):
                break
            cursor = data.get("cursor")
        except Exception as e:
            print(f"[경고] 네이버 신규 지수({code}) 수집 실패: {e}")
            break

    if records:
        df = pd.DataFrame(records).drop_duplicates(subset=["Date"]).set_index("Date").sort_index()
        df.attrs["source"] = "stock.naver.com/daily-prices"
        return df

    # 2순위 백업: m.stock.naver.com 모바일 지수 API
    m_records = []
    for page in range(1, pages + 1):
        url = f"https://m.stock.naver.com/api/index/{code}/price?pageSize={page_size}&page={page}"
        try:
            res = session.get(url, headers=STOCK_API_HEADERS, timeout=10)
            if res.status_code != 200:
                break
            data = res.json()
            if not isinstance(data, list) or not data:
                break
            for item in data:
                dt = _parse_kr_date(item.get("localTradedAt"))
                close_v = _to_float(item.get("closePrice"))
                if dt is None or np.isnan(close_v) or close_v <= 0:
                    continue
                vol_v = _to_float(item.get("accumulatedTradingVolume"), default=np.nan)
                val_raw = _to_float(item.get("accumulatedTradingValue"), default=np.nan)
                val_tril = (val_raw / 1e12) if (not np.isnan(val_raw) and val_raw > 0) else np.nan
                m_records.append(
                    {
                        "Date": pd.Timestamp(dt),
                        "close": close_v,
                        "volume": vol_v,
                        "value_raw": val_raw,
                        "val_tril": val_tril,
                    }
                )
        except Exception as e:
            print(f"[경고] 네이버 모바일 지수({code}) {page}페이지 수집 실패: {e}")
            break

    if not m_records:
        empty_df = pd.DataFrame(columns=["close", "volume", "value_raw", "val_tril"])
        empty_df.attrs["source"] = "empty"
        return empty_df
    df = pd.DataFrame(m_records).drop_duplicates(subset=["Date"]).set_index("Date").sort_index()
    df.attrs["source"] = "m.stock.naver.com/price"
    return df


def fetch_naver_index_trading_value(session, code="KOSPI", pages=12):
    """
    네이버 증권 일별 거래대금(조원) 수집
    1순위: stock.naver.com 신규 지수 일별 JSON API (tradingValue 원 -> 조원)
    2순위: 구형 finance.naver.com sise_index_day.naver HTML 파서 백업
    """
    records = []
    cursor = None
    for _ in range(max(6, int(pages))):
        url = f"https://stock.naver.com/api/stockSecurity/indices/v2/domestic/{code}/daily-prices?size=100"
        if cursor:
            url += f"&cursor={cursor}"
        try:
            res = session.get(url, headers=STOCK_API_HEADERS, timeout=12)
            if res.status_code != 200:
                break
            data = res.json()
            items = data.get("items") if isinstance(data, dict) else None
            if not items:
                break
            for item in items:
                dt = _parse_kr_date(item.get("tradingDateKst"))
                close_v = _to_float(item.get("closingPrice"))
                val_raw = _to_float(item.get("tradingValue"), default=np.nan)
                if dt is None or np.isnan(val_raw) or val_raw <= 0:
                    continue
                records.append(
                    {
                        "Date": pd.Timestamp(dt),
                        "close_day": close_v,
                        "val_tril": val_raw / 1e12,
                    }
                )
            if not data.get("hasNext") or not data.get("cursor"):
                break
            cursor = data.get("cursor")
        except Exception as e:
            print(f"[경고] 네이버 신규 거래대금({code}) 수집 실패: {e}")
            break

    if records:
        df = pd.DataFrame(records).drop_duplicates(subset=["Date"]).set_index("Date").sort_index()
        df.attrs["source"] = "stock.naver.com/daily-prices"
        return df

    # 2순위 백업: 구형 HTML 파서 (생존 시에만 작동)
    html_records = []
    for page in range(1, min(int(pages), 25) + 1):
        url = f"https://finance.naver.com/sise/sise_index_day.naver?code={code}&page={page}"
        try:
            res = session.get(url, headers=HEADERS, timeout=10)
            if res.status_code != 200:
                if page == 1:
                    print(f"    [로그] 구형 거래대금({code}) HTTP {res.status_code}")
                break
            soup = BeautifulSoup(_decode_naver_html(res), "html.parser")
            rows = soup.select("table.type_1 tr")
            found = 0
            for row in rows:
                cols = [c.get_text(strip=True) for c in row.select("td")]
                if len(cols) >= 6:
                    dt = _parse_kr_date(cols[0])
                    if dt is None:
                        continue
                    close_v = _to_float(cols[1])
                    val_mil = _to_float(cols[5], default=np.nan)
                    if not np.isnan(val_mil) and val_mil > 0:
                        html_records.append(
                            {"Date": pd.Timestamp(dt), "close_day": close_v, "val_tril": val_mil / 1e6}
                        )
                        found += 1
            if found == 0:
                break
        except Exception as e:
            print(f"[경고] 네이버 구형 거래대금({code}) {page}페이지 실패: {e}")
            break

    if not html_records:
        empty_df = pd.DataFrame(columns=["close_day", "val_tril"])
        empty_df.attrs["source"] = "empty"
        return empty_df
    df = pd.DataFrame(html_records).drop_duplicates(subset=["Date"]).set_index("Date").sort_index()
    df.attrs["source"] = "finance.naver.com/sise_index_day"
    return df


def _parse_trend_daily_item(item, market_type):
    """
    stock.naver.com/api/domestic/market/trend/daily 단일 일자 항목 파싱 (억원 단위 반환)
    - KOSPI/KOSDAQ: diffValue 단위 = 원 -> / 1e8 (억원)
    - FUT(코스피200 선물): diffValue는 순매수 계약수이며, buyPrice/sellPrice 단위 = 백만원 -> (buyPrice - sellPrice) / 100.0 (억원)
    - 외국인: 9000 + 9001, 연기금등: 6000 + 7000, 기관계: 1000+2000+3000+3100+4000+5000+6000+7000
    """
    dt = _parse_kr_date(item.get("bizdate"))
    if dt is None:
        return None
    net_amounts = item.get("netAmounts") or []
    if not isinstance(net_amounts, list) or not net_amounts:
        return None

    by_code = {}
    nonzero_count = 0
    for entry in net_amounts:
        code = str(entry.get("investorGubun", "")).strip()
        if not code:
            continue
        if market_type == "FUT":
            bp = _to_float(entry.get("buyPrice"), default=np.nan)
            sp = _to_float(entry.get("sellPrice"), default=np.nan)
            if not np.isnan(bp) and not np.isnan(sp):
                val_eok = (bp - sp) / 100.0  # 백만원 -> 억원
            else:
                dv = _to_float(entry.get("diffValue"), default=0.0)
                val_eok = dv
        else:
            dv = _to_float(entry.get("diffValue"), default=np.nan)
            if np.isnan(dv):
                bp = _to_float(entry.get("buyPrice"), default=np.nan)
                sp = _to_float(entry.get("sellPrice"), default=np.nan)
                dv = (bp - sp) if (not np.isnan(bp) and not np.isnan(sp)) else 0.0
            val_eok = dv / 1e8  # 원 -> 억원

        by_code[code] = by_code.get(code, 0.0) + float(val_eok)
        if abs(val_eok) > 1e-6:
            nonzero_count += 1

    # 장 시작 전/미집계 0원 더미 행은 제외
    if nonzero_count == 0:
        return None

    foreign = sum(by_code.get(c, 0.0) for c in FOREIGN_GUBUN_CODES)
    pension = sum(by_code.get(c, 0.0) for c in PENSION_GUBUN_CODES)
    inst = sum(by_code.get(c, 0.0) for c in INST_GUBUN_CODES)

    return {
        "Date": pd.Timestamp(dt),
        "foreign": round(float(foreign), 2),
        "inst": round(float(inst), 2),
        "pension": round(float(pension), 2),
    }


def fetch_naver_investor_trend(session, sosok="01", pages=16, bizdate=None):
    """
    네이버 증권 투자자별 매매동향 일별 수집 (억원 단위)
    sosok: '01'=KOSPI, '02'=KOSDAQ, '03'=FUT(코스피200 선물)
    1순위: stock.naver.com 신규 JSON API (/api/domestic/market/trend/daily)
    2순위: m.stock.naver.com 모바일 지수 통합 API (KOSPI/KOSDAQ 최신일 백업)
    3순위: 구형 finance.naver.com HTML 파서 (생존 시 백업)
    """
    market_type = SOSOK_TO_MARKET_TYPE.get(str(sosok).upper(), "KOSPI")
    bizdate_str = bizdate or _now_kst().strftime("%Y%m%d")

    records = []
    page_size = 60
    max_pages = max(1, min(int(pages), 20))  # 16*60 = 960거래일 (~3.8년)
    for page_idx in range(max_pages):
        url = (
            f"https://stock.naver.com/api/domestic/market/trend/daily"
            f"?tradeType=KRX&marketType={market_type}&bizdate={bizdate_str}"
            f"&startIdx={page_idx}&pageSize={page_size}"
        )
        try:
            res = session.get(url, headers=STOCK_API_HEADERS, timeout=12)
            if page_idx == 0:
                print(
                    f"    [응답원문] 투자자수급({market_type}, bizdate={bizdate_str}) "
                    f"HTTP {res.status_code} | len={len(res.text)} | snippet={res.text[:180]}"
                )
            if res.status_code != 200:
                break
            data = res.json()
            content = data if isinstance(data, list) else (data.get("content") or [])
            if page_idx == 0 and content:
                c0 = content[0]
                gubuns = [str(x.get("investorGubun")) for x in (c0.get("netAmounts") or [])]
                sample_parsed = _parse_trend_daily_item(c0, market_type)
                print(
                    f"    [파싱구조] 투자자수급({market_type}) row0 bizdate={c0.get('bizdate')} | "
                    f"investorGubun={gubuns} | parsed={sample_parsed}"
                )
            if not content:
                break
            for item in content:
                parsed = _parse_trend_daily_item(item, market_type)
                if parsed is not None:
                    records.append(parsed)
            if isinstance(data, dict) and data.get("last") is True:
                break
            if len(content) < page_size:
                break
        except Exception as e:
            print(f"[경고] 네이버 신규 투자자수급({market_type}) page={page_idx} 실패: {e}")
            break

    if records:
        df = pd.DataFrame(records).drop_duplicates(subset=["Date"]).set_index("Date").sort_index()
        df.attrs["source"] = f"stock.naver.com/trend/daily({market_type})"
        return df

    # 2순위 백업: m.stock.naver.com 모바일 지수 integration (KOSPI/KOSDAQ 최신 1일)
    if market_type in ("KOSPI", "KOSDAQ"):
        try:
            url = f"https://m.stock.naver.com/api/index/{market_type}/integration"
            res = session.get(url, headers=STOCK_API_HEADERS, timeout=10)
            print(f"    [백업응답] 모바일 수급({market_type}) HTTP {res.status_code}")
            if res.status_code == 200:
                deal = (res.json() or {}).get("dealTrendInfo") or {}
                print(f"    [백업원문] 모바일 수급({market_type}) dealTrendInfo={json.dumps(deal, ensure_ascii=False)}")
                dt = _parse_kr_date(deal.get("bizdate"))
                f_val = _to_float(deal.get("foreignValue"), default=np.nan)
                i_val = _to_float(deal.get("institutionalValue"), default=np.nan)
                if dt is not None and not (np.isnan(f_val) and np.isnan(i_val)):
                    f_val = 0.0 if np.isnan(f_val) else f_val
                    i_val = 0.0 if np.isnan(i_val) else i_val
                    if abs(f_val) > 1e-6 or abs(i_val) > 1e-6:
                        df = pd.DataFrame(
                            [{"Date": pd.Timestamp(dt), "foreign": f_val, "inst": i_val, "pension": 0.0}]
                        ).set_index("Date")
                        df.attrs["source"] = f"m.stock.naver.com/integration({market_type})"
                        return df
        except Exception as e:
            print(f"[경고] 네이버 모바일 수급 백업({market_type}) 실패: {e}")

    # 3순위 백업: 구형 finance.naver.com HTML 파서
    legacy_sosok = {"KOSPI": "01", "KOSDAQ": "02", "FUT": "03"}.get(market_type, "01")
    html_records = []
    legacy_headers = dict(HEADERS)
    legacy_headers["Referer"] = "https://finance.naver.com/sise/sise_trans_style.naver"
    for page in range(1, min(int(pages), 15) + 1):
        url = (
            f"https://finance.naver.com/sise/investorDealTrendDay.naver"
            f"?bizdate={bizdate_str}&sosok={legacy_sosok}&page={page}"
        )
        try:
            res = session.get(url, headers=legacy_headers, timeout=10)
            if page == 1:
                print(f"    [백업응답] 구형 투자자수급({market_type}) HTTP {res.status_code}")
            if res.status_code != 200:
                break
            soup = BeautifulSoup(_decode_naver_html(res), "html.parser")
            rows = soup.select("table.type_1 tr")
            found = 0
            for row in rows:
                cols = [c.get_text(strip=True) for c in row.select("td")]
                if len(cols) >= 4:
                    dt = _parse_kr_date(cols[0])
                    if dt is None:
                        continue
                    if found == 0 and page == 1:
                        print(f"    [백업테이블] 구형 수급({market_type}) cols={cols[:10]}")
                    f_val = _to_float(cols[2], default=np.nan)
                    i_val = _to_float(cols[3], default=np.nan)
                    p_val = _to_float(cols[9], default=0.0) if len(cols) >= 10 else 0.0
                    if np.isnan(f_val) and np.isnan(i_val):
                        continue
                    f_val = 0.0 if np.isnan(f_val) else f_val
                    i_val = 0.0 if np.isnan(i_val) else i_val
                    if abs(f_val) <= 1e-6 and abs(i_val) <= 1e-6 and abs(p_val) <= 1e-6:
                        continue
                    html_records.append(
                        {"Date": pd.Timestamp(dt), "foreign": f_val, "inst": i_val, "pension": p_val}
                    )
                    found += 1
            if found == 0:
                break
        except Exception as e:
            print(f"[경고] 네이버 구형 투자자수급({market_type}) {page}페이지 실패: {e}")
            break

    if not html_records:
        empty_df = pd.DataFrame(columns=["foreign", "inst", "pension"])
        empty_df.attrs["source"] = "empty"
        return empty_df
    df = pd.DataFrame(html_records).drop_duplicates(subset=["Date"]).set_index("Date").sort_index()
    df.attrs["source"] = f"finance.naver.com/legacy({market_type})"
    return df


def fetch_liquidity_data(session, pages=16):
    """
    네이버 증권 증시자금동향(고객예탁금 및 신용잔고, 억원 단위) 수집
    1순위: stock.naver.com 신규 JSON API (/api/domestic/market/trendDeposit)
    2순위: stock.naver.com 차트 JSON API (/api/domestic/market/trendDeposit/chart)
    3순위: 구형 finance.naver.com HTML 파서
    """
    records = []
    page_size = 60
    max_pages = max(1, min(int(pages), 20))
    for page_idx in range(max_pages):
        url = (
            f"https://stock.naver.com/api/domestic/market/trendDeposit"
            f"?startIdx={page_idx}&pageSize={page_size}"
        )
        try:
            res = session.get(url, headers=STOCK_API_HEADERS, timeout=12)
            if page_idx == 0:
                print(
                    f"    [응답원문] 증시자금(trendDeposit) HTTP {res.status_code} | "
                    f"len={len(res.text)} | snippet={res.text[:180]}"
                )
            if res.status_code != 200:
                break
            data = res.json()
            content = data if isinstance(data, list) else (data.get("content") or [])
            if page_idx == 0 and content:
                c0 = content[0]
                print(
                    f"    [파싱구조] 증시자금 row0 keys={list(c0.keys())[:8]} | "
                    f"bizdate={c0.get('bizdate')}, customerDeposit={c0.get('customerDeposit')}억, "
                    f"creditLoan={c0.get('creditLoan')}억"
                )
            if not content:
                break
            for item in content:
                dt = _parse_kr_date(item.get("bizdate"))
                deposit = _to_float(item.get("customerDeposit"), default=np.nan)
                credit = _to_float(item.get("creditLoan"), default=np.nan)
                if dt is None or np.isnan(deposit) or deposit <= 0:
                    continue
                if not np.isnan(credit) and credit <= 0:
                    credit = np.nan
                records.append({"Date": pd.Timestamp(dt), "deposit": deposit, "credit": credit})
            if isinstance(data, dict) and data.get("last") is True:
                break
            if len(content) < page_size:
                break
        except Exception as e:
            print(f"[경고] 네이버 신규 예탁금/신용 page={page_idx} 수집 실패: {e}")
            break

    if records:
        df = pd.DataFrame(records).drop_duplicates(subset=["Date"]).set_index("Date").sort_index()
        df.attrs["source"] = "stock.naver.com/trendDeposit"
        return df

    # 2순위 백업: 차트 API (최근 40영업일)
    try:
        end_s = _now_kst().strftime("%Y%m%d")
        start_s = (_now_kst() - timedelta(days=120)).strftime("%Y%m%d")
        url = (
            f"https://stock.naver.com/api/domestic/market/trendDeposit/chart"
            f"?startDate={start_s}&endDate={end_s}"
        )
        res = session.get(url, headers=STOCK_API_HEADERS, timeout=12)
        print(f"    [백업응답] 증시자금(chart) HTTP {res.status_code} | snippet={res.text[:160]}")
        if res.status_code == 200:
            arr = res.json()
            if isinstance(arr, list):
                for item in arr:
                    dt = _parse_kr_date(item.get("bizdate"))
                    deposit = _to_float(item.get("customerDeposit"), default=np.nan)
                    credit = _to_float(item.get("creditLoan"), default=np.nan)
                    if dt is not None and not np.isnan(deposit) and deposit > 0:
                        records.append({"Date": pd.Timestamp(dt), "deposit": deposit, "credit": credit})
        if records:
            df = pd.DataFrame(records).drop_duplicates(subset=["Date"]).set_index("Date").sort_index()
            df.attrs["source"] = "stock.naver.com/trendDeposit/chart"
            return df
    except Exception as e:
        print(f"[경고] 네이버 예탁금 차트 API 백업 실패: {e}")

    # 3순위 백업: 구형 HTML 테이블 파서
    html_records = []
    for page in range(1, min(int(pages), 15) + 1):
        url = f"https://finance.naver.com/sise/sise_deposit.naver?&page={page}"
        try:
            res = session.get(url, headers=HEADERS, timeout=10)
            if page == 1:
                print(f"    [백업응답] 구형 예탁금 HTTP {res.status_code}")
            if res.status_code != 200:
                break
            soup = BeautifulSoup(_decode_naver_html(res), "html.parser")
            rows = soup.select("table.type_1 tr") or soup.select("table tbody tr")
            found = 0
            for row in rows:
                cols = [c.get_text(strip=True) for c in row.select("td")]
                if len(cols) >= 4:
                    dt = _parse_kr_date(cols[0])
                    if dt is None:
                        continue
                    if found == 0 and page == 1:
                        print(f"    [백업테이블] 구형 예탁금 cols={cols[:6]}")
                    deposit = _to_float(cols[1], default=np.nan)
                    credit = _to_float(cols[3], default=np.nan)
                    if not np.isnan(deposit) and deposit > 0:
                        html_records.append({"Date": pd.Timestamp(dt), "deposit": deposit, "credit": credit})
                        found += 1
            if found == 0:
                break
        except Exception as e:
            print(f"[경고] 네이버 구형 예탁금 {page}페이지 수집 실패: {e}")
            break

    if not html_records:
        empty_df = pd.DataFrame(columns=["deposit", "credit"])
        empty_df.attrs["source"] = "empty"
        return empty_df
    df = pd.DataFrame(html_records).drop_duplicates(subset=["Date"]).set_index("Date").sort_index()
    df.attrs["source"] = "finance.naver.com/legacy"
    return df


def fetch_kospi_market_valuation(session):
    """네이버 금융에서 코스피 최신 PER / PBR / 배당수익률 수집"""
    per_v, pbr_v, div_v = 11.2, 0.96, 2.15
    try:
        url = "https://m.stock.naver.com/api/index/KOSPI/integration"
        res = session.get(url, headers=STOCK_API_HEADERS, timeout=10)
        if res.status_code == 200:
            j = res.json()
            infos = j.get("totalInfos", [])
            for item in infos:
                k = str(item.get("code", "")).lower()
                v = _to_float(item.get("value"))
                if np.isnan(v) or v <= 0:
                    continue
                if k == "per":
                    per_v = v
                elif k == "pbr":
                    pbr_v = v
                elif "div" in k:
                    div_v = v
    except Exception:
        pass
    return per_v, pbr_v, div_v


def fetch_macro_data(session, start_str, end_str):
    """Yahoo Finance(+네이버 환율 백업)에서 원/달러 환율, 미국채 10년물 금리, S&P500, 코스피/코스닥 백업 수집"""
    tickers = {
        "usdkrw": "KRW=X",
        "us10y": "^TNX",
        "sp500": "^GSPC",
        "yf_kospi": "^KS11",
        "yf_kosdaq": "^KQ11",
    }
    macro_df = pd.DataFrame()
    for name, ticker in tickers.items():
        try:
            data = yf.download(ticker, start=start_str, end=end_str, progress=False)
            if data is not None and not data.empty and "Close" in data:
                close_col = data["Close"]
                if isinstance(close_col, pd.DataFrame):
                    close_col = close_col.iloc[:, 0]
                close_col.index = pd.to_datetime(close_col.index).tz_localize(None)
                macro_df[name] = close_col
        except Exception as e:
            print(f"[경고] 매크로({name}) 수집 실패: {e}")

    # 원/달러 환율 네이버 백업
    if "usdkrw" not in macro_df.columns or macro_df["usdkrw"].dropna().empty:
        try:
            u = "https://api.stock.naver.com/marketindex/exchange/FX_USDKRW/prices?page=1&pageSize=60"
            r = session.get(u, headers=STOCK_API_HEADERS, timeout=10)
            if r.status_code == 200:
                recs = [
                    {"Date": pd.to_datetime(x["localTradedAt"]), "usdkrw": _to_float(x["closePrice"])}
                    for x in r.json()
                    if x.get("localTradedAt")
                ]
                if recs:
                    fx_df = pd.DataFrame(recs).drop_duplicates("Date").set_index("Date").sort_index()
                    macro_df = macro_df.join(fx_df, how="outer")
        except Exception:
            pass

    return macro_df.ffill()


def _load_previous_history_backup(backup_csv_path="data/history_features.csv"):
    """직전 실행에서 저장된 유효 시계열 백업 로드 (외부 파싱 장애 시 전체 0값 붕괴 방지)"""
    if not backup_csv_path or not os.path.exists(backup_csv_path):
        return pd.DataFrame()
    try:
        prev = pd.read_csv(backup_csv_path, encoding="utf-8-sig")
        if "Date" not in prev.columns:
            return pd.DataFrame()
        prev["Date"] = pd.to_datetime(prev["Date"], errors="coerce")
        prev = prev.dropna(subset=["Date"]).drop_duplicates(subset=["Date"]).set_index("Date").sort_index()
        return prev
    except Exception:
        return pd.DataFrame()


def _align_flow_series(index, live_df, col_name, backup_df=None, backup_col=None):
    """
    투자자 수급 시계열을 거래일 인덱스에 정렬.
    - live_df에서 수집된 유효 날짜를 우선 반영
    - 누락된 최근 거래일(장마감 직후 미집계 등)은 무작정 0.0으로 덮어쓰지 않고 직전 유효 거래일(ffill, 최대 5일)로 보완
    - live_df 전체가 비었을 때는 이전 history_features.csv의 유효(비영) 시계열을 폴백 활용
    """
    s = pd.Series(np.nan, index=index, dtype=float)
    used_source = "empty"

    if live_df is not None and not live_df.empty and col_name in live_df.columns:
        live_s = pd.to_numeric(live_df[col_name], errors="coerce").reindex(index)
        if live_s.notna().sum() > 0:
            s = live_s
            used_source = live_df.attrs.get("source", "live")

    if backup_df is not None and not backup_df.empty and backup_col and backup_col in backup_df.columns:
        b_s = pd.to_numeric(backup_df[backup_col], errors="coerce").reindex(index)
        core_cols = [c for c in ["kp_foreign", "kp_inst", "kd_foreign", "fut_foreign"] if c in backup_df.columns]
        if core_cols:
            b_core = backup_df[core_cols].apply(pd.to_numeric, errors="coerce").reindex(index)
            all_zero_backup_row = (b_core.fillna(0.0).abs() <= 1e-6).all(axis=1)
            b_s = b_s.mask(all_zero_backup_row, np.nan)
        if (b_s.fillna(0.0).abs() > 1e-6).sum() > 0:
            if s.notna().sum() == 0:
                used_source = "backup_csv"
            s = s.fillna(b_s)

    latest_filled_by_ffill = bool(len(s) > 0 and pd.isna(s.iloc[-1]))
    s = s.ffill(limit=5)
    return s.fillna(0.0), used_source, latest_filled_by_ffill


def _guard_all_zero_recent_flows(df):
    """
    당일(최신 행) 4대 핵심 수급(kp_foreign, kp_inst, kd_foreign, fut_foreign)이 모두 0.0인데
    직전 5거래일 내 유효한 비영 수급이 존재하는 경우, 최신 행이 미집계 더미로 덮어쓰인 것으로 간주해 직전 유효일 값으로 보완.
    """
    flow_cols = ["kp_foreign", "kp_inst", "kp_pension", "kd_foreign", "kd_inst", "fut_foreign"]
    core_cols = ["kp_foreign", "kp_inst", "kd_foreign", "fut_foreign"]
    if len(df) < 2 or not all(c in df.columns for c in core_cols):
        return False

    latest_zero = all(abs(float(df[c].iloc[-1])) <= 1e-6 for c in core_cols)
    if not latest_zero:
        return False

    for lookback in range(2, min(7, len(df) + 1)):
        if any(abs(float(df[c].iloc[-lookback])) > 1e-6 for c in core_cols):
            for c in flow_cols:
                if c in df.columns:
                    df.iloc[-1, df.columns.get_loc(c)] = df[c].iloc[-lookback]
            return True
    return False


def fetch_krx_flow_data(days=1250, backup_csv_path="data/history_features.csv", target_date=None):
    """
    [v2.11 무인증 통합 수집기 — stock.naver.com 신규 JSON API + KST 최신 장마감 거래일 자동 판별 + 다중 폴백]
    """
    session = requests.Session()
    raw_mode = (
        str(target_date).strip()
        if target_date is not None
        else os.environ.get("TARGET_TRADE_DATE", DEFAULT_TARGET_TRADE_DATE).strip()
    )
    target_ts = resolve_target_trade_date(target_date)
    end_dt = target_ts.to_pydatetime() if target_ts is not None else _now_kst().replace(tzinfo=None)
    start_dt = end_dt - timedelta(days=days)
    bizdate_str = end_dt.strftime("%Y%m%d")

    now_kst = _now_kst()
    mode_label = "자동(KST 장마감 기준)" if (not raw_mode or raw_mode.lower() == "auto") else f"수동 지정({raw_mode})"
    print(
        f"  · [기준일 판별] 모드={mode_label} | 현재 {now_kst.strftime('%Y-%m-%d %H:%M KST')} "
        f"→ 유효 장마감 상한일 {target_ts.strftime('%Y-%m-%d')} (bizdate={bizdate_str})"
    )

    backup_df = _load_previous_history_backup(backup_csv_path)
    stats = {
        "target_trade_date": target_ts.strftime("%Y-%m-%d"),
        "target_mode": mode_label,
    }

    print("  · 네이버/야후 지수 및 글로벌 매크로 수집...")
    kp_api = fetch_naver_index_prices(session, "KOSPI", pages=15, page_size=60)
    kd_api = fetch_naver_index_prices(session, "KOSDAQ", pages=15, page_size=60)
    macro_df = fetch_macro_data(
        session,
        start_dt.strftime("%Y-%m-%d"),
        (end_dt + timedelta(days=1)).strftime("%Y-%m-%d"),
    )

    if target_ts is not None:
        if not kp_api.empty:
            kp_api = kp_api[kp_api.index <= target_ts]
        if not kd_api.empty:
            kd_api = kd_api[kd_api.index <= target_ts]
        if not macro_df.empty:
            macro_df = macro_df[macro_df.index <= target_ts]

    stats["kospi_index"] = {
        "rows": int(len(kp_api)),
        "source": kp_api.attrs.get("source", "empty"),
        "latest": kp_api.index[-1].strftime("%Y-%m-%d") if not kp_api.empty else None,
    }
    stats["kosdaq_index"] = {
        "rows": int(len(kd_api)),
        "source": kd_api.attrs.get("source", "empty"),
        "latest": kd_api.index[-1].strftime("%Y-%m-%d") if not kd_api.empty else None,
    }

    # 지수 기본 타임라인 구축 (네이버 우선, 야후 백업)
    if not kp_api.empty:
        df = pd.DataFrame(index=kp_api.index)
        df["kospi_close"] = kp_api["close"]
        df["kp_vol"] = kp_api["volume"]
    elif "yf_kospi" in macro_df.columns and not macro_df["yf_kospi"].dropna().empty:
        df = pd.DataFrame(index=macro_df["yf_kospi"].dropna().index)
        df["kospi_close"] = macro_df["yf_kospi"].dropna()
        df["kp_vol"] = np.nan
        stats["kospi_index"]["source"] = "yfinance(^KS11)"
    else:
        raise RuntimeError("코스피 지수 데이터를 수집하지 못했습니다.")

    df.index.name = "Date"
    df = df[df.index >= pd.to_datetime(start_dt.strftime("%Y-%m-%d"))]
    if target_ts is not None:
        df = df[df.index <= target_ts]

    if not kd_api.empty:
        df["kosdaq_close"] = kd_api["close"].reindex(df.index).ffill().bfill()
    elif "yf_kosdaq" in macro_df.columns:
        df["kosdaq_close"] = macro_df["yf_kosdaq"].reindex(df.index).ffill().bfill()
        stats["kosdaq_index"]["source"] = "yfinance(^KQ11)"
    else:
        df["kosdaq_close"] = 700.0

    print("  · 네이버 일별 거래대금(코스피+코스닥) 수집...")
    if not kp_api.empty and "val_tril" in kp_api.columns and kp_api["val_tril"].dropna().shape[0] >= 10:
        kp_val = kp_api[["val_tril"]].dropna()
        kp_val.attrs["source"] = kp_api.attrs.get("source", "stock.naver.com/daily-prices")
    else:
        kp_val = fetch_naver_index_trading_value(session, "KOSPI", pages=12)

    if not kd_api.empty and "val_tril" in kd_api.columns and kd_api["val_tril"].dropna().shape[0] >= 10:
        kd_val = kd_api[["val_tril"]].dropna()
        kd_val.attrs["source"] = kd_api.attrs.get("source", "stock.naver.com/daily-prices")
    else:
        kd_val = fetch_naver_index_trading_value(session, "KOSDAQ", pages=12)

    if target_ts is not None:
        if not kp_val.empty:
            kp_val = kp_val[kp_val.index <= target_ts]
        if not kd_val.empty:
            kd_val = kd_val[kd_val.index <= target_ts]

    stats["trading_value"] = {
        "kospi_rows": int(len(kp_val)),
        "kosdaq_rows": int(len(kd_val)),
        "source": kp_val.attrs.get("source", "empty"),
        "latest": kp_val.index[-1].strftime("%Y-%m-%d") if not kp_val.empty else None,
    }

    val_df = pd.DataFrame(index=df.index)
    val_df["kp_val"] = kp_val["val_tril"].reindex(df.index) if not kp_val.empty else np.nan
    val_df["kd_val"] = kd_val["val_tril"].reindex(df.index) if not kd_val.empty else np.nan
    val_df["total_val_tril"] = val_df["kp_val"].fillna(0) + val_df["kd_val"].fillna(0)
    val_df.loc[val_df["kp_val"].isna() & val_df["kd_val"].isna(), "total_val_tril"] = np.nan
    val_df.loc[val_df["total_val_tril"] <= 0, "total_val_tril"] = np.nan

    if not backup_df.empty and "total_val_tril" in backup_df.columns:
        b_val = pd.to_numeric(backup_df["total_val_tril"], errors="coerce").reindex(df.index)
        if b_val.dropna().nunique() > 1:
            val_df["total_val_tril"] = val_df["total_val_tril"].fillna(b_val)

    valid_v = val_df["total_val_tril"].dropna()
    if len(valid_v) >= 5 and "kp_vol" in df.columns and df["kp_vol"].notna().sum() > 20:
        denom = df.loc[valid_v.index, "kp_vol"].replace(0, np.nan) * df.loc[valid_v.index, "kospi_close"]
        ratio = (valid_v / denom).median()
        if pd.notna(ratio) and ratio > 0:
            est_val = df["kp_vol"] * df["kospi_close"] * ratio
            val_df["total_val_tril"] = val_df["total_val_tril"].fillna(est_val)
    df["total_val_tril"] = val_df["total_val_tril"].ffill().bfill().fillna(18.0)

    print("  · 네이버 일별 투자자 수급(코스피·코스닥·선물 외국인/기관/연기금) 수집...")
    kp_inv = fetch_naver_investor_trend(session, sosok="01", pages=16, bizdate=bizdate_str)
    kd_inv = fetch_naver_investor_trend(session, sosok="02", pages=16, bizdate=bizdate_str)
    fut_inv = fetch_naver_investor_trend(session, sosok="03", pages=16, bizdate=bizdate_str)

    if target_ts is not None:
        if not kp_inv.empty:
            kp_inv = kp_inv[kp_inv.index <= target_ts]
        if not kd_inv.empty:
            kd_inv = kd_inv[kd_inv.index <= target_ts]
        if not fut_inv.empty:
            fut_inv = fut_inv[fut_inv.index <= target_ts]

    df["kp_foreign"], kp_src, kp_ffill = _align_flow_series(df.index, kp_inv, "foreign", backup_df, "kp_foreign")
    df["kp_inst"], _, _ = _align_flow_series(df.index, kp_inv, "inst", backup_df, "kp_inst")
    df["kp_pension"], _, _ = _align_flow_series(df.index, kp_inv, "pension", backup_df, "kp_pension")
    df["kd_foreign"], kd_src, kd_ffill = _align_flow_series(df.index, kd_inv, "foreign", backup_df, "kd_foreign")
    df["kd_inst"], _, _ = _align_flow_series(df.index, kd_inv, "inst", backup_df, "kd_inst")
    df["fut_foreign"], fut_src, fut_ffill = _align_flow_series(df.index, fut_inv, "foreign", backup_df, "fut_foreign")

    carried_latest_flow = _guard_all_zero_recent_flows(df) or kp_ffill or kd_ffill or fut_ffill

    stats["investor_trend"] = {
        "kospi_rows": int(len(kp_inv)),
        "kospi_source": kp_src,
        "kospi_latest": kp_inv.index[-1].strftime("%Y-%m-%d") if not kp_inv.empty else None,
        "kosdaq_rows": int(len(kd_inv)),
        "kosdaq_source": kd_src,
        "kosdaq_latest": kd_inv.index[-1].strftime("%Y-%m-%d") if not kd_inv.empty else None,
        "futures_rows": int(len(fut_inv)),
        "futures_source": fut_src,
        "futures_latest": fut_inv.index[-1].strftime("%Y-%m-%d") if not fut_inv.empty else None,
        "carried_latest_flow": carried_latest_flow,
    }

    print("  · 네이버 증시자금(고객예탁금/신용잔고) 및 시장 밸류에이션 수집...")
    liq_df = fetch_liquidity_data(session, pages=16)
    if target_ts is not None and not liq_df.empty:
        liq_df = liq_df[liq_df.index <= target_ts]
    cur_per, cur_pbr, cur_div = fetch_kospi_market_valuation(session)

    stats["liquidity"] = {
        "rows": int(len(liq_df)),
        "source": liq_df.attrs.get("source", "empty"),
        "latest": liq_df.index[-1].strftime("%Y-%m-%d") if not liq_df.empty else None,
    }

    latest_close = float(df["kospi_close"].iloc[-1])
    df["kp_per"] = (cur_per * (df["kospi_close"] / latest_close)).clip(6.0, 22.0)
    df["kp_pbr"] = (cur_pbr * (df["kospi_close"] / latest_close)).clip(0.65, 1.55)
    df["kp_div"] = (cur_div * (latest_close / df["kospi_close"])).clip(1.0, 4.0)

    if not liq_df.empty:
        combined_idx = df.index.union(liq_df.index).sort_values()
        liq_aligned = liq_df[["deposit", "credit"]].reindex(combined_idx).ffill().reindex(df.index)
        df["deposit"] = liq_aligned["deposit"]
        df["credit"] = liq_aligned["credit"]
    else:
        df["deposit"] = np.nan
        df["credit"] = np.nan

    if not backup_df.empty:
        for col, default_const in [("deposit", 550000.0), ("credit", 180000.0)]:
            if col in backup_df.columns and df[col].dropna().empty:
                b_col = pd.to_numeric(backup_df[col], errors="coerce").reindex(df.index)
                if (b_col.dropna() != default_const).sum() > 0:
                    df[col] = b_col
                    stats["liquidity"]["source"] = "backup_csv"

    macro_cols = [c for c in ["usdkrw", "us10y", "sp500"] if c in macro_df.columns]
    if macro_cols:
        df = df.join(macro_df[macro_cols], how="left")
    for col in ["deposit", "credit", "usdkrw", "us10y", "sp500"]:
        if col not in df.columns:
            df[col] = np.nan

    df[["deposit", "credit", "usdkrw", "us10y", "sp500"]] = df[
        ["deposit", "credit", "usdkrw", "us10y", "sp500"]
    ].ffill().bfill()

    df["deposit"] = df["deposit"].fillna(550000.0)
    df["credit"] = df["credit"].fillna(180000.0)
    df["usdkrw"] = df["usdkrw"].fillna(1350.0)
    df["us10y"] = df["us10y"].fillna(4.2)
    df["sp500"] = df["sp500"].fillna(5500.0)

    stats["macro"] = {
        "usdkrw_valid": int(macro_df["usdkrw"].notna().sum()) if "usdkrw" in macro_df.columns else 0,
        "us10y_valid": int(macro_df["us10y"].notna().sum()) if "us10y" in macro_df.columns else 0,
        "sp500_valid": int(macro_df["sp500"].notna().sum()) if "sp500" in macro_df.columns else 0,
    }
    stats["timeline_rows"] = int(len(df))
    stats["latest_trade_date"] = df.index[-1].strftime("%Y-%m-%d")
    df.attrs["collection_stats"] = stats

    return df


def build_features(df):
    """시계열 파생 변수 생성 (수급 + 유동성 + 매크로 + 밸류에이션 피처)"""
    f = df.copy()
    if "collection_stats" in getattr(df, "attrs", {}):
        f.attrs["collection_stats"] = df.attrs["collection_stats"]

    f["kospi_pct"] = f["kospi_close"].pct_change() * 100
    f["kosdaq_pct"] = f["kosdaq_close"].pct_change() * 100

    f["spot_foreign_total"] = f["kp_foreign"] + f["kd_foreign"]
    f["f_spot_5d"] = f["kp_foreign"].rolling(5).sum()
    f["f_spot_20d"] = f["kp_foreign"].rolling(20).sum()
    f["f_spot_60d"] = f["kp_foreign"].rolling(60).sum()
    f["f_fut_5d"] = f["fut_foreign"].rolling(5).sum()
    f["f_fut_20d"] = f["fut_foreign"].rolling(20).sum()

    f["inst_5d"] = f["kp_inst"].rolling(5).sum()
    f["pension_20d"] = f["kp_pension"].rolling(20).sum()

    f["val_ma5"] = f["total_val_tril"].rolling(5).mean()
    f["val_ma20"] = f["total_val_tril"].rolling(20).mean()
    f["val_ma60"] = f["total_val_tril"].rolling(60).mean()
    f["val_ratio_20_60"] = f["val_ma20"] / f["val_ma60"].replace(0, np.nan)

    f["deposit_5d_diff"] = f["deposit"].diff(5)
    f["deposit_20d_diff"] = f["deposit"].diff(20)
    f["credit_ratio"] = (f["credit"] / f["deposit"].replace(0, np.nan)) * 100

    f["kp_ma20"] = f["kospi_close"].rolling(20).mean()
    f["kp_ma60"] = f["kospi_close"].rolling(60).mean()
    f["kp_disp20"] = (f["kospi_close"] / f["kp_ma20"] - 1) * 100
    f["kp_disp60"] = (f["kospi_close"] / f["kp_ma60"] - 1) * 100

    f["usdkrw_5d_chg"] = f["usdkrw"].diff(5)
    f["us10y_20d_chg"] = f["us10y"].diff(20)
    f["sp500_20d_ret"] = f["sp500"].pct_change(20) * 100

    safe_per = f["kp_per"].replace(0, np.nan).fillna(11.5)
    f["earnings_yield"] = 100.0 / safe_per
    f["yield_gap"] = f["earnings_yield"] - f["us10y"].fillna(4.2)
    f["pbr_ma60"] = f["kp_pbr"].rolling(60).mean().bfill()
    f["pbr_disp60"] = (f["kp_pbr"] / f["pbr_ma60"].replace(0, np.nan) - 1) * 100

    f["target_ret_20d"] = (f["kospi_close"].shift(-20) / f["kospi_close"] - 1) * 100
    f["target_bull_20d"] = (f["target_ret_20d"] >= 1.5).astype(float)
    f.loc[f["target_ret_20d"].isna(), "target_bull_20d"] = np.nan

    return f


def generate_instructor_briefing(f):
    """일타 강사 스타일 3단 브리핑 + 4대 유동성 점수 채점 (수집 이상 시 0점 붕괴 안전장치 포함)"""
    latest = f.iloc[-1]
    latest_date = f.index[-1].strftime("%Y년 %m월 %d일")

    flow_all_zero = (
        abs(float(latest.get("f_spot_5d", 0.0) or 0.0)) <= 1e-6
        and abs(float(latest.get("f_fut_5d", 0.0) or 0.0)) <= 1e-6
        and abs(float(latest.get("f_spot_20d", 0.0) or 0.0)) <= 1e-6
        and abs(float(latest.get("inst_5d", 0.0) or 0.0)) <= 1e-6
    )
    val_flat_default = (
        abs(float(latest.get("val_ma20", 0.0) or 0.0) - float(latest.get("val_ma60", 0.0) or 0.0)) <= 1e-6
        and abs(float(latest.get("total_val_tril", 0.0) or 0.0) - 18.0) <= 1e-6
    )

    score = 0
    checklist = []

    if flow_all_zero:
        score += 12
        c1 = ("WARN", "외국인 현·선물 일별 수급 집계 대기/보완 중 (잠정 중립 반영)")
    elif latest["f_spot_5d"] > 0 and latest["f_fut_5d"] > 0:
        score += 25
        c1 = ("PASS", f"현물 5일 +{latest['f_spot_5d']:,.0f}억 & 선물 +{latest['f_fut_5d']:,.0f}억 쌍끌이 유입")
    elif latest["f_spot_5d"] > 0 or latest["f_fut_5d"] > 0:
        score += 12
        c1 = ("WARN", f"현물({latest['f_spot_5d']:+,.0f}억)·선물({latest['f_fut_5d']:+,.0f}억) 방향 불일치")
    else:
        c1 = ("FAIL", f"현물({latest['f_spot_5d']:+,.0f}억)·선물({latest['f_fut_5d']:+,.0f}억) 5일 동반 이탈")
    checklist.append({"title": "외국인 현·선물 쌍끌이", "status": c1[0], "detail": c1[1]})

    if val_flat_default:
        score += 12
        c2 = ("WARN", f"거래대금 20일·60일 평균 {latest['val_ma20']:.1f}조 (집계 보완 대기 · 중립 반영)")
    elif latest["val_ma20"] > latest["val_ma60"]:
        score += 25
        c2 = ("PASS", f"20일 평균 {latest['val_ma20']:.1f}조 > 60일 평균 {latest['val_ma60']:.1f}조 (거래 에너지 확장)")
    else:
        c2 = ("FAIL", f"20일 평균 {latest['val_ma20']:.1f}조 < 60일 평균 {latest['val_ma60']:.1f}조 (자금 회전 정체)")
    checklist.append({"title": "시장 거래대금 에너지", "status": c2[0], "detail": c2[1]})

    dep_diff = float(latest["deposit_5d_diff"]) if pd.notna(latest["deposit_5d_diff"]) else 0.0
    cred_rat = float(latest["credit_ratio"]) if pd.notna(latest["credit_ratio"]) else 30.0
    dep_tril = float(latest["deposit"]) / 10000.0 if pd.notna(latest["deposit"]) else 0.0
    liq_flat_default = (
        abs(dep_diff) <= 1e-6
        and abs(float(latest.get("deposit", 0.0) or 0.0) - 550000.0) <= 1e-6
    )
    if liq_flat_default:
        score += 12
        c3 = ("WARN", f"예탁금·신용 공시 보완 대기 중 (잠정 중립 반영 · 신용비율 {cred_rat:.1f}%)")
    elif dep_diff > 0 and cred_rat < 35.0:
        score += 25
        c3 = ("PASS", f"예탁금 {dep_tril:.2f}조 (5일 {dep_diff:+,.0f}억↑), 신용비율 {cred_rat:.1f}% 건전")
    elif dep_diff > 0:
        score += 15
        c3 = ("WARN", f"예탁금 증가세나 신용비율 {cred_rat:.1f}%로 빚투 과열 경계")
    elif dep_tril >= 60.0 and cred_rat < 35.0:
        score += 15
        c3 = ("WARN", f"예탁금 {dep_tril:.2f}조 실탄 견조 (5일 {dep_diff:+,.0f}억), 신용비율 {cred_rat:.1f}% 안정")
    else:
        c3 = ("FAIL", f"예탁금 {dep_tril:.2f}조 (5일 {dep_diff:+,.0f}억), 신용비율 {cred_rat:.1f}%")
    checklist.append({"title": "고객예탁금(실탄) 유입", "status": c3[0], "detail": c3[1]})

    usd_chg = float(latest["usdkrw_5d_chg"]) if pd.notna(latest["usdkrw_5d_chg"]) else 0.0
    if flow_all_zero:
        score += 12 if usd_chg <= 10 else 6
        c4 = ("WARN", f"외국인 중기 수급 집계 보완 중 / 원달러 {latest['usdkrw']:,.1f}원 (5일 {usd_chg:+.1f}원)")
    elif latest["f_spot_20d"] > 0 and usd_chg <= 10:
        score += 25
        c4 = ("PASS", f"외국인 20일 누적 +{latest['f_spot_20d']:,.0f}억 / 원달러 {latest['usdkrw']:,.1f}원 안정")
    elif latest["f_spot_20d"] > 0 or usd_chg <= 0:
        score += 13
        c4 = ("WARN", f"외국인 20일 {latest['f_spot_20d']:+,.0f}억 / 환율 5일 변동 {usd_chg:+.1f}원")
    else:
        c4 = ("FAIL", f"외국인 20일 누적 {latest['f_spot_20d']:+,.0f}억 순매도 / 환율 {usd_chg:+.1f}원")
    checklist.append({"title": "외국인 중기 추세 & 환율", "status": c4[0], "detail": c4[1]})

    kp_f = float(latest["kp_foreign"])
    kd_f = float(latest["kd_foreign"])
    fut_f = float(latest["fut_foreign"])
    if flow_all_zero:
        today_msg = (
            f"오늘({latest_date}) 투자자별 수급 데이터가 일시 지연되어 잠정 중립 기준으로 표시 중입니다. "
            f"원/달러 환율({latest['usdkrw']:,.1f}원)과 고객예탁금({dep_tril:.2f}조) 흐름을 우선 점검하며 다음 정규 집계를 확인하세요."
        )
    elif kp_f > 1500 and fut_f > 1000:
        today_msg = (
            f"오늘({latest_date})은 교과서적인 '스마트머니 진성 유입일'입니다. "
            f"외국인이 코스피 현물({kp_f:+,.0f}억)과 선물({fut_f:+,.0f}억)을 동시에 강하게 매수하며 지수 하단을 잠갔습니다."
        )
    elif kp_f < -3000:
        today_msg = (
            f"오늘({latest_date})은 외국인 투매성 이탈이 강하게 나온 경계일입니다. "
            f"코스피 현물에서만 {kp_f:,.0f}억원 매도가 출회되었고 선물은 {fut_f:+,.0f}억을 기록했습니다. "
            f"떨어지는 칼날을 성급히 잡기보다 외국인 매도 강도가 꺾이는지(최소 2~3일 진정) 확인이 필수입니다."
        )
    elif kp_f > 0 and fut_f < -1000:
        today_msg = (
            f"오늘({latest_date})은 겉과 속이 다른 장세입니다. 현물은 소폭 매수({kp_f:+,.0f}억)했으나 "
            f"선물에서 {fut_f:,.0f}억 매도가 나왔습니다. 헷지성 포지션일 가능성이 높아 추격 매수는 금물입니다."
        )
    elif kp_f < -1000 and fut_f > 1000:
        today_msg = (
            f"오늘({latest_date}) 외국인은 현물을 팔고({kp_f:,.0f}억) 선물을 샀습니다({fut_f:+,.0f}억). "
            f"단기 차익거래나 기술적 반등 노림수 성격이 강해 아직 진짜 추세 전환으로 보기엔 이릅니다."
        )
    else:
        today_msg = (
            f"오늘({latest_date}) 외국인은 코스피 {kp_f:+,.0f}억, 코스닥 {kd_f:+,.0f}억, "
            f"선물 {fut_f:+,.0f}억을 기록했습니다. 메이저 주체들이 방향성을 탐색하며 힘겨루기하는 구간입니다."
        )

    w_spot = float(latest["f_spot_5d"])
    w_fut = float(latest["f_fut_5d"])
    w_inst = float(latest["inst_5d"])
    if flow_all_zero:
        week_msg = (
            f"최근 5거래일 투자자 수급 집계가 보완 대기 중입니다. "
            f"예탁금({dep_tril:.2f}조)과 신용비율({cred_rat:.1f}%) 등 유동성 실탄 지표와 실적 우량주 밸류에이션을 중심으로 보수적으로 관찰하세요."
        )
    elif w_spot > 4000 and w_fut > 3000:
        week_msg = (
            f"이번 주(5거래일 누적) 외국인 현물 {w_spot:+,.0f}억, 선물 {w_fut:+,.0f}억으로 "
            f"대형 자금의 매수 스위치가 완전히 켜졌습니다. 기관({w_inst:+,.0f}억)과 보조를 맞추며 주도 섹터 쏠림이 강화되는 구간입니다."
        )
    elif w_spot < -5000:
        week_msg = (
            f"최근 5거래일 누적 외국인 현물 수급이 {w_spot:,.0f}억원으로 강한 순매도 흐름입니다. "
            f"메이저 자금이 비중을 축소하는 주간이므로, 일시적 반등이 나와도 현금 비중을 지키며 보수적으로 대응해야 합니다."
        )
    else:
        week_msg = (
            f"최근 5거래일 누적 수급은 외국인 현물 {w_spot:+,.0f}억, 기관 {w_inst:+,.0f}억으로 종목별 순환매 장세입니다. "
            f"시장 전체를 사기보다 실적·수급이 확인된 핵심 주도주 위주로 압축하는 전략이 유리합니다."
        )

    if score >= 75:
        phase = "BULL"
        verdict_title = "대세상승장 유동성 유입 구간"
        verdict_msg = (
            f"유동성 종합 {score}점! 증시 대기 실탄(예탁금)과 외국인 현·선물 자금이 동시에 밀려 들어오고 있습니다. "
            f"돈의 힘으로 지수를 끌어올리는 전형적인 상승 국면이므로 주도주 비중을 적극 유지·확대할 구간입니다."
        )
    elif score >= 50:
        phase = "TRANSITION"
        verdict_title = "유동성 탐색 / 변곡점 구간"
        verdict_msg = (
            f"유동성 종합 {score}점. 시장 밖 실탄은 대기 중이나 외국인 수급과 거래대금이 완벽히 맞물리진 않았습니다. "
            f"대세상승장 초입으로 넘어가는지(외국인 현·선물 쌍끌이 전환 여부) 확인하며 분할 대응하세요."
        )
    else:
        phase = "CAUTION"
        verdict_title = "유동성 위축 / 보수적 관망 구간"
        verdict_msg = (
            f"유동성 종합 {score}점. 냉정하게 말해 아직 시장에 대세상승을 이끌 '새 돈'과 외국인 매수세가 안착하지 못했습니다. "
            f"예탁금 유입과 외국인 매도 진정이 확인될 때까지 방망이를 짧게 쥐고 현금을 지키는 것이 승리하는 전략입니다."
        )

    return {
        "score": int(score),
        "phase": phase,
        "verdict_title": verdict_title,
        "verdict_msg": verdict_msg,
        "today_msg": today_msg,
        "week_msg": week_msg,
        "checklist": checklist,
    }
