/**
 * ============================================================================
 * 추적 레이더(track-radar) 이관용 프론트엔드 적정주가 UI & 계산 엔진 스니펫
 * 원본 출처: stock-money (수급 레이더 PRO) index.html
 *
 * 포함 기능:
 *  1) S-RIM · 목표 PER · PBR-ROE 3대 적정주가 클라이언트 계산식 (computeFairPriceClient)
 *  2) 종목명 → 6자리 코드 자동 탐색 + 목표 PER 직접 수정/적용/AI자동 초기화
 *  3) 관심종목 카드 렌더링 + localStorage 영속 저장 + watchlist.json 내보내기
 *  4) 상장 전수 스캔 · 섹터별 TOP 10 렌더링 + 네이버 실시간 시세 반영 + '+ 담기'
 *  5) 즉석 종목 적정주가 계산기 + 계산 메모 저장/삭제
 *  6) 단기 스윙(5~15일 · 수급70:밸류30) / 중기 보유(20~60일 · 수급30:밸류70) 전략 토글
 *  7) 이관용 HTML 마크업(VALUATION_TAB_HTML) 및 CSS(VALUATION_UI_CSS) 템플릿
 * ============================================================================
 */

/* ----------------------------------------------------------------------------
 * 1. 저장소 키 & 기본 관심종목 / 전략 모드 메타데이터
 *    ※ track-radar 이관 시 localStorage 키 충돌 방지를 위해 접두사 변경 권장
 * -------------------------------------------------------------------------- */
const WL_STORAGE_KEY = 'trackradar_watchlist_v1'; // 원본: 'flowradar_watchlist_v28'
const CALC_STORAGE_KEY = 'trackradar_saved_valuations_v1'; // 원본: 'flowradar_saved_valuations_v28'
const STRATEGY_STORAGE_KEY = 'trackradar_strategy_mode_v1'; // 원본: 'flowradar_strategy_mode_v1'

const DEFAULT_WL = [
  { ticker: '353200', name: '대덕전자', target_per: 'auto', sector: 'PCB/AI기판' },
  { ticker: '003670', name: '포스코퓨처엠', target_per: 'auto', sector: '배터리소재' },
  { ticker: '005930', name: '삼성전자', target_per: 'auto', sector: '반도체' },
  { ticker: '000660', name: 'SK하이닉스', target_per: 'auto', sector: 'AI메모리' },
  { ticker: '005380', name: '현대차', target_per: 'auto', sector: '자동차' }
];

const STRATEGY_META = {
  short: {
    id: 'short',
    label: '⚡ 단기 스윙',
    horizon: '5~15일',
    horizonTrading: '5~15거래일',
    weights: '수급 70 : 밸류 30',
    focus: '외국인 현·선물 전환, 단기 이격·거래대금 반등, 손절·익절 규율',
    screenerBadge: '⚡ 단기 반등·수급 반응',
    calcBadge: '⚡ 단기 스윙 체크'
  },
  mid: {
    id: 'mid',
    label: '🏛️ 중기 보유',
    horizon: '20~60일',
    horizonTrading: '20~60거래일',
    weights: '수급 30 : 밸류 70',
    focus: '적정주가 안전마진, ROE·일드갭 매력, 3~12개월 사이클 추이',
    screenerBadge: '🏛️ 중기 안전마진·밸류',
    calcBadge: '🏛️ 중기 안전마진'
  }
};

const KNOWN_STOCKS = {
  "삼성전자": { ticker: "005930", sector: "반도체", aiPer: 13.5 },
  "SK하이닉스": { ticker: "000660", sector: "AI메모리", aiPer: 11.5 },
  "대덕전자": { ticker: "353200", sector: "PCB/AI기판", aiPer: 14.5 },
  "포스코퓨처엠": { ticker: "003670", sector: "배터리소재", aiPer: 18.0 },
  "POSCO홀딩스": { ticker: "005490", sector: "철강/2차전지", aiPer: 8.5 },
  "LG에너지솔루션": { ticker: "373220", sector: "2차전지", aiPer: 22.0 },
  "현대차": { ticker: "005380", sector: "자동차", aiPer: 6.5 },
  "기아": { ticker: "000270", sector: "자동차", aiPer: 6.0 },
  "NAVER": { ticker: "035420", sector: "플랫폼/AI", aiPer: 18.0 },
  "카카오": { ticker: "035720", sector: "플랫폼", aiPer: 20.0 },
  "KB금융": { ticker: "105560", sector: "금융/밸류업", aiPer: 7.5 },
  "신한지주": { ticker: "055550", sector: "금융/밸류업", aiPer: 7.0 },
  "하나금융지주": { ticker: "086790", sector: "금융/밸류업", aiPer: 6.5 },
  "한화에어로스페이스": { ticker: "012450", sector: "방산/우주", aiPer: 17.5 },
  "현대로템": { ticker: "064350", sector: "방산/철도", aiPer: 16.0 },
  "HD현대일렉트릭": { ticker: "267260", sector: "전력기기", aiPer: 18.5 },
  "LS ELECTRIC": { ticker: "010120", sector: "전력기기", aiPer: 14.0 },
  "효성중공업": { ticker: "298040", sector: "전력기기", aiPer: 15.0 },
  "삼성바이오로직스": { ticker: "207940", sector: "바이오/CDMO", aiPer: 26.0 },
  "셀트리온": { ticker: "068270", sector: "바이오", aiPer: 20.0 },
  "두산에너빌리티": { ticker: "034020", sector: "원전/에너지", aiPer: 18.0 },
  "알테오젠": { ticker: "196170", sector: "바이오", aiPer: 28.0 },
  "이수페타시스": { ticker: "007660", sector: "AI기판", aiPer: 17.0 },
  "파두": { ticker: "440110", sector: "SSD컨트롤러", aiPer: 16.0 },
  "리노공업": { ticker: "058470", sector: "반도체소부장", aiPer: 18.0 },
  "한미반도체": { ticker: "042700", sector: "HBM장비", aiPer: 20.0 }
};

/* ----------------------------------------------------------------------------
 * 2. 런타임 상태 & 유틸리티
 * -------------------------------------------------------------------------- */
let CURRENT_VALUATION_DATA = null;
let FALLBACK_VALUATION_DATA = { valuation: { stocks: [], ai_undervalued_by_sector: { by_sector: {} } } };
let STRATEGY_MODE = getSavedStrategyMode();
let STOCK_FILTER_MODE = 'all';
let LAST_QUICK_CALC = null;
let SECTOR_TOP10_MAP = { all: [], semi: [], battery: [], ind: [], fin: [], bio: [] };
let SMART_SCAN_FILTER = 'all';
let lookupTimer = null;

