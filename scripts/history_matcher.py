import numpy as np
import pandas as pd

# 미국 100년 매크로 사이클 + 한국 증시 역대 변곡점 구조화 DB
# 벡터 5차원: [외국인/스마트머니 수급(-2~+2), 거래대금 에너지(-2~+2), 대기유동성/예탁금(-2~+2), 금리·환율 압박(-2~+2, 음수일수록 압박), 과열/조정 위치(-2~+2)]
HISTORICAL_REGIMES = [
    {
        "id": "kr_2020_liq",
        "period": "2020년 4월~6월",
        "region": "한국/글로벌",
        "title": "팬데믹 직후 초대형 유동성 장세 초입",
        "vector": [0.8, 2.0, 2.0, 1.5, -1.2],
        "summary": "급락 직후 고객예탁금이 사상 최대로 급증하고 거래대금이 폭발하며 대세상승장이 시작된 구간.",
        "match_point": "예탁금 실탄이 역대급으로 쌓인 상태에서 시장 변동성이 진정되며 자금이 주식시장으로 대거 이동.",
        "after_3m": "+18.4%",
        "after_6m": "+34.2%",
        "after_12m": "+66.5%",
        "lesson": "예탁금이 탄탄하게 받쳐주는 장세에서는 단기 급락이 곧 중기 대세상승의 발판이 되었습니다."
    },
    {
        "id": "kr_2003_bull",
        "period": "2003년 5월~7월",
        "region": "한국",
        "title": "외국인 쌍끌이 전환 & 4년 대세상승 초입",
        "vector": [1.9, 1.2, 0.9, 0.8, -0.8],
        "summary": "카드채 위기와 지정학 공포를 뚫고 외국인이 현·선물 동반 순매수로 전환하며 장기 랠리 출발.",
        "match_point": "외국인 20일 누적 수급이 플러스로 돌아서며 거래대금 20일선이 60일선을 상향 돌파.",
        "after_3m": "+16.2%",
        "after_6m": "+27.5%",
        "after_12m": "+31.8%",
        "lesson": "외국인의 현물·선물 동반 순매수 전환은 한국 증시 중기 추세의 가장 강력한 신호였습니다."
    },
    {
        "id": "us_2000_tech_shake",
        "period": "2000년 4월 / 2024년 8월형",
        "region": "미국 100년/글로벌",
        "title": "테크·AI 과열 경계 및 급격한 디레버리징 쇼크",
        "vector": [-1.8, 1.1, 0.6, -0.7, 1.3],
        "summary": "AI·IT 투자 수익성 및 자금조달 우려가 불거지며 외국인·기관이 대형 기술주 위주로 단기 투매.",
        "match_point": "대기 자금(예탁금)은 풍부하지만 외국인이 연속 순매도하며 지수가 20일선을 크게 하회하는 급락 쇼크.",
        "after_3m": "-4.5% ~ +8.2% (변동성 장세)",
        "after_6m": "+11.4% (옥석 가리기)",
        "after_12m": "실적 검증주 중심 재편",
        "lesson": "테크 버블 경계 급락 직후에는 지수 전체보다 현금흐름과 실적이 확실한 소수 주도주로 자금이 재집중됩니다."
    },
    {
        "id": "kr_2009_rebound",
        "period": "2009년 3월~5월",
        "region": "한국/글로벌",
        "title": "금융위기 바닥 탈출 & 차화정 랠리 서막",
        "vector": [1.7, 1.5, 1.3, 1.0, -1.6],
        "summary": "환율이 정점을 찍고 안정화되면서 외국인이 한국 증시로 대규모 복귀, 거래대금과 예탁금이 동반 급증.",
        "match_point": "원/달러 환율 하락 안정과 외국인 현물 대규모 유입이 동시에 맞물린 교과서적 바닥 탈출.",
        "after_3m": "+22.1%",
        "after_6m": "+38.9%",
        "after_12m": "+45.2%",
        "lesson": "환율 안정 + 외국인 복귀 조합이 확인되면 공포 속에서도 과감히 추세를 타는 전략이 유효했습니다."
    },
    {
        "id": "kr_2017_semi",
        "period": "2017년 1월~4월",
        "region": "한국",
        "title": "반도체 슈퍼사이클 & 6년 박스피 돌파",
        "vector": [1.6, 0.9, 0.8, 0.6, 0.5],
        "summary": "메모리 반도체 업황 폭증과 함께 외국인이 IT 대형주를 집중 매수하며 장기 박스권 상단을 돌파.",
        "match_point": "신용 과열 없이 외국인이 꾸준히 현물을 흡수하며 지수를 계단식으로 끌어올린 실적 장세.",
        "after_3m": "+10.8%",
        "after_6m": "+16.7%",
        "after_12m": "+21.4%",
        "lesson": "빚투(신용비율)가 낮고 외국인이 조용히 20일·60일 누적 매수를 쌓을 때 가장 건강한 상승장이 나옵니다."
    },
    {
        "id": "us_1982_volcker",
        "period": "1982년 8월 (미국 100년 사이클)",
        "region": "미국 100년",
        "title": "볼커 긴축 종료 & 18년 초장기 강세장 개막",
        "vector": [1.4, 1.6, 1.2, 1.8, -1.4],
        "summary": "고금리 공포가 정점을 통과하며 채권금리가 꺾이고, 시중 대기 유동성이 주식시장으로 대거 유입.",
        "match_point": "금리 피크아웃(고점 통과)과 거래량 폭발이 결합되며 장기 약세장을 끝낸 역사적 변곡점.",
        "after_3m": "+24.3%",
        "after_6m": "+36.8%",
        "after_12m": "+58.1%",
        "lesson": "100년 역사상 가장 강력한 대세상승장은 언제나 '긴축 우려 완화 + 거래대금 폭발'에서 시작되었습니다."
    },
    {
        "id": "kr_2022_tightening",
        "period": "2022년 6월~9월",
        "region": "한국/글로벌",
        "title": "미 연준 자이언트스텝 긴축 & 유동성 수축기",
        "vector": [-1.7, -1.6, -1.5, -1.8, -1.1],
        "summary": "미 국채금리 급등과 강달러 쇼크 속에 외국인 이탈, 거래대금 급감, 고객예탁금 감소가 동시 발생.",
        "match_point": "외국인 연속 매도 + 거래대금 20일선 역배열 + 예탁금 유출의 3중 악재.",
        "after_3m": "-9.8%",
        "after_6m": "-3.2%",
        "after_12m": "+6.5%",
        "lesson": "거래대금과 예탁금이 동시에 줄어드는 유동성 수축기에는 섣부른 물타기보다 현금 확보가 최선입니다."
    },
    {
        "id": "kr_2011_euro",
        "period": "2011년 8월 (유럽 재정위기 쇼크)",
        "region": "한국/글로벌",
        "title": "대외 신용 공포발 외국인 대규모 단기 투매",
        "vector": [-2.0, 0.8, 0.7, -1.0, -1.5],
        "summary": "미국 신용등급 강등 및 유럽 재정 우려로 외국인이 단기간 수조 원을 투매하며 사이드카·급락 발생.",
        "match_point": "국내 펀더멘털 대비 과도한 대외 불안으로 외국인 현물 매도가 집중되며 단기 패닉 셀링 출현.",
        "after_3m": "+4.8%",
        "after_6m": "+12.3%",
        "after_12m": "+9.7%",
        "lesson": "대외 공포발 사이드카 급락 직후에는 1~2주간 이중 바닥(W자)을 다지며 외국인 매도가 멈추는 시점이 핵심 매수 급소였습니다."
    },
    {
        "id": "us_1929_1930_trap",
        "period": "1929~1930년 / 2008년 5월 (100년 사이클)",
        "region": "미국 100년",
        "title": "유동성 없는 기술적 반등 (베어마켓 랠리 주의)",
        "vector": [-0.9, -1.1, -0.8, -0.9, 0.7],
        "summary": "신용(레버리지) 부담이 해소되지 않고 거래대금이 줄어드는 가운데 지수만 단기 반등한 속임수 구간.",
        "match_point": "거래대금 20일선이 60일선 아래에서 꺾여 있는데 단기 반등만 나오는 취약한 수급 구조.",
        "after_3m": "-15.4%",
        "after_6m": "-26.0%",
        "after_12m": "-34.2%",
        "lesson": "100년 증시 역사에서 '거래대금과 신규 예탁금이 없는 반등'은 가장 위험한 함정이었습니다."
    }
]


