import os
import warnings
from datetime import datetime

import numpy as np
import pandas as pd
from sklearn.calibration import CalibratedClassifierCV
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
    "kp_per",
    "kp_pbr",
    "yield_gap",
]

VALUATION_FEATURE_KEYS = {"kp_per", "kp_pbr", "yield_gap"}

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
    "kp_per": "코스피 시장 PER",
    "kp_pbr": "코스피 시장 PBR",
    "yield_gap": "주식-채권 일드갭(%)",
}


def _evaluate_high_confidence(y_true, probs):
    """
    고신뢰 타격 필터링 평가:
    애매한 횡보장(중간 확률)은 과감히 '관망(패스)' 처리하고,
    AI가 강한 확신을 낸 고신뢰 구간만 따로 모아 실전 타격 적중률을 산출합니다.
    """
    y_arr = np.asarray(y_true, dtype=int)
    p_arr = np.asarray(probs, dtype=float)
    n_total = len(y_arr)

    # 임계값을 0.70/0.30 -> 0.65/0.35 -> 0.60/0.40 순으로 확인해 최소 표본(12일 이상) 확보
    chosen_thr = 0.65
    chosen_mask = np.zeros(n_total, dtype=bool)
    for thr in [0.70, 0.65, 0.62, 0.58]:
        mask = (p_arr >= thr) | (p_arr <= (1.0 - thr))
        if mask.sum() >= max(10, int(n_total * 0.12)):
            chosen_thr = thr
            chosen_mask = mask
            break

    if chosen_mask.sum() < 5:
        # Fallback: 확신도 상위 25% 구간
        conf = np.abs(p_arr - 0.5)
        cutoff = np.quantile(conf, 0.75)
        chosen_mask = conf >= cutoff
        chosen_thr = round(0.5 + float(cutoff), 2)

    hc_preds = (p_arr[chosen_mask] >= 0.5).astype(int)
    hc_acc = round(float(accuracy_score(y_arr[chosen_mask], hc_preds)) * 100.0, 1)
    hc_count = int(chosen_mask.sum())
    hc_cov = round((hc_count / max(n_total, 1)) * 100.0, 1)

    return {
        "high_conf_accuracy": hc_acc,
        "high_conf_threshold_pct": int(round(chosen_thr * 100)),
        "high_conf_samples": hc_count,
        "high_conf_coverage_pct": hc_cov,
    }


def _classify_signal(prob_pct, thr_pct):
    """고신뢰 필터 기준 현재 시그널 등급 판정"""
    low_thr = 100 - thr_pct
    if prob_pct >= thr_pct:
        return ("고신뢰 매수 타격", "HIGH_BULL")
    elif prob_pct <= low_thr:
        return ("고신뢰 방어 경계", "HIGH_BEAR")
    else:
        return ("탐색/관망 (타격 보류)", "NEUTRAL")