const escapeHtml = (str) => String(str || '')
  .replace(/&/g, '&amp;')
  .replace(/</g, '&lt;')
  .replace(/>/g, '&gt;')
  .replace(/"/g, '&quot;');

const fmtPct = (n) => {
  const num = Number(n || 0);
  if (num > 0) return `<span class="plus">▲ ${num.toFixed(2)}%</span>`;
  if (num < 0) return `<span class="minus">▼ ${Math.abs(num).toFixed(2)}%</span>`;
  return `<span>0.00%</span>`;
};

/* ----------------------------------------------------------------------------
 * 3. 단기 스윙 / 중기 보유 전략 토글 로직
 * -------------------------------------------------------------------------- */
function getSavedStrategyMode() {
  try {
    const saved = localStorage.getItem(STRATEGY_STORAGE_KEY);
    if (saved === 'short' || saved === 'mid') return saved;
  } catch (e) {}
  return 'mid';
}

function syncStrategyUI() {
  const m = STRATEGY_META[STRATEGY_MODE] || STRATEGY_META.mid;
  const isShort = STRATEGY_MODE === 'short';
  document.querySelectorAll('.strategy-btn').forEach(btn => {
    btn.classList.toggle('active', btn.dataset.mode === STRATEGY_MODE);
  });
  document.querySelectorAll('.js-strategy-ribbon').forEach(el => {
    el.className = `strategy-ribbon mode-${STRATEGY_MODE} js-strategy-ribbon`;
    el.innerHTML = `
      <span class="sr-tag ${STRATEGY_MODE}">전망 ${m.horizon}</span>
      <span class="sr-tag ${STRATEGY_MODE}">${m.weights}</span>
      <span>핵심: ${m.focus}</span>
    `;
  });
  const scrBadge = document.getElementById('screenerModeBadge');
  if (scrBadge) {
    scrBadge.className = 'pill ' + (isShort ? 'pill-warn' : 'pill-val');
    scrBadge.textContent = m.screenerBadge;
  }
  const calcBadge = document.getElementById('calcModeBadge');
  if (calcBadge) {
    calcBadge.className = 'pill ' + (isShort ? 'pill-warn' : 'pill-val');
    calcBadge.textContent = m.calcBadge;
  }
}

function setStrategyMode(mode) {
  if (mode !== 'short' && mode !== 'mid') return;
  STRATEGY_MODE = mode;
  try {
    localStorage.setItem(STRATEGY_STORAGE_KEY, mode);
  } catch (e) {}
  syncStrategyUI();
  if (CURRENT_VALUATION_DATA) {
    renderMarketValuationSection(CURRENT_VALUATION_DATA);
    renderStocks(STOCK_FILTER_MODE);
    renderSmartScreenerRows(SMART_SCAN_FILTER);
    if (LAST_QUICK_CALC) renderQuickCalcResult(LAST_QUICK_CALC);
  }
}

/* ----------------------------------------------------------------------------
 * 4. 핵심 3대 적정주가 계산식 (S-RIM · 목표 PER · PBR-ROE)
 * -------------------------------------------------------------------------- */
function computeFairPriceClient(price, eps, bps, roePct, targetPer, reqPct = 8.5, weights = [0.45, 0.35, 0.20]) {
  const r = Math.max(4, reqPct) / 100;
  const roe = roePct / 100;
  const w = 0.8;

  let srim = 0;
  if (bps > 0) {
    const s1 = roe > r ? bps + bps * (roe - r) / r : bps * (1 + (roe - r) / (r * 1.5));
    const s2 = bps + bps * (roe - r) * w / (1 + r - w);
    srim = Math.max(bps * 0.45, (s1 + s2) / 2);
  }

  const perVal = eps > 0 ? eps * targetPer : 0;
  const pbrVal = bps > 0 ? bps * Math.max(0.5, Math.min(3.5, roe > 0 ? roe / r : 0.7)) : 0;

  const [wS, wP, wB] = weights;
  const pairs = [];
  if (srim > 0) pairs.push([srim, wS]);
  if (perVal > 0) pairs.push([perVal, wP]);
  if (pbrVal > 0) pairs.push([pbrVal, wB]);

  const wSum = pairs.reduce((a, b) => a + b[1], 0) || 1;
  const rawFair = pairs.length ? (pairs.reduce((a, b) => a + b[0] * b[1], 0) / wSum) : price;
  const fair = Math.round(rawFair / 10) * 10;
  const upside = price > 0 ? Number((((fair / price) - 1) * 100).toFixed(1)) : 0;

  let grade = '적정구간';
  let status = 'WARN';
  let comment = '현재가가 적정주가 밴드 내에 위치합니다.';
  if (eps <= 0) {
    grade = '적자주의';
    status = 'FAIL';
    comment = '최근 순이익(EPS)이 적자 구간입니다. 흑자전환과 BPS 지지를 확인하세요.';
  } else if (upside >= 25) {
    grade = '초저평가';
    status = 'PASS';
    comment = `적정주가 대비 +${upside}% 안전마진이 확보된 구간입니다.`;
  } else if (upside >= 10) {
    grade = '저평가';
    status = 'PASS';
    comment = `적정가치 대비 +${upside}% 상승여력이 확인됩니다.`;
  } else if (upside < -10) {
    grade = '고평가경계';
    status = 'FAIL';
    comment = `현재가가 적정주가 대비 ${Math.abs(upside)}% 할증 거래 중입니다.`;
  }

  return {
    srim_price: srim > 0 ? Math.round(srim / 10) * 10 : null,
    per_price: perVal > 0 ? Math.round(perVal / 10) * 10 : null,
    pbr_price: pbrVal > 0 ? Math.round(pbrVal / 10) * 10 : null,
    fair_price: fair,
    upside_pct: upside,
    grade,
    status,
    comment
  };
}

/* ----------------------------------------------------------------------------
 * 5. 관심종목 저장/검색/목표 PER 수정/초기화 & 네이버 실시간 조회
 * -------------------------------------------------------------------------- */
function getUserWatchlist() {
  try {
    const raw = localStorage.getItem(WL_STORAGE_KEY);
    if (raw) {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed) && parsed.length > 0) return parsed;
    }
  } catch (e) {}
  return DEFAULT_WL.slice();
}

function saveUserWatchlist(list) {
  localStorage.setItem(WL_STORAGE_KEY, JSON.stringify(list));
}

async function resolveTickerByName(queryName) {
  const q = (queryName || '').trim();
  if (!q) return null;

  const exactKey = Object.keys(KNOWN_STOCKS).find(k => k.toLowerCase() === q.toLowerCase());
  if (exactKey) return { name: exactKey, ...KNOWN_STOCKS[exactKey] };

  const partialKey = Object.keys(KNOWN_STOCKS).find(k => k.toLowerCase().includes(q.toLowerCase()));
  if (partialKey) return { name: partialKey, ...KNOWN_STOCKS[partialKey] };

  try {
    const url = `https://m.stock.naver.com/api/search/all?query=${encodeURIComponent(q)}`;
    const res = await fetch(url);
    if (res.ok) {
      const j = await res.json();
      const list = (j && (j.stocks || (j.result && j.result.d))) || [];
      const hit = list.find(it => (it.code || it.cd) && /^[0-9A-Za-z]{6}$/.test(String(it.code || it.cd)));
      if (hit) {
        return {
          name: hit.name || hit.nm || q,
          ticker: String(hit.code || hit.cd).padStart(6, '0'),
          sector: hit.marketName || hit.mks || '국내주식',
          aiPer: 12.5
        };
      }
    }
  } catch (e) {}
  return null;
}

function previewAutoLookup() {
  clearTimeout(lookupTimer);
  lookupTimer = setTimeout(async () => {
    const nameInp = document.getElementById('mName');
    const hintEl = document.getElementById('mAutoPreview');
    const perInp = document.getElementById('mTargetPer');
    if (!nameInp || !hintEl || !perInp) return;

    const q = (nameInp.value || '').trim();
    if (!q) {
      hintEl.innerHTML = '💡 종목명을 적으면 6자리 코드와 AI 추천 목표 PER이 자동으로 세팅됩니다. (비워두면 AI가 임의 산출, 숫자를 적으면 내 기준 적용)';
      perInp.placeholder = 'AI 자동';
      return;
    }
    const found = await resolveTickerByName(q);
    if (found) {
      hintEl.innerHTML = `✅ 자동 매칭: <strong>${escapeHtml(found.name)}</strong> (코드 <code>${found.ticker}</code> · ${escapeHtml(found.sector)}) · AI 추천 목표 PER <strong>${found.aiPer}배</strong>`;
      if (!perInp.value) perInp.placeholder = `AI ${found.aiPer}배`;
    } else {
      hintEl.innerHTML = `🔍 '<strong>${escapeHtml(q)}</strong>' 코드 자동 검색 중 — 추가 버튼을 누르면 실시간 조회로 코드를 자동 찾습니다.`;
    }
  }, 180);
}

