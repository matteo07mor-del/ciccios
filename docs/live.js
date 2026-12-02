/* =====================================================================
   Screener live
   Mentre la pagina e' aperta e Wall Street e' in seduta, aggiorna ogni 2 minuti
   i titoli candidati (prime 5 di ogni lista, qualificati e a un filtro dai requisiti).

   Come funziona: la scansione su GitHub (screeners.py) salva in data.json, per ogni
   candidato, lo stato degli indicatori alla fine dell'ultima seduta completa
   (screeners.live). Qui si aggiunge solo la quotazione live e si ricalcolano i filtri
   con le STESSE formule di screeners.evaluate(): se cambi un filtro la', cambialo
   anche in evalLive() qui sotto (stesso ordine dei controlli).
   Quotazioni: Yahoo Finance tramite proxy pubblici, nessuna chiave API. Possibile ritardo.
   ===================================================================== */
(function () {
  'use strict';

  const LIVE_MS = 2 * 60 * 1000;      // aggiornamento live ogni 2 minuti
  const RELOAD_MS = 10 * 60 * 1000;   // ricontrolla data.json (nuova scansione) ogni 10 minuti
  const MIN_MINUTES = 30;             // prima mezz'ora di seduta: niente live (come screeners.py)
  const CONCURRENCY = 4;
  // stessa curva di screeners.VOLUME_CURVE (quota del volume giornaliero scambiata dopo N minuti)
  const VOLUME_CURVE = [[0, 0], [30, .13], [60, .21], [90, .28], [120, .34], [150, .40], [180, .45],
    [210, .50], [240, .55], [270, .60], [300, .66], [330, .73], [360, .82], [390, 1]];

  /* ------------------------- orario di New York ------------------------- */
  const NY = new Intl.DateTimeFormat('en-US', { timeZone: 'America/New_York', hourCycle: 'h23', weekday: 'short',
    year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit' });
  function nyParts(ms) {
    const p = {};
    NY.formatToParts(new Date(ms)).forEach(x => { p[x.type] = x.value; });
    return p;
  }
  const nyDate = ms => { const p = nyParts(ms); return p.year + '-' + p.month + '-' + p.day; };
  function volumeShare(m) {
    let share = 1;
    for (let i = 0; i < VOLUME_CURVE.length - 1; i++) {
      const [m0, s0] = VOLUME_CURVE[i], [m1, s1] = VOLUME_CURVE[i + 1];
      if (m0 <= m && m <= m1) { share = s0 + (s1 - s0) * (m - m0) / (m1 - m0); break; }
    }
    return Math.max(share, 0.05);
  }
  function session(now) {
    const p = nyParts(now), minutes = (+p.hour) * 60 + (+p.minute) - 570;
    const open = !['Sat', 'Sun'].includes(p.weekday) && minutes >= 0 && minutes < 390;
    return { open, minutes, date: p.year + '-' + p.month + '-' + p.day, share: open ? volumeShare(minutes) : 1 };
  }
  // giorni feriali compresi strettamente tra due date (AAAA-MM-GG): 0 = sedute consecutive
  function weekdaysBetween(a, b) {
    let n = 0;
    const d = new Date(a + 'T12:00:00Z'), end = new Date(b + 'T12:00:00Z');
    for (d.setUTCDate(d.getUTCDate() + 1); d < end; d.setUTCDate(d.getUTCDate() + 1)) {
      const w = d.getUTCDay();
      if (w !== 0 && w !== 6) n++;
    }
    return n;
  }

  /* ----------------------- ricalcolo dei filtri ----------------------- */
  // st = stato di screeners.live_state(), stock = dati del titolo (notizie), p = prezzo, vol = volume del giorno
  function evalLive(st, stock, p, vol, share) {
    const d = p - st.c1;
    const ag = (st.ag * 13 + Math.max(d, 0)) / 14, al = (st.al * 13 + Math.max(-d, 0)) / 14;
    const rsi = al === 0 ? 100 : 100 - 100 / (1 + ag / al);
    const k12 = 2 / 13, k26 = 2 / 27, k9 = 2 / 10;
    const e12 = p * k12 + st.e12 * (1 - k12), e26 = p * k26 + st.e26 * (1 - k26);
    const macd = e12 - e26, sig = macd * k9 + st.sig * (1 - k9), hist = macd - sig;
    const s20 = (st.s19 + p) / 20, s50 = (st.s49 + p) / 50, s200 = (st.s199 + p) / 200;
    const avgvol = st.av, rvol = avgvol ? (vol / share) / avgvol : 0;
    const day = (p / st.c1 - 1) * 100, week = (p / st.c5 - 1) * 100, ret20 = (p / st.c20 - 1) * 100;
    const dist = (st.h20 - p) / st.h20 * 100, atrPct = st.atr / p * 100;
    const newsScore = stock.news_score || 0, catalyst = (stock.catalyst_count || 0) > 0;
    const coherent = newsScore > 0 ? day >= 0 : newsScore < 0 ? day <= 0 : false;
    const above = p > s20 && p > s50;
    const checks = {
      breakout: [p > 10, avgvol > 1e6, rvol > 1.5, rsi >= 50 && rsi <= 65, above, week >= 0 && week <= 8, dist < 3, atrPct >= 2 && atrPct <= 6],
      momentum: [avgvol > 1e6, rvol > 1.5, rsi >= 55 && rsi <= 70, day >= 1 && day <= 5, week >= 3 && week <= 10, above, hist > 0, atrPct > 2],
      reversal: [avgvol > 1e6, week < -5, rsi >= 25 && rsi <= 40, rvol > 1.2, p <= s20 || st.c1 <= st.sma20b, hist > st.hist, atrPct >= 2 && atrPct <= 6],
      catalyst: [catalyst, rvol > 1.0, coherent, avgvol > 1e6],
    };
    const tiebreak = {
      breakout: Math.min(rvol, 4) * 3 - Math.abs(dist) * 2,
      momentum: Math.min(rvol, 4) * 3 + Math.min(Math.max(week, 0), 10),
      reversal: Math.min(rvol, 4) * 3 + Math.max(0, rsi - st.rsi),
      catalyst: Math.min(rvol, 4) * 3 + Math.min(Math.abs(newsScore), 6) * 2,
    };
    const r2 = x => Math.round(x * 100) / 100, r1 = x => Math.round(x * 10) / 10, r4 = x => Math.round(x * 1e4) / 1e4;
    const fields = {
      price: r2(p), day_pct: r2(day), week_pct: r2(week), return_20d_pct: r2(ret20),
      rsi: r1(rsi), rsi_prev: r1(st.rsi), sma20: r2(s20), sma50: r2(s50), sma200: r2(s200),
      volume_ratio: r2(rvol), atr_pct: r2(atrPct), distance_high20_pct: r2(dist), high20: r2(st.h20),
      macd: r4(macd), macd_hist: r4(hist), macd_hist_prev: r4(st.hist), partial: true,
    };
    const results = {};
    Object.keys(checks).forEach(k => {
      const ok = checks[k].map(Boolean), passed = ok.filter(Boolean).length;
      results[k] = { ok: ok.map(x => x ? 1 : 0), passed, total: ok.length, qualified: passed === ok.length,
                     score: r1(passed / ok.length * 100 + tiebreak[k]) };
    });
    return { fields, results };
  }

  // applica le quotazioni a DATA (oggetto di index.html) e riordina le classifiche
  function applyQuotes(data, quotes, timeLabel) {
    const sc = data.screeners || {}, live = sc.live || {}, stocks = sc.stocks || (sc.stocks = {});
    let n = 0;
    Object.keys(quotes).forEach(sym => {
      const q = quotes[sym], st = live[sym];
      if (!q || !st || !(q.p > 0)) return;
      const stock = stocks[sym] || (stocks[sym] = {});
      const { fields, results } = evalLive(st, stock, q.p, q.vol || 0, q.share);
      Object.assign(stock, fields, { live_time: timeLabel });
      Object.keys(results).forEach(k => {
        const row = ((sc.lists || {})[k] || []).find(r => r.symbol === sym);
        if (row) Object.assign(row, results[k]);
      });
      n++;
    });
    Object.values(sc.lists || {}).forEach(list =>
      list.sort((a, b) => (b.qualified - a.qualified) || (b.passed - a.passed) || (b.score - a.score)));
    return n;
  }

  /* ----------------------------- quotazioni ----------------------------- */
  function routes(url) {
    const u = encodeURIComponent(url);
    return [
      { url },
      { url: 'https://api.allorigins.win/raw?url=' + u },
      { url: 'https://api.codetabs.com/v1/proxy/?quest=' + u },
      { url: 'https://api.allorigins.win/get?url=' + u, json: 'contents' },
      { url: 'https://corsproxy.io/?url=' + u },
    ];
  }
  let route = 0;
  async function getText(url) {
    const list = routes(url);
    for (let k = 0; k < list.length; k++) {
      const i = (route + k) % list.length;
      try {
        const ctl = new AbortController(), to = setTimeout(() => ctl.abort(), 8000);
        const r = await fetch(list[i].url, { cache: 'no-store', signal: ctl.signal });
        clearTimeout(to);
        if (!r.ok) continue;
        let t = await r.text();
        if (list[i].json) t = (JSON.parse(t) || {})[list[i].json];
        if (!t || t.length < 20) continue;
        route = i;
        return t;
      } catch (e) { /* via successiva */ }
    }
    return null;
  }
  async function quote(sym) {
    const t = await getText('https://query1.finance.yahoo.com/v8/finance/chart/' + encodeURIComponent(sym) + '?range=1d&interval=5m');
    if (!t) return null;
    try {
      const r = JSON.parse(t).chart.result[0], m = r.meta;
      const vols = (((r.indicators || {}).quote || [{}])[0].volume || []).filter(v => v != null);
      const vol = m.regularMarketVolume != null ? m.regularMarketVolume : vols.reduce((a, b) => a + b, 0);
      return { p: m.regularMarketPrice, vol, t: (m.regularMarketTime || 0) * 1000 };
    } catch (e) { return null; }
  }
  async function pool(items, fn) {
    const out = new Array(items.length); let next = 0;
    await Promise.all(Array.from({ length: Math.min(CONCURRENCY, items.length) }, async () => {
      while (next < items.length) { const i = next++; out[i] = await fn(items[i]).catch(() => null); }
    }));
    return out;
  }

  /* ------------------------------ pagina ------------------------------ */
  const now = () => (typeof window !== 'undefined' && window.__liveNow) || Date.now();
  const hhmm = ms => new Date(ms).toLocaleTimeString('it-IT', { hour: '2-digit', minute: '2-digit' });
  function setStatus(text, on) {
    const el = document.getElementById('live-status');
    if (el) el.innerHTML = '<span style="display:inline-block;width:8px;height:8px;border-radius:50%;margin-right:6px;background:' +
      (on ? '#36d777' : '#aaa0b7') + '"></span>' + text;
  }
  let busy = false;
  async function tick() {
    if (busy || typeof DATA === 'undefined' || !DATA.screeners) return;
    const s = session(now()), live = DATA.screeners.live || {};
    if (!s.open) { setStatus('Live: mercato USA chiuso · dati dell’ultima scansione', false); return; }
    if (s.minutes < MIN_MINUTES) { setStatus('Live: attivo dopo i primi 30 minuti di seduta (dalle ' + hhmm(now() + (MIN_MINUTES - s.minutes) * 60000) + ')', false); return; }
    // lo stato di base deve essere la seduta completa precedente a oggi
    const syms = Object.keys(live).filter(k => live[k].d < s.date && weekdaysBetween(live[k].d, s.date) === 0);
    if (!syms.length) { setStatus('Live: in attesa della prossima scansione di GitHub', false); return; }
    busy = true;
    setStatus('Live: aggiornamento di ' + syms.length + ' titoli...', true);
    try {
      const got = await pool(syms, quote), quotes = {};
      syms.forEach((sym, i) => {
        const q = got[i];
        if (q && q.p > 0 && nyDate(q.t) === s.date) quotes[sym] = Object.assign(q, { share: s.share });
      });
      const n = applyQuotes(DATA, quotes, hhmm(now()));
      if (n) {
        if (typeof refreshViews === 'function') refreshViews();
        setStatus('Live: ' + n + '/' + syms.length + ' titoli aggiornati alle ' + hhmm(now()) +
          ' · prossimo aggiornamento tra 2 minuti · quotazioni Yahoo, possibile ritardo', true);
      } else {
        setStatus('Live: quotazioni non raggiungibili, restano i dati della scansione · riprovo tra 2 minuti', false);
      }
    } finally { busy = false; }
  }
  function start() {
    document.addEventListener('screeners-ready', () => tick());
    setInterval(() => { if (document.visibilityState === 'visible') tick(); }, LIVE_MS);
    setInterval(() => { if (document.visibilityState === 'visible' && typeof loadData === 'function') loadData(); }, RELOAD_MS);
    document.addEventListener('visibilitychange', () => {
      if (document.visibilityState === 'visible' && typeof loadData === 'function') loadData();
    });
    if (typeof DATA !== 'undefined' && DATA.screeners && DATA.screeners.updated) tick();
  }

  const api = { evalLive, applyQuotes, session, weekdaysBetween, volumeShare, nyDate };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  else { window.__live = api; if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', start); else start(); }
})();
