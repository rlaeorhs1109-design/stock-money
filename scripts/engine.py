import re
import time
import warnings
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import requests
import yfinance as yf
from bs4 import BeautifulSoup

warnings.filterwarnings("ignore")

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
    ),
    "Referer": "https://finance.naver.com/",
}


def _to_float(val, default=np.nan):
    if val is None:
        return default
    s = str(val).strip().replace(",", "").replace("%", "").replace("배", "").replace("원", "").replace("억", "")
    s = re.sub(r"[^0-9.\-+]", "", s)
    if s in ("", "-", "+", ".", "-.", "+."):
        return default
    try:
        return float(s)
    except Exception:
        return default


def fetch_naver_index_prices(session, code="KOSPI", pages=15, page_size=60):
    """네이버 모바일 증권 JSON API에서 지수 일봉 시계열 수집 (로그인/KRX 차단 무관)"""
    records = []
    for page in range(1, pages + 1):
        url = f"https://m.stock.naver.com/api/index/{code}/price?pageSize={page_size}&page={page}"
        try:
            res = session.get(url, headers=HEADERS, timeout=10)
            if res.status_code != 200:
                break
            data = res.json()
            if not isinstance(data, list) or not data:
                break
            for item in data:
                dt_str = item.get("localTradedAt")
                close_v = _to_float(item.get("closePrice"))
                if not dt_str or np.isnan(close_v):
                    continue
                vol_v = _to_float(item.get("accumulatedTradingVolume"), default=np.nan)
                val_v = _to_float(item.get("accumulatedTradingValue"), default=np.nan)
                records.append(
                    {
                        "Date": pd.to_datetime(dt_str),
                        "close": close_v,
                        "volume": vol_v,
                        "value_raw": val_v,
                    }
                )
        except Exception as e:
            print(f"[경고] 네이버 지수({code}) {page}페이지 수집 실패: {e}")
            break

    if not records:
        return pd.DataFrame(columns=["close", "volume", "value_raw"])
    df = pd.DataFrame(records).drop_duplicates(subset=["Date"]).set_index("Date").sort_index()
    return df


def fetch_naver_index_trading_value(session, code="KOSPI", pages=25):
    """네이버 금융 일별 시세에서 정확한 거래대금(백만원 -> 조원) 수집"""
    records = []
    for page in range(1, pages + 1):
        url = f"https://finance.naver.com/sise/sise_index_day.naver?code={code}&page={page}"
        try:
            res = session.get(url, headers=HEADERS, timeout=10)
            if res.status_code != 200:
                break
            soup = BeautifulSoup(res.text, "html.parser")
            rows = soup.select("table.type_1 tr")
            found = 0
            for row in rows:
                cols = [c.get_text(strip=True) for c in row.select("td")]
                if len(cols) >= 6 and re.match(r"\d{4}\.\d{2}\.\d{2}", cols[0]):
                    dt = datetime.strptime(cols[0], "%Y.%m.%d")
                    close_v = _to_float(cols[1])
                    # cols[5] = 거래대금(백만원) -> 1,000,000 백만원 = 1조원
                    val_tril = _to_float(cols[5], default=0.0) / 1e6
                    records.append({"Date": dt, "close_day": close_v, "val_tril": val_tril})
                    found += 1
            if found == 0:
                break
        except Exception as e:
            print(f"[경고] 네이버 거래대금({code}) {page}페이지 실패: {e}")
            break

    if not records:
        return pd.DataFrame(columns=["close_day", "val_tril"])
    return pd.DataFrame(records).drop_duplicates(subset=["Date"]).set_index("Date").sort_index()


