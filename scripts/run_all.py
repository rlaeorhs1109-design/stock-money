import json
import os
import sys
from datetime import datetime, timedelta, timezone

import pandas as pd

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from engine import build_features, fetch_krx_flow_data, generate_instructor_briefing
from gemini_coach import generate_gemini_learning_briefing
from history_matcher import match_historical_regimes
from ml_engine import run_self_learning_ml
from valuation_engine import analyze_watchlist, evaluate_market_valuation, scan_ai_undervalued_by_sector

KST = timezone(timedelta(hours=9))


def main():
    os.makedirs("data", exist_ok=True)
    print("▶ [1/6] 3.5년치 수급·거래대금·시장밸류, 예탁금/신용, 글로벌 매크로 수집 중...")
    raw_df = fetch_krx_flow_data(days=1250)
    feat_df = build_features(raw_df)
    feat_df.to_csv("data/history_features.csv", encoding="utf-8-sig")

    print("▶ [2/6] 일타 강사 3단 브리핑 및 4대 유동성 점수 계산 중...")
    briefing = generate_instructor_briefing(feat_df)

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
    ml_result = run_self_learning_ml(feat_df, log_path="data/ai_predictions_log.csv")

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
        f"\n✅ 완료! ({output['updated_at']}) 전수스캔 {sector_top10_pack['scanned_universe_count']}종목 → "
        f"섹터별 TOP10 생성 · 브리핑 엔진: {gemini_coach_meta['engine_label']} ({gemini_coach_meta['status']})"
    )


if __name__ == "__main__":
    main()