function buildFallbackStockCard(item, serverHit = null) {
  const t = String(item.ticker || '005930').padStart(6, '0');
  const name = item.name || (serverHit && serverHit.name) || t;
  const sector = item.sector || (serverHit && serverHit.sector) || (KNOWN_STOCKS[name] && KNOWN_STOCKS[name].sector) || '관심종목';
  const aiPer = (serverHit && serverHit.target_per) || (KNOWN_STOCKS[name] && KNOWN_STOCKS[name].aiPer) || 13.0;
  const isManual = typeof item.target_per === 'number' && !isNaN(item.target_per) && item.target_per > 0;
  const activePer = isManual ? Number(item.target_per) : Number(aiPer);

  const price = (serverHit && serverHit.price) || (t === '003670' ? 172500 : (t === '353200' ? 24800 : 65000));
  const chg = (serverHit && typeof serverHit.chg_pct === 'number') ? serverHit.chg_pct : 0.0;
  const eps = (serverHit && serverHit.eps) || Math.round(price / Math.max(activePer, 4));
  const bps = (serverHit && serverHit.bps) || Math.round(price * 0.85);
  const per = (serverHit && serverHit.per) || Number((price / Math.max(eps, 1)).toFixed(2));
  const pbr = (serverHit && serverHit.pbr) || Number((price / Math.max(bps, 1)).toFixed(2));
  const div = (serverHit && serverHit.div) || 1.2;
  const roe = Number(Math.max(-20, Math.min(35, (eps / Math.max(bps, 1)) * 100)).toFixed(1));
  const wtObj = (serverHit && serverHit.weights_pct) || { srim: 45, per: 35, pbr: 20 };
  const weights = [wtObj.srim / 100, wtObj.per / 100, wtObj.pbr / 100];
  const calc = computeFairPriceClient(price, eps, bps, roe, activePer, 8.5, weights);

  return {
    ticker: t, name, sector, price, chg_pct: chg, eps, bps, per, pbr, div, roe,
    ai_auto_per: aiPer,
    target_per: activePer,
    is_manual_per: isManual,
    target_per_source: isManual ? `직접수정 (AI추천 ${aiPer}x)` : 'AI 엔진 임의산출',
    weights_pct: wtObj,
    best_model: (serverHit && serverHit.best_model) || 'S-RIM',
    model_backtest_hit: (serverHit && serverHit.model_backtest_hit) || null,
    ai_val_reason: isManual
      ? `직접 설정한 목표 PER(${activePer}배) 기준으로 계산되었습니다. [AI자동]으로 언제든 복귀할 수 있습니다.`
      : `AI 엔진이 종목 재무·멀티플 기준으로 목표 PER(${activePer}배)을 산출했습니다. 아래 칸에서 바로 수정할 수 있습니다.`,
    ...calc
  };
}

async function fetchLiveNaverStock(item) {
  const t = String(item.ticker).padStart(6, '0');
  let price = 0, chg = 0, per = 0, pbr = 0, eps = 0, bps = 0, div = 0;

  try {
    const r1 = await fetch(`https://polling.finance.naver.com/api/realtime/domestic/stock/${t}`);
    if (r1.ok) {
      const j1 = await r1.json();
      if (j1.datas && j1.datas[0]) {
        price = parseFloat(String(j1.datas[0].closePrice || '0').replace(/,/g, '')) || 0;
        chg = parseFloat(String(j1.datas[0].fluctuationsRatio || '0').replace(/,/g, '')) || 0;
      }
    }
  } catch (e) {}

  try {
    const r2 = await fetch(`https://m.stock.naver.com/api/stock/${t}/integration`);
    if (r2.ok) {
      const j2 = await r2.json();
      (j2.totalInfos || []).forEach(info => {
        const code = String(info.code || '').toLowerCase();
        const val = parseFloat(String(info.value || '').replace(/[^0-9.\-+]/g, ''));
        if (isNaN(val)) return;
        if (code === 'lastcloseprice' && !price) price = val;
        else if (code === 'per') per = val;
        else if (code === 'eps') eps = val;
        else if (code === 'pbr') pbr = val;
        else if (code === 'bps') bps = val;
        else if (code === 'dividendyieldratio') div = val;
      });
    }
  } catch (e) {}

  if (!price) return null;
  if (!eps && per > 0) eps = price / per;
  if (!bps && pbr > 0) bps = price / pbr;
  const roe = bps > 0 ? Number(((eps / bps) * 100).toFixed(1)) : 8.0;

  const aiGeneratedPer = (per > 2 && per < 50)
    ? Number(per.toFixed(1))
    : (KNOWN_STOCKS[item.name] ? KNOWN_STOCKS[item.name].aiPer : 12.5);

  const isManual = typeof item.target_per === 'number' && !isNaN(item.target_per) && item.target_per > 0;
  const activePer = isManual ? Number(item.target_per) : aiGeneratedPer;
  const calc = computeFairPriceClient(price, eps, bps, Math.max(-20, Math.min(35, roe)), activePer, 8.5);

  return {
    ticker: t,
    name: item.name || t,
    sector: item.sector || '관심종목',
    price: Math.round(price),
    chg_pct: Number(chg.toFixed(2)),
    eps: Math.round(eps),
    bps: Math.round(bps),
    per: Number((per || (eps > 0 ? price / eps : 0)).toFixed(2)),
    pbr: Number((pbr || (bps > 0 ? price / bps : 0)).toFixed(2)),
    div: Number(div.toFixed(2)),
    roe,
    ai_auto_per: aiGeneratedPer,
    target_per: activePer,
    is_manual_per: isManual,
    target_per_source: isManual ? `직접수정 (AI추천 ${aiGeneratedPer}x)` : 'AI 엔진 임의산출',
    weights_pct: { srim: 45, per: 35, pbr: 20 },
    best_model: 'S-RIM',
    model_backtest_hit: null,
    ai_val_reason: isManual
      ? `사용자 지정 목표 PER(${activePer}배) 기준으로 계산 중입니다. 언제든 [AI자동]으로 되돌릴 수 있습니다.`
      : `AI 엔진이 종목 재무·멀티플을 분석해 목표 PER(${activePer}배)을 임의로 산출했습니다. 원하시면 바로 아래 칸에서 수정하세요.`,
    ...calc
  };
}

/**
 * ※ 참고: 기존 수급 레이더에서 대덕전자(353200)를 최상단 고정하던 헬퍼입니다.
 *    track-radar에서 자유 정렬을 원하면 이 함수 호출을 제거하세요.
 */
function orderCardsWithAnchor(cards, anchorTicker = '353200') {
  if (!anchorTicker) return cards;
  const idx = cards.findIndex(c => String(c.ticker) === String(anchorTicker));
  if (idx === -1) return cards;
  return [cards[idx], ...cards.filter((_, i) => i !== idx)];
}

async function syncWatchlistDisplay() {
  const wl = getUserWatchlist();
  const cntBadge = document.getElementById('wlCountBadge');
  const chipsEl = document.getElementById('watchlistChips');
  if (cntBadge) cntBadge.textContent = `${wl.length}종목`;
  if (chipsEl) {
    chipsEl.innerHTML = wl.map((item, idx) => {
      const perTag = (typeof item.target_per === 'number' && item.target_per > 0)
        ? `PER ${item.target_per}x(수정)`
        : 'PER AI임의';
      return `
        <span class="wl-chip">
          ${escapeHtml(item.name)} (${item.ticker}) · ${perTag}
          <button title="삭제" onclick="removeWatchlistStock(${idx})">×</button>
        </span>
      `;
    }).join('');
  }

  const baseServerStocks = (CURRENT_VALUATION_DATA && CURRENT_VALUATION_DATA.valuation && CURRENT_VALUATION_DATA.valuation.stocks) || [];
  const instantList = wl.map(item => {
    const t = String(item.ticker).padStart(6, '0');
    const serverHit = baseServerStocks.find(s => String(s.ticker).padStart(6, '0') === t);
    return buildFallbackStockCard(item, serverHit);
  });

  if (CURRENT_VALUATION_DATA && CURRENT_VALUATION_DATA.valuation) {
    CURRENT_VALUATION_DATA.valuation.stocks = orderCardsWithAnchor(instantList);
    renderStocks(STOCK_FILTER_MODE);
  }

  const upgraded = await Promise.all(wl.map(async (item) => {
    const t = String(item.ticker).padStart(6, '0');
    const serverHit = baseServerStocks.find(s => String(s.ticker).padStart(6, '0') === t);
    const isManual = typeof item.target_per === 'number' && !isNaN(item.target_per) && item.target_per > 0;
    if (serverHit && !isManual) {
      return { ...serverHit, name: item.name || serverHit.name, sector: item.sector || serverHit.sector };
    }
    const live = await fetchLiveNaverStock(item);
    return live || buildFallbackStockCard(item, serverHit);
  }));

  if (CURRENT_VALUATION_DATA && CURRENT_VALUATION_DATA.valuation) {
    CURRENT_VALUATION_DATA.valuation.stocks = orderCardsWithAnchor(upgraded);
    renderStocks(STOCK_FILTER_MODE);
  }
}