def fetch_naver_investor_trend(session, sosok="01", pages=45):
    """
    네이버 금융 투자자별 매매동향 일별 수집 (bizdate 필수 파라미터 포함, 억원 단위)
    sosok: '01'=코스피, '02'=코스닥, '03'=선물(코스피200)
    컬럼: [날짜, 개인, 외국인, 기관계, 금융투자, 보험, 투신, 은행, 기타금융, 연기금등, 기타법인]
    """
    bizdate = datetime.now().strftime("%Y%m%d")
    records = []
    headers = dict(HEADERS)
    headers["Referer"] = "https://finance.naver.com/sise/sise_trans_style.naver"

    for page in range(1, pages + 1):
        url = (
            f"https://finance.naver.com/sise/investorDealTrendDay.naver"
            f"?bizdate={bizdate}&sosok={sosok}&page={page}"
        )
        try:
            res = session.get(url, headers=headers, timeout=10)
            if res.status_code != 200:
                break
            soup = BeautifulSoup(res.text, "html.parser")
            rows = soup.select("table.type_1 tr")
            found = 0
            for row in rows:
                cols = [c.get_text(strip=True) for c in row.select("td")]
                if len(cols) >= 4 and re.match(r"\d{2}\.\d{2}\.\d{2}", cols[0]):
                    dt = datetime.strptime("20" + cols[0], "%Y.%m.%d")
                    foreign = _to_float(cols[2], default=0.0)
                    inst = _to_float(cols[3], default=0.0)
                    pension = _to_float(cols[9], default=0.0) if len(cols) >= 10 else 0.0
                    records.append(
                        {
                            "Date": dt,
                            "foreign": foreign,
                            "inst": inst,
                            "pension": pension,
                        }
                    )
                    found += 1
            if found == 0:
                break
        except Exception as e:
            print(f"[경고] 네이버 투자자수급(sosok={sosok}) {page}페이지 실패: {e}")
            break

    if not records:
        return pd.DataFrame(columns=["foreign", "inst", "pension"])
    return pd.DataFrame(records).drop_duplicates(subset=["Date"]).set_index("Date").sort_index()


def fetch_liquidity_data(session, pages=20):
    """네이버 금융 증시자금동향에서 고객예탁금 및 신용잔고 추이 수집 (억원)"""
    records = []
    for page in range(1, pages + 1):
        url = f"https://finance.naver.com/sise/sise_deposit.naver?&page={page}"
        try:
            res = session.get(url, headers=HEADERS, timeout=10)
            if res.status_code != 200:
                break
            soup = BeautifulSoup(res.text, "html.parser")
            rows = soup.select("table.type_1 tr")
            found = 0
            for row in rows:
                cols = [c.get_text(strip=True) for c in row.select("td")]
                if len(cols) >= 5 and re.match(r"\d{2}\.\d{2}\.\d{2}", cols[0]):
                    date_dt = datetime.strptime("20" + cols[0], "%Y.%m.%d")
                    deposit = _to_float(cols[1], default=np.nan)
                    credit = _to_float(cols[3], default=np.nan)
                    if not np.isnan(deposit):
                        records.append({"Date": date_dt, "deposit": deposit, "credit": credit})
                        found += 1
            if found == 0:
                break
        except Exception as e:
            print(f"[경고] 예탁금 {page}페이지 수집 실패: {e}")
            break

    if not records:
        return pd.DataFrame(columns=["deposit", "credit"])
    return pd.DataFrame(records).drop_duplicates(subset=["Date"]).set_index("Date").sort_index()


def fetch_kospi_market_valuation(session):
    """네이버 금융에서 코스피 최신 PER / PBR / 배당수익률 수집"""
    per_v, pbr_v, div_v = 11.2, 0.96, 2.15
    try:
        url = "https://m.stock.naver.com/api/index/KOSPI/integration"
        res = session.get(url, headers=HEADERS, timeout=10)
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
            r = session.get(u, headers=HEADERS, timeout=10)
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


