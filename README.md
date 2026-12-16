# 📡 수급 레이더 PRO v2.9

- **4탭 통합 대시보드 (브리핑 · 수급·차트 · 적정주가 · 역사·AI):** 시장 유동성·수급, 밸류에이션, 역사적 유사국면, 고신뢰 AI 자가학습을 한 화면에서 확인합니다.
- **상장 전수 1차 스캔 → 섹터별 3년 AI 정밀분석 → 섹터별 TOP 10:** 코스피·코스닥 상장 전 종목 고속 필터 후 섹터별 3년 PER·백테스트 가중치를 분석해 **섹터별 TOP 10**만 깔끔하게 보여줍니다.
- **Gemini API 학습형 일타강사 브리핑 엔진 (`scripts/gemini_coach.py`):** 시장 수급·예탁금·신용·밸류에이션, 관심종목 및 섹터별 TOP 10 적정주가, AI 고신뢰 상승확률, 20거래일 오답노트 검증 이력을 통합해 초보자도 이해하기 쉬운 일타강사 스타일 브리핑과 오답노트 반영 학습형 코멘트를 생성합니다.
- **무중단 자동 폴백:** `GEMINI_API_KEY` 미설정, API 오류, 할당량 제한 발생 시에도 파이프라인이 중단되지 않고 기존 규칙·ML 기반 브리핑으로 자동 폴백합니다.

## GitHub Secrets 설정 (`GEMINI_API_KEY`)
1. 저장소 **Settings → Secrets and variables → Actions → Repository secrets**에서 `GEMINI_API_KEY`를 추가합니다.
2. (선택) 특정 Gemini 모델을 고정하려면 **Variables** 탭에 `GEMINI_MODEL` (예: `gemini-2.5-flash`)을 추가할 수 있습니다.
3. **Actions → Daily Market Flow & AI Update → Run workflow**로 즉시 실행해 동작을 검증합니다.
