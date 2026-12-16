import csv
import json
import os
import re
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, List, Optional, Tuple

KST = timezone(timedelta(hours=9))

DEFAULT_MODEL_CANDIDATES = [
    "gemini-2.5-flash",
    "gemini-flash-latest",
    "gemini-2.5-flash-lite",
]

SECTOR_LABELS_KO = {
    "all": "전체 TOP 10",
    "semi": "반도체·IT·기판",
    "battery": "2차전지·소재",
    "ind": "방산·전력·자동차",
    "fin": "금융·지주·배당",
    "bio": "바이오·플랫폼·기타",
}

SYSTEM_INSTRUCTION = """당신은 한국 개인 투자자(특히 주식 초보자)를 돕는 '수급 레이더 PRO 일타강사 & 자가학습 코치'입니다.
아래 원칙을 반드시 지키며 지정된 JSON 형식으로만 응답하세요.

[핵심 원칙]
1. 입력 데이터에 있는 수치·종목명·티커·확률·오답노트 이력만 근거로 사용하세요. 입력에 없는 가격·종목·수치를 지어내지 마세요.
2. 초보자도 30초 안에 이해할 수 있도록 전문 용어(외국인 현·선물, 고객예탁금, 신용비율, 일드갭, PER/PBR, S-RIM, 고신뢰 타격 필터 등)를 일상 비유(예: 대기 실탄, 빚투, 확실한 공만 치는 타자)로 쉽게 풀어 쓰세요.
3. 아래 4가지 축을 유기적으로 연결해 입체적으로 브리핑하세요:
   - 시장 수급·거래대금·예탁금·신용·환율·시장 밸류에이션(PER/PBR/일드갭)
   - 관심종목 및 섹터별 TOP 10 적정주가(안전마진·저평가 vs 할증 경계)
   - AI 20거래일 고신뢰 상승확률과 핵심 판단 피처
   - 20거래일 오답노트 검증 이력(적중·오답·관망·대기중)을 반영한 자가학습 교훈
4. 오답노트 코멘트(audit_learning_note)는 실제 채점 이력에 오답이 있으면 어떤 패턴에서 빗나갔는지 반성하고 이번 판단에 보정한 포인트를 제시하세요. 아직 20거래일 만기가 도래하지 않아 대기중(graded=0)이라면 그 사실을 투명하게 알리고, 과거 백테스트 고신뢰 적중률과 현재 관망/타격 기준을 기준으로 어떤 점을 검증 중인지 설명하세요.
5. 무조건 매수·수익 보장과 같은 단정적 표현은 금지하고, 분할 대응·현금 비중·안전마진 확인 중심의 실전 교육 톤을 유지하세요.
6. 한국어 자연스러운 존댓말로 간결하고 가독성 있게 작성하세요."""


def _now_kst_str() -> str:
    return datetime.now(KST).strftime("%Y-%m-%d %H:%M KST")


def _safe_float(val: Any, default: Optional[float] = None) -> Optional[float]:
    if val is None or val == "":
        return default
    try:
        f = float(val)
        if f != f:  # NaN check without math/numpy dependency
            return default
        return f
    except Exception:
        return default


def _clean_text(val: Any, fallback: str, max_len: int = 1200) -> str:
    if not isinstance(val, str):
        return fallback
    text = re.sub(r"\s+", " ", val).strip()
    if not text:
        return fallback
    return text[:max_len]


def _sanitize_error_reason(err: Exception, api_key: str = "") -> str:
    msg = str(err) or err.__class__.__name__
    if api_key:
        msg = msg.replace(api_key, "***")
    msg = re.sub(r"AIza[0-9A-Za-z_\-]{10,}", "***", msg)
    msg = re.sub(r"key=[^&\s]+", "key=***", msg, flags=re.IGNORECASE)
    msg = re.sub(r"\s+", " ", msg).strip()
    return msg[:180]


def _is_quota_error(err: Exception) -> bool:
    txt = (str(err) or "").lower()
    return any(
        k in txt
        for k in [
            "429",
            "resource_exhausted",
            "quota",
            "rate limit",
            "too many requests",
        ]
    )


def _is_auth_error(err: Exception) -> bool:
    txt = (str(err) or "").lower()
    return any(
        k in txt
        for k in [
            "401",
            "403",
            "api_key_invalid",
            "api key not valid",
            "permission_denied",
            "unauthorized",
            "invalid api key",
        ]
    )


def _is_model_not_found_error(err: Exception) -> bool:
    txt = (str(err) or "").lower()
    return any(
        k in txt
        for k in [
            "404",
            "not_found",
            "not found",
            "is not supported for generatecontent",
            "deprecated",
            "retired",
        ]
    )