def fetch_krx_flow_data(days=1250):
    """
    [v2.2 무인증 통합 수집기 — pykrx 완전 제거]
    KRX 로그인 정책/해외 IP 차단에 영향을 받지 않는 네이버 증권 + Yahoo Finance 하이브리드 파이프라인
    """
    session = requests.Session()
    end_dt = datetime.now()
    start_dt = end_dt - timedelta(days=days)

    print("  · 네이버/야후 지수 및 글로벌 매크로 수집...")
    kp_api = fetch_naver_index_prices(session, "KOSPI", pages=15, page_size=60)
    kd_api = fetch_naver_index_prices(session, "KOSDAQ", pages=15, page_size=60)
    macro_df = fetch_macro_data(
        session,
        start_dt.strftime("%Y-%m-%d"),
        (end_dt + timedelta(days=1)).strftime("%Y-%m-%d"),
    )

    # 지수 기본 타임라인 구축 (네이버 우선, 야후 백업)
    if not kp_api.empty:
        df = pd.DataFrame(index=kp_api.index)
        df["kospi_close"] = kp_api["close"]
        df["kp_vol"] = kp_api["volume"]
    elif "yf_kospi" in macro_df.columns and not macro_df["yf_kospi"].dropna().empty:
        df = pd.DataFrame(index=macro_df["yf_kospi"].dropna().index)
        df["kospi_close"] = macro_df["yf_kospi"].dropna()
        df["kp_vol"] = np.nan
    else:
        raise RuntimeError("코스피 지수 데이터를 수집하지 못했습니다.")

    df.index.name = "Date"
    df = df[df.index >= pd.to_datetime(start_dt.strftime("%Y-%m-%d"))]

    if not kd_api.empty:
        df["kosdaq_close"] = kd_api["close"].reindex(df.index).ffill().bfill()
    elif "yf_kosdaq" in macro_df.columns:
        df["kosdaq_close"] = macro_df["yf_kosdaq"].reindex(df.index).ffill().bfill()
    else:
        df["kosdaq_close"] = 700.0

    print("  · 네이버 일별 거래대금(코스피+코스닥) 수집...")
    kp_val = fetch_naver_index_trading_value(session, "KOSPI", pages=25)
    kd_val = fetch_naver_index_trading_value(session, "KOSDAQ", pages=25)

    val_df = pd.DataFrame(index=df.index)
    val_df["kp_val"] = kp_val["val_tril"].reindex(df.index) if not kp_val.empty else np.nan
    val_df["kd_val"] = kd_val["val_tril"].reindex(df.index) if not kd_val.empty else np.nan
    val_df["total_val_tril"] = val_df["kp_val"].fillna(0) + val_df["kd_val"].fillna(0)
    val_df.loc[val_df["kp_val"].isna() & val_df["kd_val"].isna(), "total_val_tril"] = np.nan

    # 최근 거래대금과 거래량 비율로 과거 구간 거래대금 자연 보간 (3.5년 ML 학습용)
    valid_v = val_df["total_val_tril"].dropna()
    if len(valid_v) >= 5 and "kp_vol" in df.columns and df["kp_vol"].notna().sum() > 20:
        ratio = (valid_v / (df.loc[valid_v.index, "kp_vol"].replace(0, np.nan) * df.loc[valid_v.index, "kospi_close"])).median()
        if pd.notna(ratio) and ratio > 0:
            est_val = df["kp_vol"] * df["kospi_close"] * ratio
            val_df["total_val_tril"] = val_df["total_val_tril"].fillna(est_val)
    df["total_val_tril"] = val_df["total_val_tril"].ffill().bfill().fillna(18.0)

    print("  · 네이버 일별 투자자 수급(코스피·코스닥·선물 외국인/기관/연기금) 수집...")
    kp_inv = fetch_naver_investor_trend(session, sosok="01", pages=45)
    kd_inv = fetch_naver_investor_trend(session, sosok="02", pages=45)
    fut_inv = fetch_naver_investor_trend(session, sosok="03", pages=45)

    df["kp_foreign"] = kp_inv["foreign"].reindex(df.index).fillna(0.0) if not kp_inv.empty else 0.0
    df["kp_inst"] = kp_inv["inst"].reindex(df.index).fillna(0.0) if not kp_inv.empty else 0.0
    df["kp_pension"] = kp_inv["pension"].reindex(df.index).fillna(0.0) if not kp_inv.empty else 0.0
    df["kd_foreign"] = kd_inv["foreign"].reindex(df.index).fillna(0.0) if not kd_inv.empty else 0.0
    df["kd_inst"] = kd_inv["inst"].reindex(df.index).fillna(0.0) if not kd_inv.empty else 0.0
    df["fut_foreign"] = fut_inv["foreign"].reindex(df.index).fillna(0.0) if not fut_inv.empty else 0.0

    print("  · 네이버 증시자금(고객예탁금/신용잔고) 및 시장 밸류에이션 수집...")
    liq_df = fetch_liquidity_data(session, pages=20)
    cur_per, cur_pbr, cur_div = fetch_kospi_market_valuation(session)

    # 최신 PER/PBR 기준으로 지수 변동에 비례하는 역사적 시장 밸류에이션 시계열 구성
    latest_close = float(df["kospi_close"].iloc[-1])
    df["kp_per"] = (cur_per * (df["kospi_close"] / latest_close)).clip(6.0, 22.0)
    df["kp_pbr"] = (cur_pbr * (df["kospi_close"] / latest_close)).clip(0.65, 1.55)
    df["kp_div"] = (cur_div * (latest_close / df["kospi_close"])).clip(1.0, 4.0)

    df = df.join(liq_df, how="left").join(
        macro_df[[c for c in ["usdkrw", "us10y", "sp500"] if c in macro_df.columns]], how="left"
    )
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

    return df