def _clip(val, lo=-2.0, hi=2.0):
    return float(max(lo, min(hi, val)))


def compute_current_vector(f):
    """현재 시장 지표들을 -2 ~ +2 스케일 5차원 벡터로 정규화"""
    latest = f.iloc[-1]

    # 1. 외국인/스마트머니 수급 (5일 + 20일 가중)
    f5 = float(latest["f_spot_5d"]) if pd.notna(latest["f_spot_5d"]) else 0.0
    f20 = float(latest["f_spot_20d"]) if pd.notna(latest["f_spot_20d"]) else 0.0
    v_flow = _clip((f5 / 15000.0) * 1.2 + (f20 / 35000.0) * 0.8)

    # 2. 거래대금 에너지 (20일선 / 60일선 비율)
    vr = float(latest["val_ratio_20_60"]) if pd.notna(latest["val_ratio_20_60"]) else 1.0
    v_vol = _clip((vr - 1.0) * 6.0)

    # 3. 대기 유동성 (예탁금 20일 증감 + 신용비율 건전성)
    dep20 = float(latest["deposit_20d_diff"]) if pd.notna(latest["deposit_20d_diff"]) else 0.0
    cred = float(latest["credit_ratio"]) if pd.notna(latest["credit_ratio"]) else 30.0
    v_liq = _clip((dep20 / 40000.0) * 1.5 + (32.0 - cred) * 0.08)

    # 4. 금리·환율 우호도 (환율 하락/안정이면 +, 급등이면 -)
    usd5 = float(latest["usdkrw_5d_chg"]) if pd.notna(latest["usdkrw_5d_chg"]) else 0.0
    us10_20 = float(latest["us10y_20d_chg"]) if pd.notna(latest["us10y_20d_chg"]) else 0.0
    v_macro = _clip((-usd5 / 20.0) * 1.1 + (-us10_20 / 0.35) * 0.9)

    # 5. 지수 이격도 (20일선 대비 과열/과매도)
    disp20 = float(latest["kp_disp20"]) if pd.notna(latest["kp_disp20"]) else 0.0
    v_pos = _clip(disp20 / 4.5)

    return np.array([v_flow, v_vol, v_liq, v_macro, v_pos])


