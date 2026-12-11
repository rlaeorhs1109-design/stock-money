import re
import warnings
from datetime import datetime, timedelta

import numpy as np
import pandas as pd
import requests
import yfinance as yf
from bs4 import BeautifulSoup
from pykrx import stock

warnings.filterwarnings("ignore")


def _find_col(df, candidates, default=0.0):
    if df is None or df.empty:
        return pd.Series(dtype=float)
    for c in candidates:
        if c in df.columns:
            return df[c]
    return pd.Series(default, index=df.index)


def fetch_liquidity_data():
    """네이버 금융 증시자금동향에서 고객예탁금 및 신용잔고 추이 수집 (최근 10페이지)"""
    headers = {"User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64)"}
    records = []
    for page in range(1, 11):
        url = f"https://finance.naver.com/sise/sise_deposit.naver?&page={page}"
        try:
            res = requests.get(url, headers=headers, timeout=10)
            soup = BeautifulSoup(res.text, "html.parser")
            rows = soup.select("table.type_1 tr")
            for row in rows:
                cols = [c.get_text(strip=True) for c in row.select("td")]
                if len(cols) >= 5 and re.match(r"\d{2}\.\d{2}\.\d{2}", cols[0]):
                    date_dt = datetime.strptime("20" + cols[0], "%Y.%m.%d")
                    deposit = int(cols[1].replace(",", ""))  # 억원
                    credit = int(cols[3].replace(",", ""))   # 억원
                    records.append({"Date": date_dt, "deposit": deposit, "credit": credit})
        except Exception as e:
            print(f"[경고] 예탁금 {page}페이지 수집 실패: {e}")

    if not records:
        return pd.DataFrame(columns=["deposit", "credit"])
    return pd.DataFrame(records).drop_duplicates(subset=["Date"]).set_index("Date").sort_index()


def fetch_macro_data(start_str, end_str):
    """Yahoo Finance에서 원/달러 환율, 미국채 10년물 금리, S&P500 수집"""
    tickers = {"usdkrw": "KRW=X", "us10y": "^TNX", "sp500": "^GSPC"}
    macro_df = pd.DataFrame()
    for name, ticker in tickers.items():
        try:
            data = yf.download(ticker, start=start_str, end=end_str, progress=False)
            if not data.empty and "Close" in data:
                close_col = data["Close"]
                if isinstance(close_col, pd.DataFrame):
                    close_col = close_col.iloc[:, 0]
                close_col.index = pd.to_datetime(close_col.index).tz_localize(None)
                macro_df[name] = close_col
        except Exception as e:
            print(f"[경고] 매크로({name}) 수집 실패: {e}")
    return macro_df.ffill()