def _extract_latest_features(feat_df: Any) -> Dict[str, Any]:
    """feat_df(pandas DataFrame 또는 dict)에서 최신 수급·유동성·매크로 피처를 안전 추출"""
    if feat_df is None:
        return {}

    row: Dict[str, Any] = {}
    if isinstance(feat_df, dict):
        row = feat_df
    elif hasattr(feat_df, "iloc") and len(feat_df) > 0:
        try:
            row = feat_df.iloc[-1].to_dict()
        except Exception:
            row = {}

    keys = [
        "kp_foreign",
        "kd_foreign",
        "fut_foreign",
        "kp_inst",
        "kp_pension",
        "f_spot_5d",
        "f_spot_20d",
        "f_spot_60d",
        "f_fut_5d",
        "inst_5d",
        "total_val_tril",
        "val_ma20",
        "val_ma60",
        "val_ratio_20_60",
        "deposit",
        "credit",
        "deposit_5d_diff",
        "deposit_20d_diff",
        "credit_ratio",
        "kp_disp20",
        "usdkrw",
        "usdkrw_5d_chg",
        "us10y",
        "us10y_20d_chg",
        "sp500_20d_ret",
        "kp_per",
        "kp_pbr",
        "yield_gap",
    ]
    out: Dict[str, Any] = {}
    for k in keys:
        v = _safe_float(row.get(k))
        if v is not None:
            out[k] = round(v, 2)
    return out


def _lookup_feature_by_date(feat_df: Any, date_str: str) -> Dict[str, Any]:
    """특정 예측일의 수급·환율·밸류 피처를 feat_df에서 역추적 (오답 원인 분석용)"""
    if feat_df is None or not hasattr(feat_df, "index") or not hasattr(feat_df, "loc"):
        return {}
    try:
        idx_map = {idx.strftime("%Y-%m-%d"): idx for idx in feat_df.index}
        target_idx = idx_map.get(date_str)
        if target_idx is None:
            return {}
        row = feat_df.loc[target_idx]
        if hasattr(row, "iloc") and getattr(row, "ndim", 1) > 1:
            row = row.iloc[-1]
        out = {}
        for k in ["f_spot_5d", "f_fut_5d", "usdkrw_5d_chg", "credit_ratio", "yield_gap", "kp_disp20"]:
            v = _safe_float(row.get(k))
            if v is not None:
                out[k] = round(v, 2)
        return out
    except Exception:
        return {}


def analyze_audit_history(
    audit_log_path: str,
    ai_ml: Dict[str, Any],
    feat_df: Any = None,
) -> Dict[str, Any]:
    """
    20거래일 오답노트 CSV(data/ai_predictions_log.csv) 및 ai_ml.audit_log를 통합 분석해
    적중/오답/관망/대기중 통계와 오답 패턴 힌트를 생성합니다.
    """
    records: List[Dict[str, Any]] = []

    if audit_log_path and os.path.exists(audit_log_path):
        try:
            with open(audit_log_path, "r", encoding="utf-8-sig", newline="") as f:
                reader = csv.DictReader(f)
                for r in reader:
                    d_str = str(r.get("date", "")).strip()
                    if not d_str:
                        continue
                    records.append(
                        {
                            "date": d_str,
                            "kospi_close": _safe_float(r.get("kospi_close")),
                            "pred_prob": _safe_float(r.get("pred_prob"), 50.0),
                            "pred_dir": str(r.get("pred_dir", "")).strip(),
                            "actual_ret_20d": _safe_float(r.get("actual_ret_20d")),
                            "result": str(r.get("result", "")).strip(),
                        }
                    )
        except Exception:
            records = []

    if not records and isinstance(ai_ml.get("audit_log"), list):
        for r in reversed(ai_ml.get("audit_log", [])):
            records.append(
                {
                    "date": str(r.get("date", "")).strip(),
                    "kospi_close": None,
                    "pred_prob": _safe_float(r.get("pred_prob"), 50.0),
                    "pred_dir": str(r.get("pred_dir", "")).strip(),
                    "actual_ret_20d": _safe_float(r.get("actual_ret")),
                    "result": str(r.get("result", "")).strip(),
                }
            )

    hits, misses, passes, pending = [], [], [], []
    for rec in records:
        res = rec.get("result", "")
        if res in ("고신뢰적중", "적중"):
            hits.append(rec)
        elif "오답" in res:
            misses.append(rec)
        elif "관망" in res or "패스" in res:
            passes.append(rec)
        else:
            pending.append(rec)

    graded_total = len(hits) + len(misses)
    hit_rate_pct = (
        round((len(hits) / graded_total) * 100.0, 1)
        if graded_total > 0
        else _safe_float(ai_ml.get("audit_accuracy"), _safe_float(ai_ml.get("high_conf_accuracy"), 0.0))
    )

    recent_misses = []
    bull_false_pos = 0
    bear_false_pos = 0
    for m in misses[-5:]:
        prob = _safe_float(m.get("pred_prob"), 50.0) or 50.0
        act = _safe_float(m.get("actual_ret_20d"), 0.0) or 0.0
        if prob >= 50.0 and act < 0:
            bull_false_pos += 1
        elif prob < 50.0 and act >= 0:
            bear_false_pos += 1
        ctx = _lookup_feature_by_date(feat_df, m["date"])
        recent_misses.append(
            {
                "date": m["date"],
                "pred_prob": prob,
                "pred_dir": m["pred_dir"],
                "actual_ret_20d": act,
                "market_snapshot": ctx,
            }
        )

    recent_hits = [
        {
            "date": h["date"],
            "pred_prob": h["pred_prob"],
            "pred_dir": h["pred_dir"],
            "actual_ret_20d": h["actual_ret_20d"],
        }
        for h in hits[-5:]
    ]

    if graded_total == 0:
        miss_pattern_hint = (
            f"실전 오답노트에 누적 {len(records)}건이 기록되었으며 현재 {len(pending)}건이 "
            f"20거래일 검증 만기를 대기 중입니다. 만기 도래 전까지는 백테스트 고신뢰 기준을 참고합니다."
        )
    elif len(misses) == 0:
        miss_pattern_hint = (
            f"실전 검증 완료 {graded_total}건 중 {len(hits)}건 모두 고신뢰 적중(적중률 {hit_rate_pct}%)을 기록 중이며, "
            f"애매한 날 {len(passes)}건은 관망(패스)으로 리스크를 회피했습니다."
        )
    elif bull_false_pos > bear_false_pos:
        miss_pattern_hint = (
            f"실전 채점 {graded_total}건 중 적중 {len(hits)}건·오답 {len(misses)}건(적중률 {hit_rate_pct}%). "
            f"최근 오답은 상승 신호 이후 되밀린 사례({bull_false_pos}건)가 많아, "
            f"외국인 수급 지속성과 환율 안정 여부를 한 번 더 확인하는 보수적 분할 대응이 필요합니다."
        )
    elif bear_false_pos > bull_false_pos:
        miss_pattern_hint = (
            f"실전 채점 {graded_total}건 중 적중 {len(hits)}건·오답 {len(misses)}건(적중률 {hit_rate_pct}%). "
            f"최근 오답은 방어 경계 이후 빠른 반등 사례({bear_false_pos}건)가 많아, "
            f"밸류에이션 저평가 구간에서는 과도한 공포 매도를 경계해야 합니다."
        )
    else:
        miss_pattern_hint = (
            f"실전 채점 {graded_total}건 중 적중 {len(hits)}건·오답 {len(misses)}건(적중률 {hit_rate_pct}%), "
            f"관망 패스 {len(passes)}건입니다. 단일 지표보다 수급·밸류·환율의 합치를 우선 확인하세요."
        )

    return {
        "total_logged": len(records),
        "graded_total": graded_total,
        "hits": len(hits),
        "misses": len(misses),
        "passes": len(passes),
        "pending": len(pending),
        "hit_rate_pct": round(float(hit_rate_pct or 0.0), 1),
        "recent_misses": recent_misses,
        "recent_hits": recent_hits,
        "recent_pending_dates": [p["date"] for p in pending[-5:]],
        "miss_pattern_hint": miss_pattern_hint,
    }


