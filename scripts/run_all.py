import json
import os
import sys
from datetime import datetime, timedelta, timezone

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from engine import (
    DEFAULT_TARGET_TRADE_DATE,
    build_features,
    fetch_krx_flow_data,
    generate_instructor_briefing,
)
from gemini_coach import generate_gemini_learning_briefing
from history_matcher import match_historical_regimes
from valuation_engine import analyze_watchlist, evaluate_market_valuation, scan_ai_undervalued_by_sector

try:
    from ml_engine import run_self_learning_ml
except ImportError:
    run_self_learning_ml = None

KST = timezone(timedelta(hours=9))


def _load_existing_ai_ml_fallback(market_json_path="data/market_data.json"):
    if os.path.exists(market_json_path):
        try:
            with open(market_json_path, "r", encoding="utf-8") as f:
                prev = json.load(f)
            if isinstance(prev.get("ai_ml"), dict):
                return prev["ai_ml"]
        except Exception:
            pass
    return {
        "model_name": "LightGBM + RF v2.4 (고신뢰 보정)",
        "last_retrained": datetime.now(KST).strftime("%Y-%m-%d"),
        "bull_prob_20d": 50.0,
        "signal_label": "탐색/관망 (타격 보류)",
        "signal_code": "NEUTRAL",
        "train_samples": 0,
        "val_accuracy": 0.0,
        "high_conf_accuracy": 0.0,
        "high_conf_threshold_pct": 68,
        "high_conf_samples": 0,
        "high_conf_coverage_pct": 0.0,
        "valuation_weight_pct": 0.0,
        "ai_comment": "ML 라이브러리 설치 환경(GitHub Actions)에서 자동 재학습됩니다.",
        "feature_importance": [],
        "audit_accuracy": 0.0,
        "audit_total": 0,
        "audit_log": [],
    }


def _print_collection_diagnostics(feat_df, briefing=None):
    """데이터 수집 단계별 건수, 기준일 수급 값, 최근 5거래일 합계 및 유동성 점수 진단 로그 출력"""
    stats = getattr(feat_df, "attrs", {}).get("collection_stats", {}) or {}
    kp_idx = stats.get("kospi_index", {})
    kd_idx = stats.get("kosdaq_index", {})
    tval = stats.get("trading_value", {})
    inv = stats.get("investor_trend", {})
    liq = stats.get("liquidity", {})
    mac = stats.get("macro", {})

    recent_5 = feat_df.tail(5)
    kp_f_5d = float(recent_5["kp_foreign"].sum())
    kd_f_5d = float(recent_5["kd_foreign"].sum())
    fut_f_5d = float(recent_5["fut_foreign"].sum())
    kp_inst_5d = float(recent_5["kp_inst"].sum())
    kd_inst_5d = float(recent_5["kd_inst"].sum())
    val_avg_5d = float(recent_5["total_val_tril"].mean())

    latest = feat_df.iloc[-1]
    latest_dt = feat_df.index[-1].strftime("%Y-%m-%d")
    dep_tril = float(latest["deposit"]) / 10000.0
    cred_tril = float(latest["credit"]) / 10000.0
    cred_rat = float(latest["credit_ratio"])

    print("  ── [수집·검증 리포트] ─────────────────────────────────────")
    print(
        f"  · 기준 거래일: {latest_dt} (고정 설정: {stats.get('target_trade_date', DEFAULT_TARGET_TRADE_DATE)}) | "
        f"타임라인 {len(feat_df)}거래일"
    )
    print(
        f"  · 지수 수집: KOSPI {kp_idx.get('rows', 0)}건({kp_idx.get('source', '-')}, 최신 {kp_idx.get('latest', '-')}) | "
        f"KOSDAQ {kd_idx.get('rows', 0)}건({kd_idx.get('source', '-')}, 최신 {kd_idx.get('latest', '-')})"
    )
    print(
        f"  · 거래대금: KOSPI {tval.get('kospi_rows', 0)}건 / KOSDAQ {tval.get('kosdaq_rows', 0)}건 "
        f"(소스: {tval.get('source', '-')}, 최신: {tval.get('latest', '-')})"
    )
    print(
        f"  · 투자자수급: KOSPI {inv.get('kospi_rows', 0)}건({inv.get('kospi_source', '-')}, 최신 {inv.get('kospi_latest', '-')}) | "
        f"KOSDAQ {inv.get('kosdaq_rows', 0)}건({inv.get('kosdaq_source', '-')}) | "
        f"선물 {inv.get('futures_rows', 0)}건({inv.get('futures_source', '-')})"
    )
    print(
        f"  · 증시자금: 예탁금/신용 {liq.get('rows', 0)}건 (소스: {liq.get('source', '-')}, 최신 공시일: {liq.get('latest', '-')}) | "
        f"매크로 환율 {mac.get('usdkrw_valid', 0)}건 / 미국채 {mac.get('us10y_valid', 0)}건 / S&P500 {mac.get('sp500_valid', 0)}건"
    )
    if inv.get("carried_latest_flow"):
        print("  · [안전장치] 최신 거래일 투자자 수급 미집계(0) 감지 → 직전 유효 거래일 값으로 보완 적용됨")
    print(
        f"  · [{latest_dt} 당일 수급] 코스피 외국인 {float(latest['kp_foreign']):+,.0f}억 | "
        f"코스닥 외국인 {float(latest['kd_foreign']):+,.0f}억 | "
        f"선물 외국인 {float(latest['fut_foreign']):+,.0f}억 | "
        f"코스피 기관 {float(latest['kp_inst']):+,.0f}억"
    )
    print(
        f"  · [최근 5거래일 합계] 코스피 외국인 {kp_f_5d:+,.0f}억 | 코스닥 외국인 {kd_f_5d:+,.0f}억 | "
        f"선물 외국인 {fut_f_5d:+,.0f}억 | 코스피 기관 {kp_inst_5d:+,.0f}억 | 코스닥 기관 {kd_inst_5d:+,.0f}억"
    )
    print(
        f"  · [거래·증시자금] 당일 거래대금 {float(latest['total_val_tril']):.2f}조 (5일 평균 {val_avg_5d:.2f}조) | "
        f"예탁금 {dep_tril:.2f}조 / 신용 {cred_tril:.2f}조 (신용비율 {cred_rat:.1f}%)"
    )
    if briefing is not None:
        print(
            f"  · [유동성 점수] {briefing['score']} / 100점 ({briefing['phase']} · {briefing['verdict_title']})"
        )
        for item in briefing.get("checklist", []):
            print(f"      - [{item['status']}] {item['title']}: {item['detail']}")
    if abs(kp_f_5d) <= 1e-6 and abs(kp_inst_5d) <= 1e-6 and abs(fut_f_5d) <= 1e-6:
        print("  ⚠️ [경고] 최근 5거래일 외국인·기관·선물 수급 합계가 모두 0억입니다. 네이버 API 응답 상태를 점검하세요.")
    print("  ──────────────────────────────────────────────────────────")


