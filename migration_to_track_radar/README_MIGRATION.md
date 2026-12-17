# 적정주가 기능 → `추적 레이더(track-radar)` 이관 가이드

수급 레이더 PRO(`stock-money`)에 있던 **개별 종목 적정주가 · 목표 PER · 섹터별 TOP 10 · 즉석 계산기 · 전략 토글** 기능을 신규 번외 앱 `track-radar`로 오류 없이 옮기기 위해 추출한 독립 번들입니다.

---

## 1. 번들 파일 구성

| 파일명 | 역할 |
| --- | --- |
| `valuation_engine.py` | 수급 레이더(`engine.py`, `run_all.py`) 의존성을 제거한 단독 실행 Python 적정주가 엔진 (CLI + 모듈 import 모두 지원) |
| `watchlist.json` | 현재 등록된 관심종목 5개(`대덕전자`, `포스코퓨처엠`, `삼성전자`, `SK하이닉스`, `현대차`) 및 기본 요구수익률(`8.5%`) |
| `valuation_ui_snippet.js` | 프론트엔드 3대 적정주가 계산식(`computeFairPriceClient`), 관심종목 카드/목표 PER 수정/초기화, 섹터 TOP 10 스캔·실시간 시세 반영·`+ 담기`, 즉석 계산기, 단기 스윙/중기 보유 토글 로직 + HTML/CSS 템플릿 |
| `README_MIGRATION.md` | 이관 시 필요한 데이터 필드, 수식 요약, 의존성 및 주의사항 안내서 |

---

## 2. 필요한 데이터 필드 정의

### 2-1. 종목 단위 입력/출력 필드 (`valuation.stocks[]`)

| 필드 | 타입 | 필수 여부 | 설명 |
| --- | --- | --- | --- |
| `ticker` | `string` (6자리) | 필수 | 종목코드 (예: `"005930"`). 숫자 입력 시 6자리 zero-padding 처리 |
| `name` | `string` | 필수 | 종목명 |
| `sector` | `string` | 선택 | 섹터/업종 표시 라벨 (기본 `"국내주식"`) |
| `price` | `number` | 필수 | 현재가(원) |
| `chg_pct` | `number` | 선택 | 전일 대비 등락률(%) |
| `eps` | `number` | 필수* | 주당순이익(원). `price / per`로 보완 가능 |
| `bps` | `number` | 필수* | 주당순자산(원). `price / pbr`로 보완 가능 |
| `roe` | `number` | 선택 | 자기자본이익률(%). 미입력 시 `(eps / bps) * 100`으로 자동 산출 (`-20% ~ 35%` 클램핑) |
| `per`, `pbr`, `div` | `number` | 선택 | 현재 PER(배), PBR(배), 배당수익률(%) |
| `target_per` | `number \| "auto"` | 선택 | `"auto"` 시 최근 3년 일봉 PER 중앙값(상하위 10% 절사) + 연간 재무 PER 중앙값 평균으로 자동 학습 |
| `required_return_pct` | `number` | 선택 | 요구수익률(할인율, 기본 `8.5%`, 최소 `4.0%`) |
| `hist_df` | `DataFrame` | 선택(백테스트용) | 최근 3년 일봉(`종가`, `EPS`, `BPS`, `PER`) — 120거래일 이상 확보 시 3대 모델 가중치 자동 최적화 수행 |
| `weights_pct` | `object` | 출력 | `{ srim, per, pbr }` 가중치(%) — 기본 `{ srim: 45, per: 35, pbr: 20 }` |

\* `eps` 또는 `bps` 중 최소 하나는 양수여야 모델 계산이 가능합니다.

### 2-2. 시장 밸류에이션 입력 필드 (`evaluate_market_valuation`)

`pandas.DataFrame`(마지막 행) 또는 일반 `dict`로 전달 가능:
- `kp_per` (코스피 PER), `kp_pbr` (코스피 PBR), `kp_div` (배당수익률 %), `us10y` (미국채 10년물 금리 %)

---

## 3. 핵심 적정주가 산출 수식 요약

할인율 $r = \max(4.0, \text{req\_return\_pct}) / 100$, 자기자본이익률 $\text{ROE} = \text{roe\_pct} / 100$, 초과이익 지속계수 $w = 0.8$ 기준:

1. **S-RIM 모델 (`srim_price`)**
   - 중립치: $\text{ROE} > r$이면 $\text{BPS} + \text{BPS}\cdot\frac{\text{ROE}-r}{r}$, 아니면 $\text{BPS}\cdot\left(1 + \frac{\text{ROE}-r}{1.5r}\right)$
   - 보수치: $\text{BPS} + \text{BPS}\cdot\frac{(\text{ROE}-r)\cdot w}{1 + r - w}$
   - 최종 S-RIM: $\max\left(0.45\cdot\text{BPS},\; \frac{\text{중립치}+\text{보수치}}{2}\right)$
2. **목표 PER 모델 (`per_price`)**
   - $\text{EPS} > 0$이면 $\text{EPS} \times \text{target\_per}$, 적자($\text{EPS} \le 0$)면 `0` (가중 평균에서 제외)