def build_coach_context(
    *,
    feat_df: Any,
    kpi: Dict[str, Any],
    base_briefing: Dict[str, Any],
    valuation: Dict[str, Any],
    history: Dict[str, Any],
    ai_ml: Dict[str, Any],
    latest_trade_date: str,
    audit_stats: Dict[str, Any],
) -> Dict[str, Any]:
    """Gemini 프롬프트에 전달할 간결하고 구조화된 시장·밸류·AI·오답노트 컨텍스트 생성"""
    latest_feats = _extract_latest_features(feat_df)

    mkt_val = (valuation or {}).get("market", {}) or {}
    stocks = (valuation or {}).get("stocks", []) or []
    watchlist_summary = [
        {
            "name": s.get("name"),
            "ticker": s.get("ticker"),
            "sector": s.get("sector"),
            "price": s.get("price"),
            "fair_price": s.get("fair_price"),
            "upside_pct": s.get("upside_pct"),
            "grade": s.get("grade"),
            "per": s.get("per"),
            "pbr": s.get("pbr"),
            "roe": s.get("roe"),
            "target_per": s.get("target_per"),
            "best_model": s.get("best_model"),
            "model_backtest_hit": s.get("model_backtest_hit"),
        }
        for s in stocks[:10]
    ]

    sec_pack = (valuation or {}).get("ai_undervalued_by_sector", {}) or {}
    by_sector = sec_pack.get("by_sector", {}) or {}
    sector_top_summary: Dict[str, List[Dict[str, Any]]] = {}
    for sk, label in SECTOR_LABELS_KO.items():
        items = by_sector.get(sk, []) or []
        limit = 5 if sk == "all" else 2
        compact = [
            {
                "name": it.get("name"),
                "ticker": it.get("ticker"),
                "sector": it.get("sector", label),
                "price": it.get("price"),
                "fair_price": it.get("fair_price"),
                "upside_pct": it.get("upside_pct"),
                "roe": it.get("roe"),
                "smart_score": it.get("smart_score"),
                "ai_tag": it.get("ai_tag"),
                "best_model": it.get("best_model"),
            }
            for it in items[:limit]
        ]
        if compact:
            sector_top_summary[label] = compact

    top_matches = [
        {
            "period": m.get("period"),
            "title": m.get("title"),
            "similarity": m.get("similarity"),
            "after_3m": m.get("after_3m"),
            "after_6m": m.get("after_6m"),
            "lesson": m.get("lesson"),
        }
        for m in ((history or {}).get("top_matches", []) or [])[:2]
    ]

    return {
        "latest_trade_date": latest_trade_date,
        "kpi": kpi,
        "flow_and_liquidity_features": latest_feats,
        "rule_briefing_baseline": {
            "liquidity_score": base_briefing.get("score"),
            "phase": base_briefing.get("phase"),
            "verdict_title": base_briefing.get("verdict_title"),
            "checklist": base_briefing.get("checklist", []),
        },
        "market_valuation": {
            "kospi_per": mkt_val.get("kospi_per"),
            "kospi_pbr": mkt_val.get("kospi_pbr"),
            "kospi_div": mkt_val.get("kospi_div"),
            "earnings_yield": mkt_val.get("earnings_yield"),
            "us10y": mkt_val.get("us10y"),
            "yield_gap": mkt_val.get("yield_gap"),
            "valuation_score": mkt_val.get("valuation_score"),
            "grade": mkt_val.get("grade"),
        },
        "watchlist_valuations": watchlist_summary,
        "sector_top10_scan": {
            "scanned_universe_count": sec_pack.get("scanned_universe_count", 0),
            "deep_analyzed_count": sec_pack.get("deep_analyzed_count", 0),
            "highlights": sector_top_summary,
        },
        "historical_cycle": {
            "cycle_stage": (history or {}).get("cycle_stage"),
            "cycle_name": (history or {}).get("cycle_name"),
            "top_matches": top_matches,
        },
        "ai_ml_signal": {
            "model_name": (ai_ml or {}).get("model_name"),
            "bull_prob_20d": (ai_ml or {}).get("bull_prob_20d"),
            "signal_label": (ai_ml or {}).get("signal_label"),
            "signal_code": (ai_ml or {}).get("signal_code"),
            "high_conf_threshold_pct": (ai_ml or {}).get("high_conf_threshold_pct"),
            "high_conf_accuracy": (ai_ml or {}).get("high_conf_accuracy"),
            "val_accuracy": (ai_ml or {}).get("val_accuracy"),
            "valuation_weight_pct": (ai_ml or {}).get("valuation_weight_pct"),
            "top_features": ((ai_ml or {}).get("feature_importance", []) or [])[:5],
        },
        "audit_note_20d": audit_stats,
    }