async function addWatchlistStockSmart() {
  const rawInput = (document.getElementById('mName').value || '').trim();
  const customPerRaw = parseFloat(document.getElementById('mTargetPer').value);
  if (!rawInput) {
    alert('종목명(예: 포스코퓨처엠)을 입력해 주세요.');
    return;
  }

  let resolved = await resolveTickerByName(rawInput);
  if (!resolved) {
    const digits = rawInput.replace(/[^0-9]/g, '');
    resolved = {
      name: rawInput,
      ticker: digits.length === 6 ? digits : '003670',
      sector: '관심종목',
      aiPer: 14.0
    };
  }

  const target_per = (!isNaN(customPerRaw) && customPerRaw > 0) ? Number(customPerRaw.toFixed(1)) : 'auto';
  const wl = getUserWatchlist().filter(x => String(x.ticker).padStart(6, '0') !== resolved.ticker);
  wl.unshift({ ticker: resolved.ticker, name: resolved.name, target_per, sector: resolved.sector });

  saveUserWatchlist(wl);
  STOCK_FILTER_MODE = 'all';
  document.getElementById('mName').value = '';
  document.getElementById('mTargetPer').value = '';
  document.getElementById('mAutoPreview').innerHTML =
    `✅ <strong>${escapeHtml(resolved.name)} (${resolved.ticker})</strong> 등록 완료! 아래 카드 목록에 바로 표시되었습니다.`;
  await syncWatchlistDisplay();
}

async function updateStockTargetPer(ticker, newPerVal) {
  const val = parseFloat(newPerVal);
  if (isNaN(val) || val <= 0 || val > 150) {
    alert('0.5 ~ 150 사이의 목표 PER 숫자를 입력해 주세요.');
    return;
  }
  const t = String(ticker).padStart(6, '0');
  const wl = getUserWatchlist().map(item =>
    String(item.ticker).padStart(6, '0') === t ? { ...item, target_per: Number(val.toFixed(1)) } : item
  );
  saveUserWatchlist(wl);
  await syncWatchlistDisplay();
}

async function resetStockPerToAi(ticker) {
  const t = String(ticker).padStart(6, '0');
  const wl = getUserWatchlist().map(item =>
    String(item.ticker).padStart(6, '0') === t ? { ...item, target_per: 'auto' } : item
  );
  saveUserWatchlist(wl);
  await syncWatchlistDisplay();
}

async function removeWatchlistStock(idx) {
  const wl = getUserWatchlist();
  if (wl.length <= 1) {
    alert('최소 1개 이상의 관심종목이 필요합니다.');
    return;
  }
  wl.splice(idx, 1);
  saveUserWatchlist(wl);
  await syncWatchlistDisplay();
}

function toggleJsonExport() {
  const box = document.getElementById('jsonExportBox');
  if (!box) return;
  const isOpen = box.style.display === 'block';
  if (isOpen) {
    box.style.display = 'none';
    return;
  }
  const payload = {
    description: '적정주가 AI 자동 분석 관심종목 목록입니다.',
    required_return_pct: 8.5,
    stocks: getUserWatchlist()
  };
  document.getElementById('jsonExportCode').textContent = JSON.stringify(payload, null, 2);
  box.style.display = 'block';
}

function copyWatchlistJson() {
  const code = document.getElementById('jsonExportCode').textContent;
  if (navigator.clipboard && navigator.clipboard.writeText) {
    navigator.clipboard.writeText(code).then(() => alert('watchlist.json 코드가 복사되었습니다!'));
  } else {
    alert('아래 코드를 길게 눌러 복사해 주세요.');
  }
}

/* ----------------------------------------------------------------------------
 * 6. 카드 렌더링 (시장 밸류 · 관심종목 · 섹터 TOP 10 · 즉석 계산기)
 * -------------------------------------------------------------------------- */
function renderMarketValuationSection(d) {
  if (!d || !d.valuation || !d.valuation.market) return;
  const mv = d.valuation.market;
  const k = d.kpi || {};
  const b = d.briefing || {};
  const d0 = (Array.isArray(d.daily_table) && d.daily_table[0]) || {};
  const isShort = STRATEGY_MODE === 'short';
  const mvCls = mv.status === 'PASS' ? 'pill-bull' : (mv.status === 'WARN' ? 'pill-warn' : 'pill-fail');

  const badge = document.getElementById('mktValBadge');
  if (badge) {
    badge.className = 'pill ' + mvCls;
    badge.textContent = mv.grade;
  }
  const grid = document.getElementById('mktValGrid');
  if (grid) {
    grid.innerHTML = `
      <div class="val-metric-box"><div class="vm-lbl">코스피 PER</div><div class="vm-val">${mv.kospi_per}배</div></div>
      <div class="val-metric-box"><div class="vm-lbl">코스피 PBR</div><div class="vm-val">${mv.kospi_pbr}배</div></div>
      <div class="val-metric-box"><div class="vm-lbl">배당수익률</div><div class="vm-val">${mv.kospi_div}%</div></div>
      <div class="val-metric-box"><div class="vm-lbl">일드갭</div><div class="vm-val" style="color:#34d399;">${mv.yield_gap >= 0 ? '+' : ''}${mv.yield_gap}%p</div></div>
    `;
  }

  const noteEl = document.getElementById('mktValModeNote');
  if (noteEl) {
    noteEl.className = `mode-callout ${STRATEGY_MODE}`;
    noteEl.style.display = 'block';
    if (isShort) {
      const kpF = Number(d0.kp_f || 0);
      const futF = Number(d0.fut_f || 0);
      const flowWarn = kpF < -2000
        ? `외국인 현물(${kpF.toLocaleString()}억) 이탈로 단기 변동성 경계가 우선입니다. 밸류 지지선보다 <strong>외국인 매도 진정·선물(${futF >= 0 ? '+' : ''}${futF.toLocaleString()}억) 수급 전환</strong>을 먼저 확인하세요.`
        : `유동성 ${b.score ?? '--'}점 · 예탁금 ${k.deposit_tril ?? '--'}조(신용비율 ${k.credit_ratio ?? '--'}%) · 원/달러 ${k.usdkrw ? Number(k.usdkrw).toLocaleString() : '--'}원 흐름을 최우선 체크하며 5~15일 단기 변동성에 짧게 대응하세요.`;
      noteEl.innerHTML = `⚡ <strong>단기 스윙 시점 (수급70:밸류30):</strong> ${flowWarn}`;
    } else {
      noteEl.innerHTML =
        `🏛️ <strong>중기 보유 시점 (수급30:밸류70):</strong> 코스피 <strong>PBR ${mv.kospi_pbr}배 · PER ${mv.kospi_per}배 · 일드갭 ${mv.yield_gap >= 0 ? '+' : ''}${mv.yield_gap}%p</strong>(밸류 ${mv.valuation_score}점). 단기 흔들림보다 금리 대비 주식 기대수익률(${mv.earnings_yield}%)과 저평가 우량주의 20~60일 안전마진에 집중하는 구간입니다.`;
    }
  }
  const cmt = document.getElementById('mktValComment');
  if (cmt) cmt.textContent = mv.comment;
}