def main():
    os.makedirs("data", exist_ok=True)
    target_trade_date = os.environ.get("TARGET_TRADE_DATE", DEFAULT_TARGET_TRADE_DATE).strip()
    print(
        f"▶ [1/6] 3.5년치 수급·거래대금·시장밸류, 예탁금/신용, 글로벌 매크로 수집 중... "
        f"(기준일: {target_trade_date})"
    )
    raw_df = fetch_krx_flow_data(days=1250, target_date=target_trade_date)
    feat_df = build_features(raw_df)
    feat_df.to_csv("data/history_features.csv", encoding="utf-8-sig")

    print("▶ [2/6] 일타 강사 3단 브리핑 및 4대 유동성 점수 계산 중...")
    briefing = generate_instructor_briefing(feat_df)
    _print_collection_diagnostics(feat_df, briefing=briefing)

    print("▶ [3/6] 시장 밸류에이션, 관심종목 적정주가 & 상장 전수→섹터별 TOP10 AI 발굴 중...")
    latest_date_str = feat_df.index[-1].strftime("%Y-%m-%d")
    market_val = evaluate_market_valuation(feat_df)
    watchlist_val = analyze_watchlist(
        watchlist_path="data/watchlist.json", latest_trade_date=latest_date_str
    )
    sector_top10_pack = scan_ai_undervalued_by_sector(
        watchlist_path="data/watchlist.json", top_n=10
    )

    print("▶ [4/6] 100년 매크로 & 한국 증시 역대 변곡점 유사국면 매칭 중...")
    history_result = match_historical_regimes(feat_df)

    print("▶ [5/6] 고신뢰 타격 필터 AI 자가학습(수급+밸류 13피처) & 오답노트 채점 중...")
    if run_self_learning_ml is not None:
        ml_result = run_self_learning_ml(feat_df, log_path="data/ai_predictions_log.csv")
    else:
        print("  · [안내] 로컬 환경에 scikit-learn 미설치 → 기존 AI ML 결과 유지")
        ml_result = _load_existing_ai_ml_fallback("data/market_data.json")

    recent_20 = feat_df.tail(20)
    latest = feat_df.iloc[-1]

    kpi_pack = {
        "kospi": round(float(latest["kospi_close"]), 2),
        "kospi_pct": round(float(latest["kospi_pct"]), 2) if not pd.isna(latest["kospi_pct"]) else 0.0,
        "kosdaq": round(float(latest["kosdaq_close"]), 2),
        "kosdaq_pct": round(float(latest["kosdaq_pct"]), 2) if not pd.isna(latest["kosdaq_pct"]) else 0.0,
        "usdkrw": round(float(latest["usdkrw"]), 1),
        "deposit_tril": round(float(latest["deposit"]) / 10000.0, 2),
        "credit_tril": round(float(latest["credit"]) / 10000.0, 2),
        "credit_ratio": round(float(latest["credit_ratio"]), 1),
        "total_val_tril": round(float(latest["total_val_tril"]), 2),
    }

    valuation_pack = {
        "market": market_val,
        "stocks": watchlist_val,
        "ai_undervalued_by_sector": sector_top10_pack,
        "ai_undervalued": sector_top10_pack["by_sector"].get("all", []),
    }

    print("▶ [6/6] Gemini 학습형 일타강사 브리핑 & 20거래일 오답노트 학습 코멘트 생성 중...")
    try:
        coach_pack = generate_gemini_learning_briefing(
            feat_df=feat_df,
            kpi=kpi_pack,
            base_briefing=briefing,
            valuation=valuation_pack,
            history=history_result,
            ai_ml=ml_result,
            latest_trade_date=latest_date_str,
            audit_log_path="data/ai_predictions_log.csv",
        )
        briefing = coach_pack["briefing"]
        ml_result = coach_pack["ai_ml"]
        gemini_coach_meta = coach_pack["gemini_coach"]
    except Exception as e:
        print(f"  · [경고] Gemini 코치 연동 예외 발생 → 기존 규칙·ML 결과 유지: {e}")
        gemini_coach_meta = {
            "enabled": False,
            "status": "FALLBACK_ERROR",
            "engine_label": "규칙·ML 폴백 엔진",
            "model": "rule-ml-fallback",
            "generated_at": datetime.now(KST).strftime("%Y-%m-%d %H:%M KST"),
            "fallback_reason": "파이프라인 안전 폴백",
        }

    output = {
        "app_version": "PRO v2.9",
        "updated_at": datetime.now(KST).strftime("%Y-%m-%d %H:%M KST"),
        "latest_trade_date": latest_date_str,
        "kpi": kpi_pack,
        "briefing": briefing,
        "gemini_coach": gemini_coach_meta,
        "valuation": valuation_pack,
        "history": history_result,
        "ai_ml": ml_result,
        "daily_table": [
            {
                "date": idx.strftime("%m-%d"),
                "kp_f": round(float(row["kp_foreign"]), 0),
                "kd_f": round(float(row["kd_foreign"]), 0),
                "fut_f": round(float(row["fut_foreign"]), 0),
                "kp_inst": round(float(row["kp_inst"]), 0),
                "val_tril": round(float(row["total_val_tril"]), 2),
            }
            for idx, row in recent_20.iloc[::-1].iterrows()
        ],
        "chart": {
            "dates": [d.strftime("%m-%d") for d in recent_20.index],
            "f_spot_20d": [round(float(v), 0) for v in recent_20["f_spot_20d"].fillna(0)],
            "f_fut_5d": [round(float(v), 0) for v in recent_20["f_fut_5d"].fillna(0)],
            "val_tril": [round(float(v), 2) for v in recent_20["total_val_tril"].fillna(0)],
            "deposit_tril": [round(float(v) / 10000.0, 2) for v in recent_20["deposit"].fillna(0)],
            "credit_tril": [round(float(v) / 10000.0, 2) for v in recent_20["credit"].fillna(0)],
        },
    }

    with open("data/market_data.json", "w", encoding="utf-8") as f:
        json.dump(output, f, ensure_ascii=False, indent=2)

    print(
        f"\n✅ 완료! ({output['updated_at']}, 기준일 {latest_date_str}) 전수스캔 {sector_top10_pack['scanned_universe_count']}종목 → "
        f"섹터별 TOP10 생성 · 유동성 {briefing['score']}/100점 · 브리핑 엔진: {gemini_coach_meta['engine_label']} ({gemini_coach_meta['status']})"
    )


if __name__ == "__main__":
    main()