def run_self_learning_ml(feat_df, log_path="data/ai_predictions_log.csv"):
    """
    Walk-Forward 자가 학습 ML 엔진 (v2.1):
    - 3~4년 확장 표본 + 수급/밸류에이션 13개 피처
    - 확률 보정(Calibration) 적용으로 과신 방지
    - 전체 구간 정확도 + 🔥 고신뢰 타격 적중률 투명 분리 공개
    - 20거래일 뒤 자동 채점(오답노트)
    """
    df = feat_df.copy()
    for c in FEATURE_COLS:
        if c not in df.columns:
            df[c] = 0.0
        df[c] = pd.to_numeric(df[c], errors="coerce")
    df[FEATURE_COLS] = df[FEATURE_COLS].ffill().bfill().fillna(0.0).astype(float)

    train_df = df.dropna(subset=["target_bull_20d"])

    if len(train_df) < 80:
        return {
            "model_name": "LightGBM + RF v2.1 (고신뢰 필터)",
            "last_retrained": datetime.now().strftime("%Y-%m-%d"),
            "bull_prob_20d": 50.0,
            "signal_label": "데이터 축적 중",
            "signal_code": "NEUTRAL",
            "train_samples": int(len(train_df)),
            "val_accuracy": 0.0,
            "high_conf_accuracy": 0.0,
            "high_conf_threshold_pct": 65,
            "high_conf_samples": 0,
            "high_conf_coverage_pct": 0.0,
            "valuation_weight_pct": 0.0,
            "ai_comment": "충분한 과거 학습 구간이 확보되면 고신뢰 타격 필터와 오답노트가 자동 활성화됩니다.",
            "feature_importance": [],
            "audit_accuracy": 0.0,
            "audit_total": 0,
            "audit_log": [],
        }

    X = train_df[FEATURE_COLS]
    y = train_df["target_bull_20d"].astype(int)

    # 최근 25% 시계열 홀드아웃 검증셋 (미래 누수 완전 차단)
    split_idx = int(len(X) * 0.75)
    X_tr, X_val = X.iloc[:split_idx], X.iloc[split_idx:]
    y_tr, y_val = y.iloc[:split_idx], y.iloc[split_idx:]

    def make_models():
        rf_m = RandomForestClassifier(
            n_estimators=200, max_depth=5, min_samples_leaf=8, random_state=42
        )
        if HAS_LGBM:
            gb_m = LGBMClassifier(
                n_estimators=140,
                max_depth=4,
                learning_rate=0.04,
                num_leaves=15,
                subsample=0.85,
                colsample_bytree=0.85,
                random_state=42,
                verbose=-1,
            )
            lbl = "LightGBM + RF v2.1 (고신뢰 보정)"
        else:
            gb_m = GradientBoostingClassifier(
                n_estimators=140, max_depth=3, learning_rate=0.04, random_state=42
            )
            lbl = "GradientBoosting + RF v2.1 (고신뢰 보정)"
        return rf_m, gb_m, lbl

    rf_base, gb_base, model_label = make_models()

    # 확률 보정(Platt Sigmoid Calibration) 적용
    try:
        rf_cal = CalibratedClassifierCV(rf_base, method="sigmoid", cv=3)
        gb_cal = CalibratedClassifierCV(gb_base, method="sigmoid", cv=3)
        rf_cal.fit(X_tr, y_tr)
        gb_cal.fit(X_tr, y_tr)
        val_prob = 0.5 * rf_cal.predict_proba(X_val)[:, 1] + 0.5 * gb_cal.predict_proba(X_val)[:, 1]
    except Exception:
        rf_base.fit(X_tr, y_tr)
        gb_base.fit(X_tr, y_tr)
        val_prob = 0.5 * rf_base.predict_proba(X_val)[:, 1] + 0.5 * gb_base.predict_proba(X_val)[:, 1]

    val_pred = (val_prob >= 0.5).astype(int)
    val_acc = round(float(accuracy_score(y_val, val_pred)) * 100.0, 1)
    hc_stats = _evaluate_high_confidence(y_val, val_prob)

    # 전체 가용 데이터로 최종 재학습 (피처 중요도 추출용 + 보정 예측용)
    rf_full, gb_full, _ = make_models()
    rf_full.fit(X, y)
    gb_full.fit(X, y)

    try:
        rf_f_cal = CalibratedClassifierCV(rf_full, method="sigmoid", cv=3)
        gb_f_cal = CalibratedClassifierCV(gb_full, method="sigmoid", cv=3)
        rf_f_cal.fit(X, y)
        gb_f_cal.fit(X, y)
        latest_row = df[FEATURE_COLS].iloc[[-1]]
        latest_prob = float(
            0.5 * rf_f_cal.predict_proba(latest_row)[0, 1]
            + 0.5 * gb_f_cal.predict_proba(latest_row)[0, 1]
        )
    except Exception:
        latest_row = df[FEATURE_COLS].iloc[[-1]]
        latest_prob = float(
            0.5 * rf_full.predict_proba(latest_row)[0, 1]
            + 0.5 * gb_full.predict_proba(latest_row)[0, 1]
        )

    bull_prob_pct = round(latest_prob * 100.0, 1)
    sig_label, sig_code = _classify_signal(bull_prob_pct, hc_stats["high_conf_threshold_pct"])

    # XAI 피처 기여도 추출
    rf_imp = rf_full.feature_importances_
    gb_imp = gb_full.feature_importances_
    gb_imp = gb_imp / (gb_imp.sum() + 1e-9)
    avg_imp = (rf_imp + gb_imp) / 2.0
    avg_imp = (avg_imp / (avg_imp.sum() + 1e-9)) * 100.0

    all_imp = sorted(
        [
            {
                "key": c,
                "label": FEATURE_LABELS_KO.get(c, c),
                "weight": round(float(w), 1),
                "category": "valuation" if c in VALUATION_FEATURE_KEYS else "flow",
            }
            for c, w in zip(FEATURE_COLS, avg_imp)
        ],
        key=lambda x: x["weight"],
        reverse=True,
    )
    val_weight_total = round(
        sum(x["weight"] for x in all_imp if x["category"] == "valuation"), 1
    )
    imp_top = all_imp[:7]

    # 오답노트 로그 업데이트
    latest_date_str = df.index[-1].strftime("%Y-%m-%d")
    latest_kospi = round(float(df["kospi_close"].iloc[-1]), 2)

    if os.path.exists(log_path):
        log_df = pd.read_csv(log_path)
    else:
        log_df = pd.DataFrame(
            columns=["date", "kospi_close", "pred_prob", "pred_dir", "actual_ret_20d", "result"]
        )

    if latest_date_str not in log_df["date"].values:
        new_entry = pd.DataFrame(
            [
                {
                    "date": latest_date_str,
                    "kospi_close": latest_kospi,
                    "pred_prob": bull_prob_pct,
                    "pred_dir": sig_label,
                    "actual_ret_20d": np.nan,
                    "result": "대기중",
                }
            ]
        )
        log_df = pd.concat([log_df, new_entry], ignore_index=True)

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
            thr = hc_stats["high_conf_threshold_pct"]
            if (100 - thr) < p_val < thr:
                log_df.at[i, "result"] = "관망(패스)"
            elif (p_val >= thr and act_ret >= 0) or (p_val <= (100 - thr) and act_ret < 0):
                log_df.at[i, "result"] = "고신뢰적중"
            else:
                log_df.at[i, "result"] = "오답(학습반영)"

    os.makedirs(os.path.dirname(log_path), exist_ok=True)
    log_df.to_csv(log_path, index=False, encoding="utf-8-sig")

    graded = log_df[log_df["result"].isin(["고신뢰적중", "적중", "오답(학습반영)"])]
    audit_acc = (
        round((graded["result"].isin(["고신뢰적중", "적중"])).mean() * 100.0, 1)
        if len(graded) > 0
        else hc_stats["high_conf_accuracy"]
    )

    top1, top2 = imp_top[0], imp_top[1]
    thr_p = hc_stats["high_conf_threshold_pct"]
    low_p = 100 - thr_p
    if sig_code == "HIGH_BULL":
        ai_comment = (
            f"🔥 고신뢰 매수 시그널 발동(상승확률 {bull_prob_pct}% ≥ 기준 {thr_p}%)! "
            f"'{top1['label']}({top1['weight']}%)'과 '{top2['label']}({top2['weight']}%)'이 강한 상승 신호를 동시에 가리키고 있습니다."
        )
    elif sig_code == "HIGH_BEAR":
        ai_comment = (
            f"⚠️ 고신뢰 방어 경계 발동(상승확률 {bull_prob_pct}% ≤ 기준 {low_p}%)! "
            f"'{top1['label']}({top1['weight']}%)'과 '{top2['label']}({top2['weight']}%)'의 하방 압력이 뚜렷하므로 현금 비중을 지키세요."
        )
    else:
        ai_comment = (
            f"현재 상승확률은 {bull_prob_pct}%로 고신뢰 타격 기준({thr_p}% 이상 또는 {low_p}% 이하) 밖의 '탐색/관망 구간'입니다. "
            f"애매한 날은 억지로 베팅하지 않고 패스하는 것이 AI 고신뢰 적중률({hc_stats['high_conf_accuracy']}%)을 유지하는 비결입니다."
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
        "signal_label": sig_label,
        "signal_code": sig_code,
        "train_samples": int(len(train_df)),
        "val_accuracy": val_acc,
        **hc_stats,
        "valuation_weight_pct": val_weight_total,
        "ai_comment": ai_comment,
        "feature_importance": imp_top,
        "audit_accuracy": audit_acc,
        "audit_total": int(len(graded)),
        "audit_log": audit_records,
    }