function renderStocks(mode = 'all', btn = null) {
  STOCK_FILTER_MODE = mode;
  if (btn) {
    btn.parentElement.querySelectorAll('.filter-btn').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
  }
  const container = document.getElementById('watchlistContainer');
  if (!container || !CURRENT_VALUATION_DATA || !CURRENT_VALUATION_DATA.valuation) return;

  let list = CURRENT_VALUATION_DATA.valuation.stocks || [];
  if (mode === 'under') list = list.filter(s => s.upside_pct >= 10);

  if (!list.length) {
    container.innerHTML =
      `<div style="text-align:center; color:var(--muted); padding:20px 0; font-size:13px;">조건에 맞는 종목이 없습니다.</div>`;
    return;
  }

  const isShort = STRATEGY_MODE === 'short';
  container.innerHTML = list.map(s => {
    const cls = s.status === 'PASS' ? 'pill-bull' : (s.status === 'WARN' ? 'pill-warn' : 'pill-fail');
    const upColor = s.upside_pct >= 10 ? '#34d399' : (s.upside_pct >= -10 ? '#fbbf24' : '#f87171');
    const barPct = Math.max(8, Math.min(100, (s.price / Math.max(s.fair_price, 1)) * 100));
    const wt = s.weights_pct || { srim: 45, per: 35, pbr: 20 };
    const bm = s.best_model || '';
    const perSrc = s.target_per_source || 'AI 엔진 임의산출';
    const hitStr = s.model_backtest_hit ? ` · 3년 회귀적중 ${s.model_backtest_hit}%` : '';
    const upSigned = `${s.upside_pct >= 0 ? '+' : ''}${s.upside_pct}%`;
    const chgNum = Number(s.chg_pct || 0);
    const modeTip = isShort
      ? (s.upside_pct >= 15
          ? `⚡ <strong>단기 스윙 체크 (수급70:밸류30):</strong> 적정가 괴리 <strong>${upSigned}</strong> · 당일 ${chgNum >= 0 ? '+' : ''}${chgNum.toFixed(2)}%. 저평가 괴리가 커 외국인·기관 단기 수급 유입과 5·20일선 이격 안정 시 반등 탄력이 강한 구간입니다.`
          : (s.upside_pct < -10
              ? `⚡ <strong>단기 스윙 체크 (수급70:밸류30):</strong> 적정가 대비 <strong>${Math.abs(s.upside_pct)}% 할증</strong>(PER ${s.per}배) 상태입니다. 추격 매수보다 거래량·이격 과열 여부와 짧은 익절 대응을 우선하세요.`
              : `⚡ <strong>단기 스윙 체크 (수급70:밸류30):</strong> 적정가 괴리 <strong>${upSigned}</strong> 중립 구간입니다. 당일·5일 외국인 수급 전환과 거래대금 증가 여부를 먼저 확인하세요.`))
      : (s.upside_pct >= 10
          ? `🏛️ <strong>중기 보유 체크 (수급30:밸류70):</strong> 안전마진 <strong>${upSigned}</strong> · ROE <strong>${s.roe}%</strong> · 최적 모델 <strong>${bm || 'S-RIM'}</strong>(S-RIM ${wt.srim}% · PER ${wt.per}% · PBR ${wt.pbr}%). 20~60일 중기 관점에서 분할 매수 매력이 높은 구간입니다.`
          : (s.upside_pct < -10
              ? `🏛️ <strong>중기 보유 체크 (수급30:밸류70):</strong> 안전마진 <strong>${upSigned}</strong> · ROE <strong>${s.roe}%</strong>로 3년 최적 모델(${bm || 'S-RIM'}) 대비 할증 구간입니다. 실적 상향이나 조정 확인 후 접근이 안전합니다.`
              : `🏛️ <strong>중기 보유 체크 (수급30:밸류70):</strong> 적정 밴드(<strong>${upSigned}</strong>) · ROE <strong>${s.roe}%</strong> · 3년 가중치(S-RIM ${wt.srim}% · PER ${wt.per}% · PBR ${wt.pbr}%). 분기 실적 컨센서스 상향 여부를 점검하세요.`));

    return `
      <div class="stock-card">
        <div class="stock-head">
          <div style="min-width:0; flex:1;">
            <div class="stock-name">${escapeHtml(s.name)} <span style="font-size:11px; color:var(--muted); font-weight:600;">${s.ticker} · ${escapeHtml(s.sector)}</span></div>
            <div class="stock-sub">PER ${s.per}배 · PBR ${s.pbr}배 · ROE ${s.roe}% · 배당 ${s.div}%</div>
          </div>
          <span class="pill ${cls}">${s.grade}</span>
        </div>
        <div class="price-pair">
          <div class="price-now">현재가 <strong>${s.price.toLocaleString()}원</strong> (${fmtPct(s.chg_pct)})</div>
          <div class="price-fair" style="color:${upColor};">적정 ${s.fair_price.toLocaleString()}원 (${upSigned})</div>
        </div>
        <div class="meter-track" style="height:7px; margin:6px 0 8px;">
          <div class="meter-fill" style="width:${barPct}%; background:${upColor};"></div>
        </div>
        <div class="models-grid">
          <div class="model-box ${bm === 'S-RIM' ? 'top-model' : ''}">
            <div class="model-lbl">S-RIM 적정가</div>
            <div class="model-val">${s.srim_price ? s.srim_price.toLocaleString() + '원' : 'N/A'}</div>
            <div class="model-wt">AI비중 ${wt.srim}%</div>
          </div>
          <div class="model-box ${bm === '목표 PER' ? 'top-model' : ''}">
            <div class="model-lbl">목표PER(${s.target_per}x)</div>
            <div class="model-val">${s.per_price ? s.per_price.toLocaleString() + '원' : '적자'}</div>
            <div class="model-wt">AI비중 ${wt.per}%</div>
          </div>
          <div class="model-box ${bm === 'PBR-ROE' ? 'top-model' : ''}">
            <div class="model-lbl">PBR-ROE 모델</div>
            <div class="model-val">${s.pbr_price ? s.pbr_price.toLocaleString() + '원' : 'N/A'}</div>
            <div class="model-wt">AI비중 ${wt.pbr}%</div>
          </div>
        </div>
        <div class="per-edit-bar">
          <span>🎯 <strong>목표 PER 수정</strong> (현재 ${s.target_per}배)</span>
          <div class="per-edit-controls">
            <input id="perInp_${s.ticker}" class="per-mini-inp" type="number" step="0.5" value="${s.target_per}" />
            <button class="per-save-btn" onclick="updateStockTargetPer('${s.ticker}', document.getElementById('perInp_${s.ticker}').value)">적용</button>
            <button class="per-auto-btn" onclick="resetStockPerToAi('${s.ticker}')">AI자동</button>
          </div>
        </div>
        <div class="mode-callout ${STRATEGY_MODE}">${modeTip}</div>
        <div class="ai-tune-box">
          🤖 <strong>${escapeHtml(perSrc)}${hitStr}:</strong> ${escapeHtml(s.ai_val_reason || '')}
        </div>
        <div class="lesson-box">🎓 ${escapeHtml(s.comment)}</div>
      </div>
    `;
  }).join('');
}

function renderQuickCalcResult(payload) {
  if (!payload) return;
  const box = document.getElementById('calcResult');
  if (!box) return;
  const { name, calc, roePct } = payload;
  const isShort = STRATEGY_MODE === 'short';
  const upSigned = `${calc.upside_pct >= 0 ? '+' : ''}${calc.upside_pct}%`;
  const modeGuide = isShort
    ? (calc.upside_pct >= 10
        ? `⚡ <strong>단기 스윙(5~15일) 가이드:</strong> 적정가 괴리 ${upSigned}로 반등 여력은 충분합니다. 단기 진입 전 외국인·기관 수급 유입과 5일선 회복 여부를 반드시 체크하세요.`
        : `⚡ <strong>단기 스윙(5~15일) 가이드:</strong> 적정가 괴리 ${upSigned} 구간입니다. 밸류 버퍼가 제한적이므로 거래량 급증·수급 모멘텀 확인 시에만 짧게 대응하세요.`)
    : (calc.upside_pct >= 10
        ? `🏛️ <strong>중기 보유(20~60일) 가이드:</strong> 안전마진 ${upSigned} · ROE ${Number(roePct).toFixed(1)}%가 확보된 저평가 구간입니다. 중기 분할 매수 후보로 추적하기 좋습니다.`
        : `🏛️ <strong>중기 보유(20~60일) 가이드:</strong> 적정가 대비 ${upSigned} 구간입니다. 중기 보유 관점에서는 최소 +10~15% 이상 안전마진이 확보되는 조정 시점까지 기다리는 전략이 유리합니다.`);

  box.style.display = 'block';
  box.innerHTML = `
    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:6px; margin-bottom:6px;">
      <strong style="font-size:14.5px;">${escapeHtml(name)} 종합 적정주가</strong>
      <span class="pill ${calc.upside_pct >= 10 ? 'pill-bull' : (calc.upside_pct >= -10 ? 'pill-warn' : 'pill-fail')}">${calc.grade} (${upSigned})</span>
    </div>
    <div style="font-size:22px; font-weight:900; color:#34d399; margin-bottom:6px;">${calc.fair_price.toLocaleString()}원</div>
    <div style="font-size:11.5px; color:#cbd5e1; margin-bottom:8px;">
      S-RIM ${(calc.srim_price || 0).toLocaleString()}원 · 목표PER ${(calc.per_price || 0).toLocaleString()}원 · PBR-ROE ${(calc.pbr_price || 0).toLocaleString()}원
    </div>
    <div class="mode-callout ${STRATEGY_MODE}" style="margin-bottom:0;">${modeGuide}</div>
  `;
}

