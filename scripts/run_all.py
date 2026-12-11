import json
import os
from datetime import datetime

from engine import build_features, fetch_krx_flow_data, generate_instructor_briefing
from history_matcher import match_historical_regimes
from ml_engine import run_self_learning_ml


def main():
    os.makedirs("data", exist_ok=True)
    print("▶ [1/4] KRX 수급·거래대금, 네이버 예탁금·신용, 글로벌 매크로 수집 중...")
    raw_df = fetch_krx_flow_data(days=750)
    feat_df = build_features(raw_df)
    feat_df.to_csv("data/history_features.csv", encoding="utf-8-sig")

    print("▶ [2/4] 일타 강사 3단 브리핑 및 4대 유동성 점수 계산 중...")
    briefing = generate_instructor_briefing(feat_df)

    print("▶ [3/4] 100년 매크로 & 한국 증시 역대 변곡점 유사국면 매칭 중...")
    history_result = match_historical_regimes(feat_df)

    print("▶ [4/4] 자가 학습 ML 앙상블 예측 및 오답노트 자동 채점 중...")
    ml_result = run_self_learning_ml(feat_df, log_path="data/ai_predictions_log.csv")

    recent_20 = feat_df.tail(20)
    latest = feat_df.iloc[-1]

    output = {
        "app_version": "PRO v1.0",
        "updated_at": datetime.now().strftime("%Y-%m-%d %H:%M KST"),
        "latest_trade_date": feat_df.index[-1].strftime("%Y-%m-%d"),
        "kpi": {
            "kospi": round(float(latest["kospi_close"]), 2),
            "kospi_pct": round(float(latest["kospi_pct"]), 2) if not pd.isna(latest["kospi_pct"]) else 0.0,
            "kosdaq": round(float(latest["kosdaq_close"]), 2),
            "kosdaq_pct": round(float(latest["kosdaq_pct"]), 2) if not pd.isna(latest["kosdaq_pct"]) else 0.0,
            "usdkrw": round(float(latest["usdkrw"]), 1),
            "deposit_tril": round(float(latest["deposit"]) / 10000.0, 2),
            "credit_tril": round(float(latest["credit"]) / 10000.0, 2),
            "credit_ratio": round(float(latest["credit_ratio"]), 1),
            "total_val_tril": round(float(latest["total_val_tril"]), 2),
        },
        "briefing": briefing,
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

    print(f"\n✅ 완료! ({output['updated_at']}) 점수: {briefing['score']}점 | AI 20일 상승확률: {ml_result['bull_prob_20d']}%")


if __name__ == "__main__":
    import pandas as pd
    main()