3. **PBR-ROE 모델 (`pbr_price`)**
   - 적정 PBR: $\text{ROE} > 0$이면 $\text{clamp}(\text{ROE}/r,\; 0.5,\; 3.5)$, 아니면 `0.7`
   - 최종 PBR-ROE: $\text{BPS} \times \text{적정 PBR}$
4. **3대 모델 통합 적정주가 (`fair_price`) & 3년 가중치 자가학습**
   - 유효값(0 초과)만 가중 평균 후 10원 단위 반올림
   - 기본 가중치 `(S-RIM 45%, PER 35%, PBR-ROE 20%)`
   - 3년 일봉 시계열이 있으면 8개 후보 조합(`WEIGHT_CANDIDATES`)을 60거래일 후 실제 수익률과 대조해 목적함수 $\text{방향적중률} - 0.45\cdot\text{평균 로그오차}$가 최대인 조합 선택
5. **상승여력 및 등급 판정 (`upside_pct`, `grade`)**
   - $\text{upside\_pct} = \left(\frac{\text{fair\_price}}{\text{price}} - 1\right)\times 100$
   - `EPS ≤ 0`: `적자주의(FAIL)` / `≥ +25%`: `초저평가(PASS)` / `≥ +10%`: `저평가(PASS)` / `-10% ~ +10%`: `적정구간(WARN)` / `< -10%`: `고평가경계(FAIL)`
6. **섹터 TOP 10 `smart_score` (5~99점)**
   - `35 + clamp(upside_pct * 0.85, -30, 60) + clamp((roe - 8) * 0.9, -10, 20) + clamp((hit_rate - 60) * 0.8, 0, 20)`
7. **단기 스윙 vs 중기 보유 전략 토글**
   - `short` (`⚡ 단기 스윙`): 5~15일 · 수급 70 : 밸류 30 (적정가 괴리 + 단기 수급·이격·변동성 체크)
   - `mid` (`🏛️ 중기 보유`): 20~60일 · 수급 30 : 밸류 70 (안전마진 + ROE·3년 모델 가중치 중심)

---

## 4. `track-radar` 단독 실행 및 통합 방법

### 백엔드 (Python)
```bash
# 관심종목 + 섹터별 TOP 10 전체 생성
python valuation_engine.py --watchlist watchlist.json --out data/valuation_data.json

# 관심종목만 빠르게 생성 (전수 스캔 생략)
python valuation_engine.py --watchlist watchlist.json --skip-scan --out data/valuation_data.json
```

외부 API 호출 없이 자체 수집한 재무 수치로만 계산할 때는 `evaluate_single_stock_metrics(...)`를 직접 import해 사용할 수 있습니다.

### 프론트엔드 (HTML/JS)
1. `valuation_ui_snippet.js`의 `VALUATION_UI_CSS`와 `VALUATION_TAB_HTML`을 `track-radar` 페이지에 삽입합니다.
2. `valuation_data.json`을 fetch한 뒤 `initTrackRadarValuation(json)`을 호출합니다.

---

## 5. 이관 시 주의할 의존성 체크리스트

1. **Python 패키지 의존성**
   - 필수: `numpy`, `pandas`, `requests`
   - 섹터별 전수 스캔(`scan_ai_undervalued_by_sector`) 사용 시 추가 필요: `beautifulsoup4`
2. **브라우저 CORS 및 네이버 API 제약**
   - `valuation_ui_snippet.js`는 브라우저에서 직접 `polling.finance.naver.com`, `m.stock.naver.com` API를 호출합니다.
   - 브라우저 환경/네트워크 정책에 따라 CORS가 차단될 수 있으므로, **정기 시세·재무 스냅샷은 GitHub Actions(`valuation_engine.py`)로 JSON 생성**하고 브라우저 실시간 호출은 실패 시 자동 폴백(`buildFallbackStockCard`)되도록 유지하는 구성을 권장합니다.
3. **`localStorage` 키 충돌 방지**
   - `valuation_ui_snippet.js`에서는 이미 `trackradar_*` 접두사로 분리해 두었습니다(`trackradar_watchlist_v1`, `trackradar_saved_valuations_v1`, `trackradar_strategy_mode_v1`). 기존 수급 레이더 사용자 데이터를 승계할 필요가 있다면 초기 마이그레이션 코드로 `flowradar_watchlist_v28`을 읽어 복사하세요.
4. **CSS 커스텀 프로퍼티(테마 변수)**
   - 스니펫 CSS는 `:root`에 `--bg`, `--card`, `--card-2`, `--border`, `--text`, `--muted`, `--accent`, `--violet` 및 공통 `.card`, `.card-title`, `.pill`, `.pill-bull/.pill-warn/.pill-fail/.pill-val/.pill-neutral`, `.strategy-bar/.strategy-seg/.strategy-btn/.strategy-ribbon/.mode-callout` 스타일이 정의되어 있다고 가정합니다.
5. **대덕전자(`353200`) 상단 고정 로직**
   - `orderCardsWithAnchor(cards, '353200')`가 대덕전자를 카드 최상단에 고정합니다. `track-radar`에서 상승여력순 등 자유 정렬을 원하면 두 번째 인자를 `null`로 바꾸거나 함수 호출을 제거하세요.