def build_features(df):
    """시계열 파생 변수 생성 (수급 + 유동성 + 매크로 + 밸류에이션 피처)"""
    f = df.copy()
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
    """일타 강사 스타일 3단 브리핑 + 4대 유동성 점수 채점"""
    latest = f.iloc[-1]
    latest_date = f.index[-1].strftime("%Y년 %m월 %d일")

    score = 0
    checklist = []

    if latest["f_spot_5d"] > 0 and latest["f_fut_5d"] > 0:
        score += 25
        c1 = ("PASS", f"현물 5일 +{latest['f_spot_5d']:,.0f}억 & 선물 +{latest['f_fut_5d']:,.0f}억 쌍끌이 유입")
    elif latest["f_spot_5d"] > 0 or latest["f_fut_5d"] > 0:
        score += 12
        c1 = ("WARN", f"현물({latest['f_spot_5d']:+,.0f}억)·선물({latest['f_fut_5d']:+,.0f}억) 방향 불일치")
    else:
        c1 = ("FAIL", f"현물({latest['f_spot_5d']:+,.0f}억)·선물({latest['f_fut_5d']:+,.0f}억) 5일 동반 이탈")
    checklist.append({"title": "외국인 현·선물 쌍끌이", "status": c1[0], "detail": c1[1]})

    if latest["val_ma20"] > latest["val_ma60"]:
        score += 25
        c2 = ("PASS", f"20일 평균 {latest['val_ma20']:.1f}조 > 60일 평균 {latest['val_ma60']:.1f}조 (거래 에너지 확장)")
    else:
        c2 = ("FAIL", f"20일 평균 {latest['val_ma20']:.1f}조 < 60일 평균 {latest['val_ma60']:.1f}조 (자금 회전 정체)")
    checklist.append({"title": "시장 거래대금 에너지", "status": c2[0], "detail": c2[1]})

    dep_diff = float(latest["deposit_5d_diff"]) if pd.notna(latest["deposit_5d_diff"]) else 0.0
    cred_rat = float(latest["credit_ratio"]) if pd.notna(latest["credit_ratio"]) else 30.0
    dep_tril = float(latest["deposit"]) / 10000.0 if pd.notna(latest["deposit"]) else 0.0
    if dep_diff > 0 and cred_rat < 35.0:
        score += 25
        c3 = ("PASS", f"예탁금 {dep_tril:.2f}조 (5일 {dep_diff:+,.0f}억↑), 신용비율 {cred_rat:.1f}% 건전")
    elif dep_diff > 0:
        score += 15
        c3 = ("WARN", f"예탁금 증가세나 신용비율 {cred_rat:.1f}%로 빚투 과열 경계")
    else:
        c3 = ("FAIL", f"예탁금 {dep_tril:.2f}조 (5일 {dep_diff:+,.0f}억), 신용비율 {cred_rat:.1f}%")
    checklist.append({"title": "고객예탁금(실탄) 유입", "status": c3[0], "detail": c3[1]})

    usd_chg = float(latest["usdkrw_5d_chg"]) if pd.notna(latest["usdkrw_5d_chg"]) else 0.0
    if latest["f_spot_20d"] > 0 and usd_chg <= 10:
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
    if kp_f > 1500 and fut_f > 1000:
        today_msg = (
            f"오늘({latest_date})은 교과서적인 '스마트머니 진성 유입일'입니다. "
            f"외국인이 코스피 현물({kp_f:+,.0f}억)과 선물({fut_f:+,.0f}억)을 동시에 강하게 매수하며 지수 하단을 잠갔습니다."
        )
    elif kp_f < -3000:
        today_msg = (
            f"오늘({latest_date})은 외국인 투매성 이탈이 강하게 나온 경계일입니다. "
            f"코스피 현물에서만 {kp_f:,.0f}억원 매도가 출회되었고 선물도 {fut_f:+,.0f}억을 기록했습니다. "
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
    if w_spot > 4000 and w_fut > 3000:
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