def _build_fallback_pack(
    *,
    kpi: Dict[str, Any],
    base_briefing: Dict[str, Any],
    valuation: Dict[str, Any],
    ai_ml: Dict[str, Any],
    audit_stats: Dict[str, Any],
    status: str,
    fallback_reason: Optional[str],
) -> Dict[str, Any]:
    """Gemini 미사용/오류/할당량 초과 시 기존 규칙·ML 기반 브리핑으로 완벽 폴백"""
    stocks = (valuation or {}).get("stocks", []) or []
    sec_pack = (valuation or {}).get("ai_undervalued_by_sector", {}) or {}
    all_top = (sec_pack.get("by_sector", {}) or {}).get("all", []) or (valuation or {}).get("ai_undervalued", []) or []
    mkt_val = (valuation or {}).get("market", {}) or {}

    # 관심종목 & 섹터 TOP 10 요약 (규칙 기반)
    stock_parts = []
    under_stocks = [s for s in stocks if (_safe_float(s.get("upside_pct"), 0.0) or 0.0) >= 10.0]
    over_stocks = [s for s in stocks if (_safe_float(s.get("upside_pct"), 0.0) or 0.0) <= -10.0]
    if under_stocks:
        top_u = under_stocks[0]
        stock_parts.append(
            f"관심종목 중 '{top_u['name']}'은(는) 적정주가 {int(top_u['fair_price']):,}원 대비 "
            f"{top_u['upside_pct']:+.1f}% 안전마진({top_u['grade']})이 확인됩니다."
        )
    if over_stocks:
        top_o = over_stocks[-1]
        stock_parts.append(
            f"반면 '{top_o['name']}'은(는) 적정가 대비 {abs(float(top_o['upside_pct'])):.1f}% 할증 구간이므로 추격 매수보다 분할·조정 대기가 안전합니다."
        )
    if all_top:
        t1 = all_top[0]
        stock_parts.append(
            f"섹터 TOP 10 스캔 최상위 후보 '{t1['name']}'({t1.get('sector', '국내주식')}, AI {t1.get('smart_score', 0)}점, 여력 {float(t1.get('upside_pct', 0)):+.1f}%)도 함께 참고해 보세요."
        )
    stock_sector_msg = (
        " ".join(stock_parts)
        if stock_parts
        else "관심종목 및 섹터별 TOP 10 적정주가 데이터를 바탕으로 저평가 우량주 중심 분할 대응을 권장합니다."
    )

    # 20거래일 오답노트 학습 코멘트 (규칙 기반)
    thr = int(_safe_float(ai_ml.get("high_conf_threshold_pct"), 68) or 68)
    hc_acc = _safe_float(ai_ml.get("high_conf_accuracy"), 0.0) or 0.0
    bull_prob = _safe_float(ai_ml.get("bull_prob_20d"), 50.0) or 50.0
    sig_code = str(ai_ml.get("signal_code", "NEUTRAL"))
    if audit_stats["graded_total"] == 0:
        audit_note = (
            f"오답노트에 누적 {audit_stats['total_logged']}건이 기록되었으며, 모두 20거래일 사후 검증 대기 중입니다. "
            f"현재 상승확률은 {bull_prob:.1f}%({ai_ml.get('signal_label', '탐색/관망')})로, "
            f"고신뢰 타격 기준({thr}% 이상 또는 {100 - thr}% 이하) 밖의 애매한 날은 억지 베팅을 피하며 실전 표본을 축적하는 단계입니다."
        )
    else:
        audit_note = (
            f"{audit_stats['miss_pattern_hint']} "
            f"(과거 백테스트 고신뢰 적중률 {hc_acc:.1f}%, 현재 상승확률 {bull_prob:.1f}% · 기준 ≥{thr}% / ≤{100 - thr}%)"
        )

    # 초보자 3대 실전 대응 원칙 (규칙 기반)
    score = int(_safe_float(base_briefing.get("score"), 0) or 0)
    dep_tril = _safe_float(kpi.get("deposit_tril"), 0.0) or 0.0
    cred_rat = _safe_float(kpi.get("credit_ratio"), 0.0) or 0.0
    yg = _safe_float(mkt_val.get("yield_gap"), 0.0) or 0.0

    if score >= 75 and sig_code == "HIGH_BULL":
        action_guide = [
            f"유동성 점수 {score}점과 AI 고신뢰 매수({bull_prob:.1f}%)가 맞물린 구간입니다. 저평가 주도주 중심으로 비중을 단계적으로 유지·확대하세요.",
            f"고객예탁금 {dep_tril:.2f}조·신용비율 {cred_rat:.1f}% 흐름을 주간 단위로 점검하며 빚투 과열(35% 이상) 여부를 체크하세요.",
            "한 번에 몰빵하기보다 적정주가 대비 +10% 이상 안전마진이 있는 종목 위주로 2~3회 분할 매수하세요.",
        ]
    elif score < 50 or sig_code == "HIGH_BEAR":
        action_guide = [
            f"유동성 종합 {score}점·AI 확률 {bull_prob:.1f}%로 방망이를 짧게 쥐어야 할 구간입니다. 현금 비중을 먼저 지키세요.",
            "외국인 현·선물 매도가 멈추고 2~3거래일 이상 순매수로 돌아서는지 확인한 뒤 천천히 분할 접근하세요.",
            f"코스피 일드갭({yg:+.2f}%p)과 적정주가 안전마진이 큰 핵심 우량주만 관심목록에 압축해 두고 급락 추격 매수는 피하세요.",
        ]
    else:
        action_guide = [
            f"유동성 {score}점·AI 상승확률 {bull_prob:.1f}%의 탐색 구간입니다. 지수 추격보다 실적과 적정주가 안전마진이 확실한 종목만 선별하세요.",
            f"대기 실탄(예탁금 {dep_tril:.2f}조, 신용비율 {cred_rat:.1f}%)과 외국인 현·선물 쌍끌이 전환 여부를 매일 체크하세요.",
            "고신뢰 타격 기준 밖에서는 관망도 훌륭한 전략입니다. 분할 매수 기준가와 손절/비중 원칙을 미리 정해두세요.",
        ]

    beginner_glossary = [
        {
            "term": f"고객예탁금 {dep_tril:.2f}조 · 신용비율 {cred_rat:.1f}%",
            "easy_explain": "예탁금은 주식 계좌에 대기 중인 '새 실탄', 신용은 증권사에서 빌린 '빚투'입니다. 예탁금이 늘고 신용비율이 35% 아래면 건강한 자금 구조입니다.",
        },
        {
            "term": f"주식-채권 일드갭 {yg:+.2f}%p",
            "easy_explain": "주식의 기대수익률(1/PER)에서 안전자산인 미국 10년 국채금리를 뺀 값입니다. 숫자가 클수록 채권보다 주식이 상대적으로 싸다는 뜻입니다.",
        },
        {
            "term": f"AI 고신뢰 타격 필터 (≥{thr}% / ≤{100 - thr}%)",
            "easy_explain": "야구 타자처럼 애매한 공(관망 구간)은 흘려보내고, 수급·밸류가 한쪽으로 쏠린 확실한 공만 골라 치는 승률 중심 필터입니다.",
        },
    ]

    enriched_briefing = dict(base_briefing)
    enriched_briefing.update(
        {
            "coach_source": "fallback",
            "coach_badge": "규칙·ML 폴백 엔진",
            "coach_model": "rule-ml-fallback",
            "stock_sector_msg": stock_sector_msg,
            "audit_learning_note": audit_note,
            "action_guide": action_guide,
            "beginner_glossary": beginner_glossary,
        }
    )

    enriched_ai_ml = dict(ai_ml)
    enriched_ai_ml.update(
        {
            "coach_source": "fallback",
            "audit_learning_comment": audit_note,
            "audit_stats": {
                "total_logged": audit_stats["total_logged"],
                "graded_total": audit_stats["graded_total"],
                "hits": audit_stats["hits"],
                "misses": audit_stats["misses"],
                "passes": audit_stats["passes"],
                "pending": audit_stats["pending"],
                "hit_rate_pct": audit_stats["hit_rate_pct"],
            },
        }
    )

    return {
        "briefing": enriched_briefing,
        "ai_ml": enriched_ai_ml,
        "gemini_coach": {
            "enabled": False,
            "status": status,
            "engine_label": "규칙·ML 폴백 엔진",
            "model": "rule-ml-fallback",
            "generated_at": _now_kst_str(),
            "fallback_reason": fallback_reason,
            "used_inputs": {
                "watchlist_count": len(stocks),
                "sector_top10_count": len(all_top),
                "audit_logged_count": audit_stats["total_logged"],
                "audit_graded_count": audit_stats["graded_total"],
                "audit_hit_count": audit_stats["hits"],
                "audit_miss_count": audit_stats["misses"],
                "audit_pass_count": audit_stats["passes"],
                "audit_pending_count": audit_stats["pending"],
            },
        },
    }