function runQuickCalc() {
  const name = (document.getElementById('cName').value || '').trim() || '직접입력 종목';
  const price = parseFloat(document.getElementById('cPrice').value);
  const bps = parseFloat(document.getElementById('cBps').value);
  const eps = parseFloat(document.getElementById('cEps').value);
  const roeInput = parseFloat(document.getElementById('cRoe').value);
  const targetPer = parseFloat(document.getElementById('cTargetPer').value) || 12;
  const reqPct = parseFloat(document.getElementById('cReq').value) || 8.5;

  if (!price || price <= 0 || (!bps && !eps)) {
    alert('현재가와 BPS(또는 EPS)를 입력해 주세요.');
    return;
  }
  const roePct = !isNaN(roeInput) ? roeInput : (bps > 0 ? (eps / bps) * 100 : 10);
  const calc = computeFairPriceClient(price, eps, bps, roePct, targetPer, reqPct);

  LAST_QUICK_CALC = { name, price, calc, roePct };
  renderQuickCalcResult(LAST_QUICK_CALC);

  const saved = JSON.parse(localStorage.getItem(CALC_STORAGE_KEY) || '[]');
  saved.unshift({ id: Date.now(), name, price, fair: calc.fair_price, upside: calc.upside_pct, grade: calc.grade });
  localStorage.setItem(CALC_STORAGE_KEY, JSON.stringify(saved.slice(0, 12)));
  renderSavedCalcs();
}

function deleteSavedCalc(id) {
  const saved = JSON.parse(localStorage.getItem(CALC_STORAGE_KEY) || '[]').filter(x => x.id !== id);
  localStorage.setItem(CALC_STORAGE_KEY, JSON.stringify(saved));
  renderSavedCalcs();
}

function renderSavedCalcs() {
  const el = document.getElementById('savedCalcs');
  if (!el) return;
  const saved = JSON.parse(localStorage.getItem(CALC_STORAGE_KEY) || '[]');
  if (!saved.length) {
    el.innerHTML = '';
    return;
  }
  el.innerHTML =
    `<div style="font-size:11.5px; color:var(--muted); margin-top:12px; font-weight:700;">💾 내가 계산한 종목 메모</div>` +
    saved.map(x => `
      <div class="saved-item">
        <div>
          <strong>${escapeHtml(x.name)}</strong> · 현재 ${x.price.toLocaleString()}원 → <span style="color:#34d399; font-weight:800;">적정 ${x.fair.toLocaleString()}원 (${x.upside >= 0 ? '+' : ''}${x.upside}%)</span>
        </div>
        <button class="del-btn" onclick="deleteSavedCalc(${x.id})">삭제</button>
      </div>
    `).join('');
}

function loadSectorTop10FromData() {
  const pack = (CURRENT_VALUATION_DATA && CURRENT_VALUATION_DATA.valuation && CURRENT_VALUATION_DATA.valuation.ai_undervalued_by_sector)
    || (FALLBACK_VALUATION_DATA.valuation && FALLBACK_VALUATION_DATA.valuation.ai_undervalued_by_sector)
    || {};
  const bySec = pack.by_sector || {};
  const fallbackAll = (CURRENT_VALUATION_DATA && CURRENT_VALUATION_DATA.valuation && CURRENT_VALUATION_DATA.valuation.ai_undervalued) || [];

  const keys = ['all', 'semi', 'battery', 'ind', 'fin', 'bio'];
  const out = {};
  keys.forEach(k => {
    const arr = Array.isArray(bySec[k]) ? bySec[k] : (k === 'all' ? fallbackAll : []);
    out[k] = arr.slice(0, 10).map(s => ({
      ticker: String(s.ticker).padStart(6, '0'),
      name: s.name,
      sector: s.sector || '국내주식',
      sector_key: s.sector_key || k,
      price: Number(s.price || 0),
      fair_price: Number(s.fair_price || s.price || 0),
      upside_pct: Number(s.upside_pct || 0),
      roe: Number(s.roe || 8.0),
      per: Number(s.per || 0),
      pbr: Number(s.pbr || 0),
      target_per: Number(s.target_per || 12.0),
      best_model: s.best_model || 'S-RIM',
      smart_score: Number(s.smart_score || 70),
      ai_tag: s.ai_tag || 'AI 저평가 유망'
    }));
  });

  const univCnt = pack.scanned_universe_count || 1600;
  const noteEl = document.getElementById('screenerSummaryNote');
  if (noteEl) {
    noteEl.innerHTML = `상장 전 종목 <strong>${Number(univCnt).toLocaleString()}개</strong> 고속 스캔 → 섹터별 3년 AI 정밀분석 후 <strong>섹터별 TOP 10</strong>만 표시합니다.`;
  }
  return out;
}

async function refreshSmartScreenerLive(showNotice = false) {
  SECTOR_TOP10_MAP = loadSectorTop10FromData();
  renderSmartScreenerRows(SMART_SCAN_FILTER);

  const keys = ['all', 'semi', 'battery', 'ind', 'fin', 'bio'];
  const uniqueTickers = new Set();
  keys.forEach(k => (SECTOR_TOP10_MAP[k] || []).forEach(r => uniqueTickers.add(r.ticker)));

  const livePriceMap = {};
  await Promise.all(Array.from(uniqueTickers).map(async (t) => {
    try {
      const r = await fetch(`https://polling.finance.naver.com/api/realtime/domestic/stock/${t}`);
      if (!r.ok) return;
      const j = await r.json();
      const d0 = j && j.datas && j.datas[0];
      const lp = d0 ? parseFloat(String(d0.closePrice || '').replace(/,/g, '')) : 0;
      if (lp > 0) livePriceMap[t] = Math.round(lp);
    } catch (e) {}
  }));

  keys.forEach(k => {
    SECTOR_TOP10_MAP[k] = (SECTOR_TOP10_MAP[k] || []).slice(0, 10).map(r => {
      const lp = livePriceMap[r.ticker];
      if (!lp) return r;
      const fair = r.fair_price || lp;
      const up = Number((((fair / lp) - 1) * 100).toFixed(1));
      const sc = Math.max(5, Math.min(99, Math.round(35 + Math.max(-30, Math.min(60, up * 0.85)) + Math.max(-10, Math.min(20, (r.roe - 8) * 0.9)) + 12)));
      return { ...r, price: lp, upside_pct: up, smart_score: sc };
    }).sort((a, b) => (b.smart_score - a.smart_score) || (b.upside_pct - a.upside_pct)).slice(0, 10);
  });

  renderSmartScreenerRows(SMART_SCAN_FILTER);
  if (showNotice) alert('섹터별 TOP 10 종목의 실시간 시세가 반영되었습니다!');
}

