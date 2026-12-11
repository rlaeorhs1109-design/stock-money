import os
import warnings
from datetime import datetime

import numpy as np
import pandas as pd
from sklearn.ensemble import GradientBoostingClassifier, RandomForestClassifier
from sklearn.metrics import accuracy_score

warnings.filterwarnings("ignore")

try:
    from lightgbm import LGBMClassifier
    HAS_LGBM = True
except Exception:
    HAS_LGBM = False

FEATURE_COLS = [
    "f_spot_5d",
    "f_spot_20d",
    "f_fut_5d",
    "inst_5d",
    "val_ratio_20_60",
    "deposit_5d_diff",
    "credit_ratio",
    "kp_disp20",
    "usdkrw_5d_chg",
    "sp500_20d_ret",
]

FEATURE_LABELS_KO = {
    "f_spot_5d": "외국인 현물 5일 누적",
    "f_spot_20d": "외국인 현물 20일 추세",
    "f_fut_5d": "외국인 선물 5일 누적",
    "inst_5d": "기관 5일 누적 수급",
    "val_ratio_20_60": "거래대금 20/60일 확장비",
    "deposit_5d_diff": "고객예탁금 주간 증감",
    "credit_ratio": "예탁금 대비 신용비율",
    "kp_disp20": "코스피 20일선 이격도",
    "usdkrw_5d_chg": "원/달러 환율 변동성",
    "sp500_20d_ret": "미국 S&P500 모멘텀",
}


