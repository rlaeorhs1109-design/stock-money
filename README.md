# 📡 수급 레이더 PRO (상용화 완성 패키지)

외국인 현·선물 일별 수급, 고객예탁금·거래대금 기반 대세상승 유동성 판독, 미국 100년·한국 역대 변곡점 유사국면 비교, 그리고 LightGBM + RandomForest 자가학습 AI 오답노트까지 탑재된 **무인 자동화 모바일 PWA 웹앱**입니다.

## 📁 폴더 구조
- `index.html`, `manifest.json`, `sw.js`, `icon.svg`: 스마트폰 홈 화면에 앱처럼 설치되는 PWA 프론트엔드
- `scripts/engine.py`: KRX 수급(코스피·코스닥·선물), 네이버 예탁금·신용, 환율·미국채 수집 + 일타강사 브리핑
- `scripts/history_matcher.py`: 미국 100년 매크로 & 한국 증시 역대 변곡점 유사도 매칭 엔진
- `scripts/ml_engine.py`: LightGBM + RandomForest 자가학습 & 20일 뒤 자동 채점(오답노트) 엔진
- `scripts/run_all.py`: 전체 파이프라인 통합 실행기
- `.github/workflows/daily_update.yml`: 평일 오후 4시 30분(KST) GitHub 클라우드 무인 자동 업데이트

## 🚀 5분 만에 GitHub 배포 & 스마트폰 앱 설치하기

### 1. GitHub 저장소 생성 및 업로드
1. GitHub에 새 Public 저장소(예: `flow-radar-pro`)를 만듭니다.
2. 압축을 푼 모든 파일과 폴더(`.github` 폴더 포함!)를 저장소에 업로드(Commit)합니다.

### 2. GitHub Actions 쓰기 권한 켜기 (자동 업데이트 필수)
1. 저장소 상단 **Settings** → 좌측 **Actions** → **General** 클릭
2. 맨 아래 **Workflow permissions**에서 **Read and write permissions** 선택 후 **Save**

### 3. GitHub Pages 켜기 (모바일 앱 주소 생성)
1. 저장소 상단 **Settings** → 좌측 **Pages** 클릭
2. **Branch**를 `main` / `/ (root)`로 선택 후 **Save**
3. 1~2분 뒤 상단에 생성된 주소(`https://내아이디.github.io/flow-radar-pro/`)로 접속합니다.

### 4. 수동 첫 실행 테스트
1. 저장소 상단 **Actions** 탭 → 좌측 `Daily Market Flow & AI Update` 클릭
2. 우측 **Run workflow** 버튼 클릭 → 약 1분 뒤 자동으로 최신 시장 데이터가 반영됩니다.

### 5. 스마트폰 홈 화면에 '앱'으로 설치
- **아이폰(Safari):** 주소 접속 → 하단 공유 버튼(⬆️) → **홈 화면에 추가**
- **안드로이드(Chrome):** 주소 접속 → 우측 상단 메뉴(⋮) → **앱 설치** 또는 **홈 화면에 추가**