def _build_user_prompt(context: Dict[str, Any]) -> str:
    ctx_json = json.dumps(context, ensure_ascii=False, indent=2)
    return f"""아래는 '수급 레이더 PRO'가 수집·계산한 오늘의 시장 데이터입니다.
초보 투자자도 바로 이해할 수 있는 일타강사 스타일 브리핑과 20거래일 오답노트 반영 학습형 코멘트를 JSON으로 작성해 주세요.

[출력 JSON 키 설명]
- verdict_title: 오늘 장세를 한 줄로 정리한 임팩트 있는 제목 (25자 내외)
- verdict_msg: 유동성 점수·시장 밸류에이션·AI 확률을 한데 묶은 초보자 핵심 총평 (2~3문장)
- today_msg: 오늘 수급·환율·예탁금·신용 흐름을 일타강사 말투로 쉽게 풀어낸 설명 (2~4문장)
- week_msg: 최근 5일/20일 수급 추세, 100년 사이클 위치, 시장 밸류(PER/PBR/일드갭) 관점의 주간 흐름 정리 (2~4문장)
- stock_sector_msg: 관심종목 적정주가와 섹터별 TOP 10 핵심 종목(저평가 안전마진 vs 할증 경계)을 구체적 종목명·수치와 함께 설명 (2~3문장)
- ai_comment: AI 20거래일 상승확률, 고신뢰 타격 기준, 핵심 판단 피처를 초보자 눈높이로 해석한 코멘트 (2~3문장)
- audit_learning_note: 20거래일 오답노트 검증 이력(적중/오답/관망/대기중)을 반영해 과거 판단에서 배운 점과 이번 전략의 보정 포인트를 정리한 학습형 코멘트 (2~3문장)
- action_guide: 초보자가 오늘 바로 실천할 대응 원칙 3개 (문자열 3개 배열, 각 1~2문장)
- beginner_glossary: 오늘 시황에 등장한 핵심 용어 3개 해설 배열 (각 원소는 {{"term": "용어와 오늘 수치", "easy_explain": "초보자 1문장 비유 설명"}})

[입력 데이터]
{ctx_json}
"""