def run_self_learning_ml(feat_df, log_path="data/ai_predictions_log.csv"):
    """
    Walk-Forward 자가 학습 ML 엔진:
    1) 과거 데이터로 LightGBM + RandomForest 앙상블 학습
    2) 최신일 향후 20거래일 상승 확률(%) 예측 및 XAI 피처 기여도 추출
    3) 누적 예측 로그(ai_predictions_log.csv)에 기록하고, 20거래일이 지난 과거 예측을 실제 수익률로 자동 채점(오답노트)
    """
    df = feat_df.copy()
    train_df = df.dropna(subset=FEATURE_COLS + ["target_bull_20d"])

    if len(train_df) < 60:
        return {
            "model_name": "LightGBM + RandomForest 앙상블 (초기 데이터 축적 중)",
            "bull_prob_20d": 50.0,
            "confidence": "데이터 축적 중",
            "train_samples": int(len(train_df)),
            "val_accuracy": 0.0,
            "ai_comment": "충분한 과거 학습 구간이 확보되면 자동으로 예측 확률과 오답노트가 활성화됩니다.",
            "feature_importance": [],
            "audit_accuracy": 0.0,
            "audit_total": 0,
            "audit_log": [],
        }

    X = train_df[FEATURE_COLS].fillna(0)
    y = train_df["target_bull_20d"].astype(int)

    # 최근 20% 시계열 검증셋 분리 (미래 누수 방지)
    split_idx = int(len(X) * 0.8)
    X_tr, X_val = X.iloc[:split_idx], X.iloc[split_idx:]
    y_tr, y_val = y.iloc[:split_idx], y.iloc[split_idx:]

    rf = RandomForestClassifier(
        n_estimators=160, max_depth=5, min_samples_leaf=8, random_state=42
    )
    if HAS_LGBM:
        gb = LGBMClassifier(
            n_estimators=120,
            max_depth=4,
            learning_rate=0.05,
            num_leaves=15,
            random_state=42,
            verbose=-1,
        )
        model_label = "LightGBM + RandomForest 앙상블"
    else:
        gb = GradientBoostingClassifier(
            n_estimators=120, max_depth=3, learning_rate=0.05, random_state=42
        )
        model_label = "GradientBoosting + RandomForest 앙상블"

    rf.fit(X_tr, y_tr)
    gb.fit(X_tr, y_tr)

    val_prob = 0.5 * rf.predict_proba(X_val)[:, 1] + 0.5 * gb.predict_proba(X_val)[:, 1]
    val_pred = (val_prob >= 0.5).astype(int)
    val_acc = round(float(accuracy_score(y_val, val_pred)) * 100.0, 1)

    # 전체 가용 데이터로 최종 재학습 (자가 진화)
    rf.fit(X, y)
    gb.fit(X, y)

    # 최신 거래일 예측
    latest_row = df[FEATURE_COLS].iloc[[-1]].fillna(0)
    latest_prob = float(
        0.5 * rf.predict_proba(latest_row)[0, 1]
        + 0.5 * gb.predict_proba(latest_row)[0, 1]
    )
    bull_prob_pct = round(latest_prob * 100.0, 1)

    # XAI 피처 중요도 추출 (정규화 %)
    rf_imp = rf.feature_importances_
    gb_imp = gb.feature_importances_
    gb_imp = gb_imp / (gb_imp.sum() + 1e-9)
    avg_imp = (rf_imp + gb_imp) / 2.0
    avg_imp = (avg_imp / (avg_imp.sum() + 1e-9)) * 100.0

    imp_list = sorted(
        [
            {"key": c, "label": FEATURE_LABELS_KO.get(c, c), "weight": round(float(w), 1)}
            for c, w in zip(FEATURE_COLS, avg_imp)
        ],
        key=lambda x: x["weight"],
        reverse=True,
    )[:5]

    # 오답노트(자가 채점) 로그 업데이트
    latest_date_str = df.index[-1].strftime("%Y-%m-%d")
    latest_kospi = round(float(df["kospi_close"].iloc[-1]), 2)

    if os.path.exists(log_path):
        log_df = pd.read_csv(log_path)
    else:
        log_df = pd.DataFrame(
            columns=["date", "kospi_close", "pred_prob", "pred_dir", "actual_ret_20d", "result"]
        )

    # 오늘 예측 기록 추가 (중복 날짜 방지)
    pred_dir = "상승 우위" if bull_prob_pct >= 55 else ("하락 경계" if bull_prob_pct <= 45 else "중립 탐색")
    if latest_date_str not in log_df["date"].values:
        new_entry = pd.DataFrame(
            [
                {
                    "date": latest_date_str,
                    "kospi_close": latest_kospi,
                    "pred_prob": bull_prob_pct,
                    "pred_dir": pred_dir,
                    "actual_ret_20d": np.nan,
                    "result": "대기중",
                }
            ]
        )
        log_df = pd.concat([log_df, new_entry], ignore_index=True)

    # 과거 예측 자동 채점 (20거래일 뒤 실제 수익률이 확보된 날짜)
    date_to_ret = {
        idx.strftime("%Y-%m-%d"): row["target_ret_20d"]
        for idx, row in df.iterrows()
        if pd.notna(row["target_ret_20d"])
    }
    for i, row in log_df.iterrows():
        d_str = str(row["date"])
        if d_str in date_to_ret and (pd.isna(row["actual_ret_20d"]) or row["result"] == "대기중"):
            act_ret = round(float(date_to_ret[d_str]), 2)
            log_df.at[i, "actual_ret_20d"] = act_ret
            p_val = float(row["pred_prob"])
            if (p_val >= 50 and act_ret >= 0) or (p_val < 50 and act_ret < 0):
                log_df.at[i, "result"] = "적중"
            else:
                log_df.at[i, "result"] = "오답(학습반영)"

    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    log_df.to_csv(log_path, index=False, encoding="utf-8-sig")

    graded = log_df[log_df["result"].isin(["적중", "오답(학습반영)"])]
    audit_acc = (
        round((graded["result"] == "적중").mean() * 100.0, 1)
        if len(graded) > 0
        else val_acc
    )

    top1, top2 = imp_list[0], imp_list[1]
    if bull_prob_pct >= 65:
        ai_comment = (
            f"AI 모델이 향후 20거래일 상승 확률을 {bull_prob_pct}%로 높게 평가했습니다. "
            f"핵심 근거 1위는 '{top1['label']}(기여도 {top1['weight']}%)', 2위는 '{top2['label']}({top2['weight']}%)'입니다."
        )
    elif bull_prob_pct <= 40:
        ai_comment = (
            f"AI 모델이 향후 20거래일 상승 확률을 {bull_prob_pct}%로 낮게 보고 리스크 경계를 발령했습니다. "
            f"특히 '{top1['label']}(기여도 {top1['weight']}%)'과 '{top2['label']}({top2['weight']}%)' 지표가 하방 압력으로 작용 중입니다."
        )
    else:
        ai_comment = (
            f"AI 모델의 향후 20거래일 상승 확률은 {bull_prob_pct}%로 중립 탐색 구간입니다. "
            f"'{top1['label']}({top1['weight']}%)' 지표의 방향이 확정되는 순간 추세가 결정될 가능성이 높습니다."
        )

    audit_records = []
    for _, r in log_df.tail(10).iloc[::-1].iterrows():
        audit_records.append(
            {
                "date": str(r["date"]),
                "pred_prob": float(r["pred_prob"]),
                "pred_dir": str(r["pred_dir"]),
                "actual_ret": None if pd.isna(r["actual_ret_20d"]) else round(float(r["actual_ret_20d"]), 2),
                "result": str(r["result"]),
            }
        )

    return {
        "model_name": model_label,
        "last_retrained": datetime.now().strftime("%Y-%m-%d"),
        "bull_prob_20d": bull_prob_pct,
        "confidence": "높음" if abs(bull_prob_pct - 50) >= 18 else ("보통" if abs(bull_prob_pct - 50) >= 8 else "탐색중"),
        "train_samples": int(len(train_df)),
        "val_accuracy": val_acc,
        "ai_comment": ai_comment,
        "feature_importance": imp_list,
        "audit_accuracy": audit_acc,
        "audit_total": int(len(graded)),
        "audit_log": audit_records,
    }