def fetch_krx_flow_data(days=1250):
    """KRX(pykrx)에서 약 3.5년치(약 800~850거래일) 수급·유동성·밸류에이션 수집"""
    end_dt = datetime.now()
    start_dt = end_dt - timedelta(days=days)
    s_krx = start_dt.strftime("%Y%m%d")
    e_krx = end_dt.strftime("%Y%m%d")

    kospi_idx = stock.get_index_ohlcv_by_date(s_krx, e_krx, "1001")
    kosdaq_idx = stock.get_index_ohlcv_by_date(s_krx, e_krx, "2001")
    kospi_inv = stock.get_market_trading_value_by_date(s_krx, e_krx, "KOSPI")
    kosdaq_inv = stock.get_market_trading_value_by_date(s_krx, e_krx, "KOSDAQ")

    df = pd.DataFrame(index=kospi_idx.index)
    df.index.name = "Date"
    df["kospi_close"] = kospi_idx["종가"]
    df["kosdaq_close"] = kosdaq_idx["종가"].reindex(df.index).ffill()
    df["total_val_tril"] = (kospi_idx["거래대금"] + kosdaq_idx["거래대금"].reindex(df.index).fillna(0)) / 1e12

    df["kp_foreign"] = _find_col(kospi_inv, ["외국인합계", "외국인"]).reindex(df.index).fillna(0) / 1e8
    df["kp_inst"] = _find_col(kospi_inv, ["기관합계", "기관"]).reindex(df.index).fillna(0) / 1e8
    df["kp_pension"] = _find_col(kospi_inv, ["연기금등", "연기금"]).reindex(df.index).fillna(0) / 1e8
    df["kd_foreign"] = _find_col(kosdaq_inv, ["외국인합계", "외국인"]).reindex(df.index).fillna(0) / 1e8
    df["kd_inst"] = _find_col(kosdaq_inv, ["기관합계", "기관"]).reindex(df.index).fillna(0) / 1e8

    # 코스피200 선물 외국인 순매수 (억원)
    try:
        fut_inv = stock.get_future_trading_value_by_date(s_krx, e_krx, "10100")
        df["fut_foreign"] = _find_col(fut_inv, ["외국인합계", "외국인"]).reindex(df.index).fillna(0) / 1e8
    except Exception:
        df["fut_foreign"] = 0.0

    # 코스피 시장 밸류에이션 시계열 (PER, PBR, 배당수익률)
    try:
        kp_fund = stock.get_index_fundamental(s_krx, e_krx, "1001")
        df["kp_per"] = _find_col(kp_fund, ["PER", "선행PER"], default=np.nan).reindex(df.index)
        df["kp_pbr"] = _find_col(kp_fund, ["PBR"], default=np.nan).reindex(df.index)
        df["kp_div"] = _find_col(kp_fund, ["배당수익률", "DIV"], default=np.nan).reindex(df.index)
        df.loc[df["kp_per"] <= 0, "kp_per"] = np.nan
        df.loc[df["kp_pbr"] <= 0, "kp_pbr"] = np.nan
    except Exception as e:
        print(f"[경고] 코스피 시장 밸류에이션 수집 실패: {e}")
        df["kp_per"] = np.nan
        df["kp_pbr"] = np.nan
        df["kp_div"] = np.nan

    liq_df = fetch_liquidity_data()
    macro_df = fetch_macro_data(
        start_dt.strftime("%Y-%m-%d"), (end_dt + timedelta(days=1)).strftime("%Y-%m-%d")
    )

    df = df.join(liq_df, how="left").join(macro_df, how="left")
    for col in ["deposit", "credit", "usdkrw", "us10y", "sp500", "kp_per", "kp_pbr", "kp_div"]:
        if col not in df.columns:
            df[col] = np.nan

    df[["deposit", "credit", "usdkrw", "us10y", "sp500", "kp_per", "kp_pbr", "kp_div"]] = df[
        ["deposit", "credit", "usdkrw", "us10y", "sp500", "kp_per", "kp_pbr", "kp_div"]
    ].ffill().bfill()

    df["kp_per"] = df["kp_per"].fillna(11.5)
    df["kp_pbr"] = df["kp_pbr"].fillna(0.95)
    df["kp_div"] = df["kp_div"].fillna(2.1)
    df["us10y"] = df["us10y"].fillna(4.2)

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

    # 밸류에이션 학습 피처
    safe_per = f["kp_per"].replace(0, np.nan).fillna(11.5)
    f["earnings_yield"] = 100.0 / safe_per
    f["yield_gap"] = f["earnings_yield"] - f["us10y"].fillna(4.2)
    f["pbr_ma60"] = f["kp_pbr"].rolling(60).mean().bfill()
    f["pbr_disp60"] = (f["kp_pbr"] / f["pbr_ma60"].replace(0, np.nan) - 1) * 100

    # ML 학습용 타깃: 향후 20거래일 뒤 코스피 수익률 및 상승 여부 (+1.5% 이상 상승)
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

    # 1. 외국인 현·선물 동반 매수 (25점)
    if latest["f_spot_5d"] > 0 and latest["f_fut_5d"] > 0:
        score += 25
        c1 = ("PASS", f"현물 5일 +{latest['f_spot_5d']:,.0f}억 & 선물 +{latest['f_fut_5d']:,.0f}억 쌍끌이 유입")
    elif latest["f_spot_5d"] > 0 or latest["f_fut_5d"] > 0:
        score += 12
        c1 = ("WARN", f"현물({latest['f_spot_5d']:+,.0f}억)·선물({latest['f_fut_5d']:+,.0f}억) 방향 불일치")
    else:
        c1 = ("FAIL", f"현물({latest['f_spot_5d']:+,.0f}억)·선물({latest['f_fut_5d']:+,.0f}억) 5일 동반 이탈")
    checklist.append({"title": "외국인 현·선물 쌍끌이", "status": c1[0], "detail": c1[1]})

    # 2. 시장 거래대금 에너지 (25점)
    if latest["val_ma20"] > latest["val_ma60"]:
        score += 25
        c2 = ("PASS", f"20일 평균 {latest['val_ma20']:.1f}조 > 60일 평균 {latest['val_ma60']:.1f}조 (거래 에너지 확장)")
    else:
        c2 = ("FAIL", f"20일 평균 {latest['val_ma20']:.1f}조 < 60일 평균 {latest['val_ma60']:.1f}조 (자금 회전 정체)")
    checklist.append({"title": "시장 거래대금 에너지", "status": c2[0], "detail": c2[1]})

    # 3. 고객예탁금 & 신용 건전성 (25점)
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

    # 4. 외국인 중기(20일) 추세 & 환율 안정 (25점)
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