function renderSmartScreenerRows(mode = 'all') {
  const container = document.getElementById('undervaluedScanList');
  if (!container) return;
  const list = ((SECTOR_TOP10_MAP && SECTOR_TOP10_MAP[mode]) || []).slice(0, 10);
  if (!list.length) {
    container.innerHTML =
      `<div style="text-align:center; color:var(--muted); padding:18px 0; font-size:12.5px;">해당 섹터 TOP 10 데이터가 아직 없습니다. 일일 업데이트를 한 번 실행해 주세요.</div>`;
    return;
  }

  const isShort = STRATEGY_MODE === 'short';
  container.innerHTML = list.map((r, idx) => {
    const upStr = `${r.upside_pct >= 0 ? '+' : ''}${r.upside_pct}%`;
    const upColor = r.upside_pct >= 15 ? '#34d399' : (r.upside_pct >= -10 ? '#fbbf24' : '#f87171');
    const badgeCls = r.smart_score >= 75 ? 'pill-bull' : (r.smart_score >= 55 ? 'pill-val' : 'pill-neutral');
    const modeTag = isShort
      ? (r.upside_pct >= 15
          ? `<span class="pill pill-warn" style="font-size:10px; padding:1px 6px;">⚡ 단기반등주목</span>`
          : (r.upside_pct < -10
              ? `<span class="pill pill-fail" style="font-size:10px; padding:1px 6px;">⚡ 변동주의</span>`
              : `<span class="pill pill-neutral" style="font-size:10px; padding:1px 6px;">⚡ 수급확인</span>`))
      : (r.upside_pct >= 15
          ? `<span class="pill pill-bull" style="font-size:10px; padding:1px 6px;">🏛️ 안전마진우위</span>`
          : (r.upside_pct < -10
              ? `<span class="pill pill-fail" style="font-size:10px; padding:1px 6px;">🏛️ 할증경계</span>`
              : `<span class="pill pill-val" style="font-size:10px; padding:1px 6px;">🏛️ 밸류관찰</span>`));

    return `
      <div class="saved-item" style="align-items:center;">
        <div>
          <div class="screener-head-row">
            <strong style="color:var(--accent); white-space:nowrap;">TOP ${idx + 1}</strong>
            <strong>${escapeHtml(r.name)}</strong>
            <span style="font-size:11px; color:var(--muted); white-space:nowrap;">(${r.ticker})</span>
            <span class="pill ${badgeCls}" style="font-size:10px; padding:1px 6px;">AI ${r.smart_score}점</span>
            ${modeTag}
          </div>
          <div style="font-size:11.5px; color:#cbd5e1; margin-top:4px; line-height:1.45;">
            현재 ${Number(r.price).toLocaleString()}원 → 적정 <strong style="color:#34d399;">${Number(r.fair_price).toLocaleString()}원</strong>
            (<span style="color:${upColor}; font-weight:800;">여력 ${upStr}</span> · ROE ${r.roe}% · ${escapeHtml(r.best_model)})
          </div>
        </div>
        <button class="refresh-btn" onclick="quickAddSectorTopCandidate('${mode}', ${idx})">+ 담기</button>
      </div>
    `;
  }).join('');
}

async function quickAddSectorTopCandidate(mode, idx) {
  const list = (SECTOR_TOP10_MAP && SECTOR_TOP10_MAP[mode]) || [];
  const cand = list[idx];
  if (!cand) return;
  const t = String(cand.ticker).padStart(6, '0');
  const wl = getUserWatchlist().filter(x => String(x.ticker).padStart(6, '0') !== t);
  wl.unshift({ ticker: t, name: cand.name, target_per: cand.target_per || 'auto', sector: cand.sector });
  saveUserWatchlist(wl);
  await syncWatchlistDisplay();
  alert(`${cand.name} (${t}) 종목이 관심종목 카드에 추가되었습니다!`);
}

function runUndervaluedScan(groupMode = 'all', btn = null) {
  SMART_SCAN_FILTER = groupMode;
  if (btn) {
    btn.parentElement.querySelectorAll('.filter-btn').forEach(b => b.classList.remove('active'));
    btn.classList.add('active');
  }
  renderSmartScreenerRows(groupMode);
}

/* ----------------------------------------------------------------------------
 * 7. 추적 레이더(track-radar) 초기화 진입점
 * -------------------------------------------------------------------------- */
function initTrackRadarValuation(data, fallbackData) {
  CURRENT_VALUATION_DATA = data || { valuation: { stocks: [], ai_undervalued_by_sector: { by_sector: {} } } };
  if (fallbackData) FALLBACK_VALUATION_DATA = fallbackData;
  syncStrategyUI();
  renderMarketValuationSection(CURRENT_VALUATION_DATA);
  syncWatchlistDisplay();
  renderSavedCalcs();
  SECTOR_TOP10_MAP = loadSectorTop10FromData();
  refreshSmartScreenerLive(false);
}

/* ----------------------------------------------------------------------------
 * 8. 이관용 HTML 마크업 & CSS 템플릿 (track-radar 페이지에 그대로 삽입 가능)
 * -------------------------------------------------------------------------- */
const VALUATION_TAB_HTML = `
<section id="tab-val" class="tab-pane active">
  <div class="strategy-bar" aria-label="투자 전략 기준 전환">
    <div class="strategy-seg" role="tablist">
      <button type="button" class="strategy-btn" data-mode="short" onclick="setStrategyMode('short')">
        <span class="sb-title">⚡ 단기 스윙</span>
        <span class="sb-sub">5~15일 · 수급70:밸류30</span>
      </button>
      <button type="button" class="strategy-btn active" data-mode="mid" onclick="setStrategyMode('mid')">
        <span class="sb-title">🏛️ 중기 보유</span>
        <span class="sb-sub">20~60일 · 수급30:밸류70</span>
      </button>
    </div>
    <div class="strategy-ribbon mode-mid js-strategy-ribbon"></div>
  </div>

  <div class="card hero">
    <div class="card-title" style="margin-bottom:6px;">
      <span>💎 코스피 시장 밸류에이션 (AI 연동)</span>
      <span id="mktValBadge" class="pill pill-bull">--</span>
    </div>
    <div class="val-metrics" id="mktValGrid"></div>
    <div id="mktValModeNote" class="mode-callout mid" style="display:none;"></div>
    <p class="verdict-desc" id="mktValComment"></p>
  </div>

  <div class="card">
    <div class="card-title">
      <span>⚙️ 종목명 입력 → 코드 자동 & AI 목표PER</span>
      <span id="wlCountBadge" class="pill pill-val">0종목</span>
    </div>
    <div class="mgr-box">
      <div class="mgr-grid">
        <div class="field">
          <label>종목명만 입력하세요</label>
          <input id="mName" type="text" placeholder="예: 포스코퓨처엠" oninput="previewAutoLookup()" />
        </div>
        <div class="field">
          <label>목표 PER (AI 자동 · 수정가능)</label>
          <input id="mTargetPer" type="number" step="0.5" placeholder="AI 자동" />
        </div>
      </div>
      <div class="auto-hint" id="mAutoPreview">
        💡 종목명을 적으면 6자리 코드와 AI 추천 목표 PER이 자동으로 세팅됩니다.
      </div>
      <div class="btn-row">
        <button class="btn-primary" onclick="addWatchlistStockSmart()">+ 종목 추가 & 적정주가 계산</button>
        <button class="btn-secondary" onclick="toggleJsonExport()">📋 JSON 복사</button>
      </div>
      <div class="chip-wrap" id="watchlistChips"></div>
      <div class="json-export-box" id="jsonExportBox">
        <div style="display:flex; justify-content:space-between; align-items:center;">
          <span style="font-size:11px; color:#cbd5e1; font-weight:700;">watchlist.json 복사용 코드</span>
          <button class="refresh-btn" onclick="copyWatchlistJson()">클립보드 복사</button>
        </div>
        <pre id="jsonExportCode"></pre>
      </div>
    </div>

    <div class="card-title" style="margin-top:6px;">
      <span>📌 관심종목 적정주가 (S-RIM · PER · PBR)</span>
      <div class="filter-row">
        <button class="filter-btn active" onclick="renderStocks('all', this)">전체</button>
        <button class="filter-btn" onclick="renderStocks('under', this)">저평가만</button>
      </div>
    </div>
    <div id="watchlistContainer"></div>
  </div>

  <div class="card">
    <div class="card-title">
      <span>🧠 상장 전수 스캔 · 섹터별 TOP 10</span>
      <div style="display:flex; align-items:center; gap:6px; flex-wrap:wrap;">
        <span id="screenerModeBadge" class="pill pill-val">🏛️ 중기 안전마진</span>
        <button class="refresh-btn" onclick="refreshSmartScreenerLive(true)">⚡ 실시간 시세반영</button>
      </div>
    </div>
    <div id="screenerSummaryNote" style="font-size:12px; color:var(--muted); margin-bottom:10px; line-height:1.45;"></div>
    <div class="filter-row" style="margin-bottom:10px;">
      <button class="filter-btn active" onclick="runUndervaluedScan('all', this)">전체 TOP10</button>
      <button class="filter-btn" onclick="runUndervaluedScan('semi', this)">반도체·IT TOP10</button>
      <button class="filter-btn" onclick="runUndervaluedScan('battery', this)">2차전지 TOP10</button>
      <button class="filter-btn" onclick="runUndervaluedScan('ind', this)">방산·전력·차 TOP10</button>
      <button class="filter-btn" onclick="runUndervaluedScan('fin', this)">금융·배당 TOP10</button>
      <button class="filter-btn" onclick="runUndervaluedScan('bio', this)">바이오·플랫폼 TOP10</button>
    </div>
    <div id="undervaluedScanList"></div>
  </div>

  <div class="card">
    <div class="card-title">
      <span>🧮 즉석 종목 적정주가 계산기</span>
      <span id="calcModeBadge" class="pill pill-val">🏛️ 중기 안전마진</span>
    </div>
    <div class="calc-grid">
      <div class="field full"><label>종목명</label><input id="cName" type="text" placeholder="예: 대덕전자" /></div>
      <div class="field"><label>현재가 (원)</label><input id="cPrice" type="number" placeholder="24800" /></div>
      <div class="field"><label>주당순자산 BPS (원)</label><input id="cBps" type="number" placeholder="19400" /></div>
      <div class="field"><label>주당순이익 EPS (원)</label><input id="cEps" type="number" placeholder="1650" /></div>
      <div class="field"><label>예상 ROE (%)</label><input id="cRoe" type="number" step="0.1" placeholder="8.5" /></div>
      <div class="field"><label>적정 목표 PER (배)</label><input id="cTargetPer" type="number" step="0.5" value="14.5" /></div>
      <div class="field"><label>요구수익률 할인율 (%)</label><input id="cReq" type="number" step="0.5" value="8.5" /></div>
    </div>
    <button class="btn-primary" onclick="runQuickCalc()">적정주가 즉시 계산 & 저장</button>
    <div id="calcResult" class="calc-result"></div>
    <div id="savedCalcs"></div>
  </div>
</section>
`;