def _response_json_schema() -> Dict[str, Any]:
    return {
        "type": "OBJECT",
        "properties": {
            "verdict_title": {"type": "STRING"},
            "verdict_msg": {"type": "STRING"},
            "today_msg": {"type": "STRING"},
            "week_msg": {"type": "STRING"},
            "stock_sector_msg": {"type": "STRING"},
            "ai_comment": {"type": "STRING"},
            "audit_learning_note": {"type": "STRING"},
            "action_guide": {
                "type": "ARRAY",
                "items": {"type": "STRING"},
            },
            "beginner_glossary": {
                "type": "ARRAY",
                "items": {
                    "type": "OBJECT",
                    "properties": {
                        "term": {"type": "STRING"},
                        "easy_explain": {"type": "STRING"},
                    },
                    "required": ["term", "easy_explain"],
                },
            },
        },
        "required": [
            "verdict_title",
            "verdict_msg",
            "today_msg",
            "week_msg",
            "stock_sector_msg",
            "ai_comment",
            "audit_learning_note",
            "action_guide",
            "beginner_glossary",
        ],
    }


def _parse_json_payload(raw_text: str) -> Dict[str, Any]:
    if not raw_text or not isinstance(raw_text, str):
        raise ValueError("Gemini 응답 본문이 비어 있습니다.")
    cleaned = raw_text.strip()
    if cleaned.startswith("```"):
        cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
        cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        parsed = json.loads(cleaned)
    except Exception:
        match = re.search(r"\{[\s\S]*\}", cleaned)
        if not match:
            raise ValueError("Gemini 응답에서 유효한 JSON 객체를 찾지 못했습니다.")
        parsed = json.loads(match.group(0))
    if not isinstance(parsed, dict):
        raise ValueError("Gemini JSON 응답 최상위 타입이 객체가 아닙니다.")
    return parsed