def match_historical_regimes(f):
    """현재 시장 벡터와 과거 100년/한국 변곡점 DB 간 코사인+거리 하이브리드 유사도 계산"""
    cur_vec = compute_current_vector(f)
    results = []

    for r in HISTORICAL_REGIMES:
        ref_vec = np.array(r["vector"], dtype=float)
        # 코사인 유사도 (-1~1) + 유클리드 근접도 결합 -> 0~99% 직관적 유사도
        norm_prod = np.linalg.norm(cur_vec) * np.linalg.norm(ref_vec)
        cos_sim = float(np.dot(cur_vec, ref_vec) / norm_prod) if norm_prod > 1e-6 else 0.0
        dist = float(np.linalg.norm(cur_vec - ref_vec))
        dist_sim = max(0.0, 1.0 - dist / 6.5)

        hybrid = ((cos_sim + 1.0) / 2.0) * 0.65 + dist_sim * 0.35
        sim_pct = round(min(96.0, max(35.0, hybrid * 100.0)), 1)

        item = dict(r)
        item["similarity"] = sim_pct
        del item["vector"]
        results.append(item)

    results.sort(key=lambda x: x["similarity"], reverse=True)
    top3 = results[:3]

    # 현재 100년 유동성 사이클 4단계 위치 판정
    v_flow, v_vol, v_liq, v_macro, v_pos = cur_vec
    if v_liq > 0.3 and v_flow > 0.3 and v_vol > 0:
        cycle_stage = 2
        cycle_name = "2단계: 유동성 대세상승 초입"
        cycle_desc = "풍부한 대기 자금과 외국인 수급이 맞물리며 밸류에이션이 확장되는 최적의 매수 국면입니다."
    elif v_flow > 0 and v_pos > 0.7:
        cycle_stage = 3
        cycle_name = "3단계: 실적 장세 / 과열 경계"
        cycle_desc = "지수가 추세 상단에 올라선 구간으로, 주도주 집중과 리스크 관리가 동시에 필요합니다."
    elif v_liq > 0.2 and v_flow < -0.5:
        cycle_stage = 1
        cycle_name = "1단계: 변동성 충격 / 바닥 다지기"
        cycle_desc = "대기 실탄(예탁금)은 남아 있으나 외국인 투매로 단기 공포가 극대화된 구간입니다. 매도 진정 시 강력한 반등 에너지가 응축됩니다."
    else:
        cycle_stage = 4
        cycle_name = "4단계: 유동성 수축 / 방어 구간"
        cycle_desc = "시장 유동성과 메이저 수급이 동반 위축된 방어 국면입니다. 현금 비중을 최우선으로 지키는 시기입니다."

    return {
        "cycle_stage": cycle_stage,
        "cycle_name": cycle_name,
        "cycle_desc": cycle_desc,
        "current_axes": {
            "외국인 수급": round(float(v_flow), 2),
            "거래대금 에너지": round(float(v_vol), 2),
            "예탁금 실탄": round(float(v_liq), 2),
            "환율·금리 환경": round(float(v_macro), 2),
            "지수 이격 위치": round(float(v_pos), 2),
        },
        "top_matches": top3,
    }