const VALUATION_UI_CSS = `
.mgr-box { background: var(--card-2); border: 1px solid #2d4270; border-radius: 14px; padding: 13px; margin-bottom: 14px; }
.mgr-grid { display: grid; grid-template-columns: 1.3fr 0.7fr; gap: 8px; margin-bottom: 9px; }
.field { display: flex; flex-direction: column; gap: 4px; }
.field label { font-size: 11px; color: var(--muted); font-weight: 600; }
.field input { background: #0b1120; border: 1px solid var(--border); border-radius: 9px; color: #f8fafc; padding: 9px 10px; font-size: 13px; font-weight: 600; width: 100%; }
.auto-hint { font-size: 11px; color: #7dd3fc; background: rgba(56,189,248,0.08); border-radius: 8px; padding: 7px 10px; margin-bottom: 9px; line-height: 1.45; }
.btn-row { display: grid; grid-template-columns: 2fr 1fr; gap: 8px; }
.btn-primary { width: 100%; padding: 10px; border: none; border-radius: 10px; cursor: pointer; background: linear-gradient(135deg, #0284c7, #6366f1); color: #fff; font-size: 13px; font-weight: 800; }
.btn-secondary { width: 100%; padding: 10px; border: 1px solid var(--border); border-radius: 10px; cursor: pointer; background: #0b1120; color: #cbd5e1; font-size: 12px; font-weight: 700; }
.chip-wrap { display: flex; flex-wrap: wrap; gap: 6px; margin-top: 10px; }
.wl-chip { display: inline-flex; align-items: center; gap: 6px; background: #0b1120; border: 1px solid var(--border); border-radius: 999px; padding: 5px 10px; font-size: 11.5px; font-weight: 700; color: #e2e8f0; }
.wl-chip button { background: none; border: none; color: #f87171; font-weight: 900; cursor: pointer; padding: 0 2px; font-size: 13px; line-height: 1; }
.json-export-box { margin-top: 10px; background: #0b1120; border: 1px solid var(--border); border-radius: 10px; padding: 10px; display: none; }
.json-export-box pre { margin: 6px 0 0; font-size: 11px; color: #7dd3fc; overflow-x: auto; white-space: pre-wrap; word-break: break-all; max-height: 150px; }
.val-metrics { display: grid; grid-template-columns: repeat(4, 1fr); gap: 7px; margin: 12px 0; }
.val-metric-box { background: rgba(11,17,32,0.65); border: 1px solid var(--border); border-radius: 10px; padding: 9px 6px; text-align: center; }
.stock-card { background: var(--card-2); border: 1px solid var(--border); border-radius: 14px; padding: 14px; margin-bottom: 11px; }
.stock-head { display: flex; justify-content: space-between; align-items: flex-start; gap: 8px; margin-bottom: 10px; }
.price-pair { display: flex; justify-content: space-between; align-items: baseline; flex-wrap: wrap; gap: 4px 10px; margin-bottom: 7px; }
.models-grid { display: grid; grid-template-columns: repeat(3, 1fr); gap: 6px; margin: 10px 0; }
.model-box { background: rgba(11,17,32,0.6); border-radius: 9px; padding: 7px 6px; text-align: center; border: 1px solid transparent; }
.model-box.top-model { border-color: rgba(167,139,250,0.55); background: rgba(167,139,250,0.1); }
.per-edit-bar { display: flex; align-items: center; justify-content: space-between; flex-wrap: wrap; gap: 6px 8px; background: rgba(11,17,32,0.55); border: 1px solid var(--border); border-radius: 10px; padding: 8px 10px; margin-bottom: 8px; font-size: 11.5px; }
.per-edit-controls { display: flex; align-items: center; gap: 5px; flex-shrink: 0; }
.per-mini-inp { width: 64px; background: #131c31; border: 1px solid var(--accent); border-radius: 7px; color: #fff; font-size: 12px; font-weight: 800; padding: 4px 6px; text-align: center; }
.per-save-btn { background: var(--accent); color: #0b1120; border: none; border-radius: 7px; padding: 5px 8px; font-size: 11px; font-weight: 800; cursor: pointer; white-space: nowrap; flex-shrink: 0; }
.per-auto-btn { background: var(--card-2); color: #c4b5fd; border: 1px solid rgba(167,139,250,0.4); border-radius: 7px; padding: 5px 7px; font-size: 10.5px; font-weight: 700; cursor: pointer; white-space: nowrap; flex-shrink: 0; }
.ai-tune-box { font-size: 11.5px; color: #ddd6fe; background: rgba(139,92,246,0.12); border: 1px solid rgba(139,92,246,0.28); border-radius: 9px; padding: 8px 10px; margin-bottom: 8px; line-height: 1.5; }
.calc-grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 9px; margin-bottom: 12px; }
.field.full { grid-column: span 2; }
.calc-result { margin-top: 12px; background: rgba(16,185,129,0.09); border: 1px solid rgba(52,211,153,0.35); border-radius: 12px; padding: 12px; display: none; }
.saved-item { display: flex; justify-content: space-between; align-items: center; gap: 10px; background: var(--card-2); border-radius: 10px; padding: 9px 11px; margin-top: 8px; font-size: 12px; }
.saved-item > div:first-child { min-width: 0; flex: 1; }
.del-btn { background: rgba(239,68,68,0.16); color: #f87171; border: none; border-radius: 6px; padding: 4px 8px; font-size: 11px; font-weight: 700; cursor: pointer; white-space: nowrap; flex-shrink: 0; }
.screener-head-row { display: flex; align-items: center; flex-wrap: wrap; gap: 4px 6px; font-size: 13px; }
`;

if (typeof module !== 'undefined' && module.exports) {
  module.exports = {
    DEFAULT_WL,
    STRATEGY_META,
    KNOWN_STOCKS,
    VALUATION_TAB_HTML,
    VALUATION_UI_CSS,
    computeFairPriceClient,
    initTrackRadarValuation,
    setStrategyMode,
    syncStrategyUI,
    renderMarketValuationSection,
    renderStocks,
    renderQuickCalcResult,
    runQuickCalc,
    renderSmartScreenerRows,
    refreshSmartScreenerLive
  };
}