def _invoke_gemini_once(
    api_key: str,
    model_id: str,
    prompt: str,
    timeout_sec: int = 35,
) -> Dict[str, Any]:
    """공식 google-genai SDK 우선 호출, SDK 미설치 시 REST API 백업 호출"""
    try:
        from google import genai
        from google.genai import types

        http_opts = types.HttpOptions(timeout=int(timeout_sec * 1000))
        client = genai.Client(api_key=api_key, http_options=http_opts)
        config = types.GenerateContentConfig(
            system_instruction=SYSTEM_INSTRUCTION,
            temperature=0.35,
            max_output_tokens=2048,
            response_mime_type="application/json",
            response_schema=_response_json_schema(),
        )
        response = client.models.generate_content(
            model=model_id,
            contents=prompt,
            config=config,
        )
        raw_text = getattr(response, "text", None)
        if not raw_text and getattr(response, "candidates", None):
            parts = response.candidates[0].content.parts
            raw_text = "".join(getattr(p, "text", "") for p in parts)
        return _parse_json_payload(raw_text or "")
    except ImportError:
        pass

    # Fallback HTTP REST call (no SDK installed locally)
    import urllib.error
    import urllib.request

    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model_id}:generateContent"
    payload = {
        "system_instruction": {"parts": [{"text": SYSTEM_INSTRUCTION}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0.35,
            "maxOutputTokens": 2048,
            "responseMimeType": "application/json",
            "responseSchema": _response_json_schema(),
        },
    }
    body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
    req = urllib.request.Request(
        url,
        data=body,
        headers={
            "Content-Type": "application/json",
            "x-goog-api-key": api_key,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout_sec) as resp:
            resp_json = json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as he:
        err_body = ""
        try:
            err_body = he.read().decode("utf-8", errors="ignore")[:300]
        except Exception:
            pass
        raise RuntimeError(f"HTTP {he.code}: {err_body}") from he

    candidates = resp_json.get("candidates") or []
    if not candidates:
        raise RuntimeError("Gemini REST 응답에 candidates가 없습니다.")
    parts = (candidates[0].get("content") or {}).get("parts") or []
    raw_text = "".join(str(p.get("text", "")) for p in parts)
    return _parse_json_payload(raw_text)


def _call_gemini_with_model_fallback(
    api_key: str,
    prompt: str,
    preferred_model: Optional[str] = None,
    timeout_sec: int = 35,
) -> Tuple[Optional[Dict[str, Any]], Optional[str], str, Optional[str]]:
    """
    Returns: (parsed_dict_or_None, used_model_or_None, status_code, error_reason_or_None)
    """
    candidates: List[str] = []
    env_model = (preferred_model or os.environ.get("GEMINI_MODEL", "")).strip()
    if env_model:
        candidates.append(env_model)
    for m in DEFAULT_MODEL_CANDIDATES:
        if m not in candidates:
            candidates.append(m)

    last_status = "FALLBACK_ERROR"
    last_reason = "알 수 없는 Gemini 호출 오류"

    for idx, model_id in enumerate(candidates):
        try:
            parsed = _invoke_gemini_once(
                api_key=api_key,
                model_id=model_id,
                prompt=prompt,
                timeout_sec=timeout_sec,
            )
            return parsed, model_id, "SUCCESS", None
        except Exception as e:
            clean_reason = _sanitize_error_reason(e, api_key=api_key)
            if _is_auth_error(e):
                return None, None, "FALLBACK_ERROR", f"Gemini API 키 인증 오류: {clean_reason}"
            if _is_quota_error(e):
                last_status = "FALLBACK_QUOTA"
                last_reason = f"Gemini 할당량/호출 한도 초과({model_id}): {clean_reason}"
                if idx < len(candidates) - 1:
                    continue
                return None, None, last_status, last_reason
            if _is_model_not_found_error(e):
                last_status = "FALLBACK_ERROR"
                last_reason = f"모델({model_id}) 미지원: {clean_reason}"
                continue
            last_status = "FALLBACK_ERROR"
            last_reason = f"Gemini 호출 실패({model_id}): {clean_reason}"
            if idx < len(candidates) - 1:
                continue
            return None, None, last_status, last_reason

    return None, None, last_status, last_reason


def _merge_gemini_with_fallback(
    parsed: Dict[str, Any],
    fallback_pack: Dict[str, Any],
    used_model: str,
) -> Dict[str, Any]:
    """Gemini 응답을 검증·정제하고 누락 필드는 기존 규칙·ML 폴백 값으로 보완"""
    fb_briefing = fallback_pack["briefing"]
    fb_ai_ml = fallback_pack["ai_ml"]

    raw_actions = parsed.get("action_guide")
    actions: List[str] = []
    if isinstance(raw_actions, list):
        for item in raw_actions:
            txt = _clean_text(item, "", max_len=240)
            if txt:
                actions.append(txt)
    if len(actions) < 2:
        actions = list(fb_briefing["action_guide"])
    else:
        actions = actions[:3]

    raw_glossary = parsed.get("beginner_glossary")
    glossary: List[Dict[str, str]] = []
    if isinstance(raw_glossary, list):
        for g in raw_glossary:
            if not isinstance(g, dict):
                continue
            term = _clean_text(g.get("term"), "", max_len=90)
            exp = _clean_text(g.get("easy_explain"), "", max_len=260)
            if term and exp:
                glossary.append({"term": term, "easy_explain": exp})
    if not glossary:
        glossary = list(fb_briefing["beginner_glossary"])
    else:
        glossary = glossary[:3]

    audit_note = _clean_text(
        parsed.get("audit_learning_note"),
        fb_briefing["audit_learning_note"],
        max_len=700,
    )

    merged_briefing = dict(fb_briefing)
    merged_briefing.update(
        {
            "verdict_title": _clean_text(parsed.get("verdict_title"), fb_briefing["verdict_title"], max_len=80),
            "verdict_msg": _clean_text(parsed.get("verdict_msg"), fb_briefing["verdict_msg"], max_len=700),
            "today_msg": _clean_text(parsed.get("today_msg"), fb_briefing["today_msg"], max_len=750),
            "week_msg": _clean_text(parsed.get("week_msg"), fb_briefing["week_msg"], max_len=750),
            "stock_sector_msg": _clean_text(
                parsed.get("stock_sector_msg"), fb_briefing["stock_sector_msg"], max_len=750
            ),
            "audit_learning_note": audit_note,
            "action_guide": actions,
            "beginner_glossary": glossary,
            "coach_source": "gemini",
            "coach_badge": f"Gemini 일타강사 ({used_model})",
            "coach_model": used_model,
        }
    )

    merged_ai_ml = dict(fb_ai_ml)
    merged_ai_ml.update(
        {
            "ai_comment": _clean_text(parsed.get("ai_comment"), fb_ai_ml["ai_comment"], max_len=700),
            "audit_learning_comment": audit_note,
            "coach_source": "gemini",
        }
    )

    meta = dict(fallback_pack["gemini_coach"])
    meta.update(
        {
            "enabled": True,
            "status": "SUCCESS",
            "engine_label": "Gemini 일타강사 코치",
            "model": used_model,
            "generated_at": _now_kst_str(),
            "fallback_reason": None,
        }
    )

    return {
        "briefing": merged_briefing,
        "ai_ml": merged_ai_ml,
        "gemini_coach": meta,
    }


def generate_gemini_learning_briefing(
    *,
    feat_df: Any = None,
    kpi: Dict[str, Any],
    base_briefing: Dict[str, Any],
    valuation: Dict[str, Any],
    history: Dict[str, Any],
    ai_ml: Dict[str, Any],
    latest_trade_date: str,
    audit_log_path: str = "data/ai_predictions_log.csv",
    api_key: Optional[str] = None,
    model_name: Optional[str] = None,
    timeout_sec: int = 35,
) -> Dict[str, Any]:
    """
    수급·예탁금·신용·시장밸류·관심종목/섹터 TOP 10·AI 고신뢰 상승확률·20거래일 오답노트 이력을 통합해
    Gemini API 기반 학습형 일타강사 브리핑을 생성합니다.
    GEMINI_API_KEY가 없거나 오류/할당량 제한이 발생해도 예외를 던지지 않고 기존 규칙·ML 기반 브리핑으로 자동 폴백합니다.
    """
    audit_stats = analyze_audit_history(audit_log_path=audit_log_path, ai_ml=ai_ml, feat_df=feat_df)

    resolved_key = (
        api_key
        if api_key is not None
        else (os.environ.get("GEMINI_API_KEY") or os.environ.get("GOOGLE_API_KEY") or "")
    ).strip()

    if not resolved_key:
        print("  · [Gemini 코치] GEMINI_API_KEY 미설정 → 기존 규칙·ML 기반 브리핑으로 자동 폴백합니다.")
        return _build_fallback_pack(
            kpi=kpi,
            base_briefing=base_briefing,
            valuation=valuation,
            ai_ml=ai_ml,
            audit_stats=audit_stats,
            status="FALLBACK_NO_KEY",
            fallback_reason="GEMINI_API_KEY 미설정",
        )

    fallback_pack = _build_fallback_pack(
        kpi=kpi,
        base_briefing=base_briefing,
        valuation=valuation,
        ai_ml=ai_ml,
        audit_stats=audit_stats,
        status="FALLBACK_ERROR",
        fallback_reason=None,
    )

    try:
        context = build_coach_context(
            feat_df=feat_df,
            kpi=kpi,
            base_briefing=base_briefing,
            valuation=valuation,
            history=history,
            ai_ml=ai_ml,
            latest_trade_date=latest_trade_date,
            audit_stats=audit_stats,
        )
        prompt = _build_user_prompt(context)
        parsed, used_model, status, reason = _call_gemini_with_model_fallback(
            api_key=resolved_key,
            prompt=prompt,
            preferred_model=model_name,
            timeout_sec=timeout_sec,
        )
        if parsed and used_model and status == "SUCCESS":
            print(f"  · [Gemini 코치] 학습형 일타강사 브리핑 생성 완료 (모델: {used_model})")
            return _merge_gemini_with_fallback(parsed, fallback_pack, used_model)

        print(f"  · [Gemini 코치] 호출 실패로 기존 규칙·ML 브리핑 자동 폴백 ({status}: {reason})")
        fallback_pack["gemini_coach"]["status"] = status
        fallback_pack["gemini_coach"]["fallback_reason"] = reason
        return fallback_pack
    except Exception as e:
        safe_reason = _sanitize_error_reason(e, api_key=resolved_key)
        print(f"  · [Gemini 코치] 예기치 못한 오류로 자동 폴백: {safe_reason}")
        fallback_pack["gemini_coach"]["status"] = "FALLBACK_ERROR"
        fallback_pack["gemini_coach"]["fallback_reason"] = safe_reason
        return fallback_pack
