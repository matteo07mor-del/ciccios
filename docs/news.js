/* =====================================================================
   Radar news - notizie live che possono muovere i titoli
   File autonomo: aggiunge la scheda "News" accanto a Tutte / Breakout / Rimbalzo
   e crea da solo la sua sezione e il suo stile. Per attivarlo basta, in index.html, prima di </body>:
       <script src="news.js" defer></script>
   Fonti: 1) archivio GitHub (news_fetch.py, ogni 20 minuti): news.json completo al primo
   avvio, poi solo news-latest.json (ultime 6 ore); 2) Yahoo Finance e Google News lette dal
   browser, limitate alle ultime 24 ore quando la cache e' gia' piena. Nessuna chiave API.
   Cache: le notizie gia' scaricate restano nel browser (localStorage, 7 giorni). Aprendo la
   scheda News si vedono subito dalla cache; si scaricano solo le notizie nuove e solo se
   l'ultimo aggiornamento e' piu' vecchio di REFRESH_MS.
   ===================================================================== */
(function () {
  'use strict';

  /* ------------------------- impostazioni ------------------------- */
  const DEFAULT_WATCH = ['NVDA', 'AAPL', 'MSFT', 'AMZN', 'META', 'GOOGL', 'TSLA', 'AVGO'];
  const NAMES = {
    NVDA: 'Nvidia', AAPL: 'Apple', MSFT: 'Microsoft', AMZN: 'Amazon', META: 'Meta Platforms', GOOGL: 'Alphabet Google',
    GOOG: 'Alphabet Google', TSLA: 'Tesla', AVGO: 'Broadcom', AMD: 'AMD', INTC: 'Intel', NFLX: 'Netflix', COST: 'Costco',
    ADBE: 'Adobe', CSCO: 'Cisco', QCOM: 'Qualcomm', TXN: 'Texas Instruments', MU: 'Micron', PLTR: 'Palantir',
    ORCL: 'Oracle', CRM: 'Salesforce', PYPL: 'PayPal', SBUX: 'Starbucks', PEP: 'PepsiCo', MDLZ: 'Mondelez',
    CCEP: 'Coca-Cola Europacific', VRTX: 'Vertex Pharmaceuticals', CDW: 'CDW', ASML: 'ASML', ARM: 'Arm Holdings',
    SMCI: 'Supermicro', CRWV: 'CoreWeave', NBIS: 'Nebius', TSM: 'TSMC', IBM: 'IBM', DIS: 'Disney', BA: 'Boeing',
    JPM: 'JPMorgan', LLY: 'Eli Lilly', NVO: 'Novo Nordisk', UBER: 'Uber', SHOP: 'Shopify', COIN: 'Coinbase'
  };
  const nameOf = s => NAMES[s] || null;
  const REFRESH_MS = 10 * 60 * 1000;     // nuove notizie al massimo ogni 10 minuti (prima: cache)
  const FULL_ARCHIVE_MS = 5.5 * 3600e3;   // oltre questo intervallo serve l'archivio completo
  const CACHE_MAX = 1500;                 // notizie massime conservate nel browser
  const K_CACHE = 'segnali-news-cache-v1';
  const MAX_AGE_H = 7 * 24;               // notizie piu' vecchie di 7 giorni ignorate
  const PERIODS = { '1': 24, '2': 48, '7': 168 };   // filtro periodo (ore)
  const CONCURRENCY = 4;                  // richieste contemporanee
  const K_WATCH = 'segnali-news-watch', K_HIDE = 'segnali-news-hide',
        K_SEEN = 'segnali-news-seen', K_NOTIFY = 'segnali-news-notify', K_FILTER = 'segnali-news-filter', K_MODE = 'segnali-news-mode', K_PERIOD = 'segnali-news-period';

  /* Catalizzatori: [espressione, peso, spiegazione in italiano].
     Peso positivo = notizia favorevole, negativo = sfavorevole. */
  const RULES = [
    [/\b(reinstat\w*|rehir\w*|comeback)\b|\bback as (ceo|chief|president)\b|\b(returns?|returned|returning)\b.{0,30}\b(as ceo|as chief|ceo|chief executive|to the helm|helm)\b|\b(brings?|brought|bringing)\b.{0,40}\bback\b|\breverses? course\b|reintegrat\w*|torna (alla guida|ceo|al vertice)|ritorno (di|del|al vertice)/i, 3, 'vertice reintegrato'],
    [/\b(returns?|returned)\b to \b(nvidia|apple|microsoft|amazon|meta|alphabet|google|tesla|broadcom|intel|amd|openai|the company|work)\b|'s return\b/i, 2, 'ritorno al vertice'],
    [/\b(beats?|tops?|surpass\w*|exceed\w*)\b.{0,40}\b(estimates?|expectations?|forecasts?|consensus)\b|sopra le (stime|attese)|batte le stime/i, 2, 'risultati sopra le stime'],
    [/\b(raises?|lifts?|boosts?|hikes?)\b.{0,30}\b(guidance|outlook|forecast)\b|alza (le stime|la guidance)/i, 3, 'previsioni alzate'],
    [/\bupgrad\w*\b|promoss\w*|alza il (rating|target)|price target (raised|hike)|raises? (price )?target/i, 2, 'promozione degli analisti'],
    [/\b(buyback|share repurchase|repurchase program)\b|riacquisto di azioni/i, 2, 'riacquisto di azioni'],
    [/\b(fda approv\w*|approval from|wins? approval|clears?)\b|approvazione/i, 2, 'approvazione ottenuta'],
    [/\b(wins?|lands?|secures?|awarded)\b.{0,30}\b(contract|deal|order)\b|\b(partnership|strategic alliance)\b|accordo|commessa/i, 1, 'contratto o accordo'],
    [/\b(to be acquired|takeover bid|buyout offer|agrees? to be bought)\b|offerta di acquisto|opa\b/i, 3, 'possibile acquisizione'],
    [/\b(record (revenue|sales|profit)|all-time high)\b|ricavi record/i, 1, 'risultati record'],
    [/\b(dividend (hike|increase)|raises? dividend)\b|aumenta il dividendo/i, 1, 'dividendo aumentato'],
    [/\b(launch(es|ed|ing)?|unveil\w*|introduc(es|ed|ing)|debut\w*|rolls? out|rolled out|releas(es|ed|ing)|announc(es|ed|ing) new|showcas\w*|reveal\w*)\b.{0,60}\b(new|next[- ]gen\w*|chips?|models?|products?|devices?|phones?|iphone|ipad|mac|gpus?|processors?|platform|service|ai|agent|feature|cars?|vehicles?|robotaxi|drug|therap\w*|app|console|headset|glasses|software|subscription)\b|\b(launch event|product launch|new product line)\b|presenta (il |la |i |le )?nuov\w*|lancia (il |la |i |le )?nuov\w*|lancio (del|della|di)|nuovo prodotto/i, 2, 'nuovo prodotto'],
    [/\b(delay\w*|postpon\w*|push(es|ed)? back|scrap\w*|cancel\w*|halt\w*|pull(s|ed)?)\b.{0,30}\b(launch|release|rollout|product|model|chip|device)\b|\b(launch|release)\b.{0,20}\b(delayed|postponed|pushed back)\b|rinvia(to)? il lancio|lancio rinviato/i, -2, 'lancio rinviato o cancellato'],
    [/\b(rebound\w*|rall(y|ies)|surg\w*|soar\w*|jumps?|skyrocket\w*)\b|rimbalz\w*|vola\b|balzo/i, 1, 'forte rialzo in corso'],
    [/\b(resign\w*|steps? down|ousted|fired|departure of)\b|dimission\w*|lascia la guida/i, -3, 'uscita del vertice'],
    [/\b(miss(es|ed)?)\b.{0,40}\b(estimates?|expectations?|forecasts?)\b|sotto le (stime|attese)/i, -2, 'risultati sotto le stime'],
    [/\b(cuts?|lowers?|slashes?|withdraws?)\b.{0,30}\b(guidance|outlook|forecast)\b|taglia le (stime|previsioni)/i, -3, 'previsioni tagliate'],
    [/\bdowngrad\w*\b|bocciat\w*|taglia il (rating|target)|price target (cut|lowered)/i, -2, 'bocciatura degli analisti'],
    [/\b(probe|investigation|subpoena|antitrust|lawsuit|sued|fraud|sec charges?)\b|indagine|causa legale|antitrust/i, -2, 'indagine o causa legale'],
    [/\b(recall\w*|outage|breach|hack\w*|export (ban|curbs?|restrictions?))\b|richiamo|blocco delle esportazioni/i, -2, 'problema operativo o normativo'],
    [/\b(layoffs?|job cuts?|bankruptcy|chapter 11|going concern)\b|licenziament\w*|fallimento/i, -2, 'tagli o crisi'],
    [/\b(plunges?|plummets?|tumbles?|sinks?|crash\w*|sell-?off|slump\w*)\b|crollo|crolla|tonfo/i, -1, 'forte ribasso in corso'],
  ];

  /* --------------------------- utilita' --------------------------- */
  const $ = id => document.getElementById(id);
  const esc = s => String(s == null ? '' : s).replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]));
  const load = (k, d) => { try { const v = JSON.parse(localStorage.getItem(k)); return v == null ? d : v; } catch (e) { return d; } };
  const save = (k, v) => { try { localStorage.setItem(k, JSON.stringify(v)); } catch (e) {} };
  const ago = t => {
    const m = Math.max(0, Math.round((Date.now() - t) / 60000));
    if (m < 1) return 'adesso';
    if (m < 60) return m + ' min fa';
    const h = Math.round(m / 60);
    return h < 24 ? h + ' h fa' : Math.round(h / 24) + ' g fa';
  };
  const norm = s => s.toLowerCase().replace(/\s+-\s+[^-]+$/, '').replace(/[^a-z0-9 ]/g, '').replace(/\s+/g, ' ').trim().slice(0, 80);

  function proxied(url) {
    const u = encodeURIComponent(url);
    return [
      { url },
      { url: 'https://api.allorigins.win/raw?url=' + u },
      { url: 'https://api.codetabs.com/v1/proxy/?quest=' + u },
      { url: 'https://api.allorigins.win/get?url=' + u, json: 'contents' },
      { url: 'https://corsproxy.io/?url=' + u },
    ];
  }
  let OKREQ = 0, KOREQ = 0;
  let route = 0;
  async function getText(url) {
    const list = proxied(url);
    for (let k = 0; k < list.length; k++) {
      const i = (route + k) % list.length;
      try {
        const ctl = new AbortController(), to = setTimeout(() => ctl.abort(), 9000);
        const r = await fetch(list[i].url, { cache: 'no-store', signal: ctl.signal });
        clearTimeout(to);
        if (!r.ok) continue;
        let t = await r.text();
        if (list[i].json) t = (JSON.parse(t) || {})[list[i].json];
        if (!t || t.length < 20) continue;
        route = i; OKREQ++;
        return t;
      } catch (e) { /* via successiva */ }
    }
    KOREQ++;
    return null;
  }
  async function pool(items, fn) {
    const out = new Array(items.length); let next = 0;
    await Promise.all(Array.from({ length: Math.min(CONCURRENCY, items.length) }, async () => {
      while (next < items.length) { const i = next++; out[i] = await fn(items[i]).catch(() => null); }
    }));
    return out;
  }

  const periodH = () => PERIODS[String(load(K_PERIOD, '7'))] || 168;
  const periodText = () => ({ 24: 'nelle ultime 24 ore', 48: 'nelle ultime 48 ore', 168: 'negli ultimi 7 giorni' })[periodH()];
  function dayLabel(t) {
    const d = new Date(t), today = new Date(); today.setHours(0, 0, 0, 0);
    const diff = Math.round((today - new Date(d.getFullYear(), d.getMonth(), d.getDate())) / 86400e3);
    if (diff <= 0) return 'Oggi';
    if (diff === 1) return 'Ieri';
    return d.toLocaleDateString('it-IT', { weekday: 'long', day: 'numeric', month: 'long' });
  }

  function classify(title) {
    let score = 0; const tags = [];
    const seenLabels = new Set();
    for (const [re, w, label] of RULES) {
      if (!re.test(title)) continue;
      // "ritorno al vertice" e "vertice reintegrato" sono lo stesso evento: contalo una volta sola
      if (label === 'ritorno al vertice' && seenLabels.has('vertice reintegrato')) continue;
      seenLabels.add(label); score += w; tags.push({ label, w });
    }
    // "rinvia il lancio del nuovo modello" non e' un lancio: conta solo il rinvio
    if (tags.some(t => t.label === 'lancio rinviato o cancellato')) {
      const i = tags.findIndex(t => t.label === 'nuovo prodotto');
      if (i >= 0) { score -= tags[i].w; tags.splice(i, 1); }
    }
    return { score, tags, launch: tags.some(t => t.label === 'nuovo prodotto') };
  }

  /* ----------------------------- fonti ----------------------------- */
  async function yahooNews(sym) {
    const t = await getText('https://query1.finance.yahoo.com/v1/finance/search?q=' + encodeURIComponent(sym) + '&newsCount=20&quotesCount=0');
    if (!t) return [];
    try {
      return (JSON.parse(t).news || []).map(n => {
        const res = ((n.thumbnail || {}).resolutions || []).filter(r => r.url);
        const img = res.length ? (res.find(r => r.width >= 300 && r.width <= 800) || res[0]).url : null;
        return { title: n.title, link: n.link, source: n.publisher || 'Yahoo Finance', img,
                 t: (n.providerPublishTime || 0) * 1000, tickers: n.relatedTickers || [], sym };
      });
    } catch (e) { return []; }
  }
  // testo semplice da HTML (riassunti dei feed RSS)
  function plain(html) {
    if (!html) return '';
    const d = new DOMParser().parseFromString('<div>' + html + '</div>', 'text/html');
    return (d.body.textContent || '').replace(/\s+/g, ' ').trim();
  }
  function rssParse(t, sym, defSource, strip) {
    const xml = new DOMParser().parseFromString(t, 'text/xml');
    return [...xml.querySelectorAll('item')].slice(0, 40).map(it => {
      let title = ((it.querySelector('title') || {}).textContent || '').trim();
      if (strip) title = title.replace(/\s+-\s+[^-]+$/, '');
      const src = (it.querySelector('source') || {}).textContent || defSource;
      let summary = plain((it.querySelector('description') || {}).textContent || '');
      // Google News ripete il titolo nel riassunto: in quel caso non serve
      if (summary && norm(summary).indexOf(norm(title).slice(0, 40)) === 0) summary = '';
      const media = it.getElementsByTagName('media:content')[0] || it.getElementsByTagName('enclosure')[0];
      const img = media && /^https?:/.test(media.getAttribute('url') || '') ? media.getAttribute('url') : null;
      return { title, link: ((it.querySelector('link') || {}).textContent || '').trim(), source: src,
               summary: summary.slice(0, 320), img,
               t: Date.parse((it.querySelector('pubDate') || {}).textContent) || 0, tickers: [], sym };
    });
  }
  async function googleNews(query, sym) {
    const url = 'https://news.google.com/rss/search?q=' + encodeURIComponent(query) + '&hl=en-US&gl=US&ceid=US:en';
    const t = await getText(url);
    if (!t) return [];
    try { return rssParse(t, sym, 'Google News', true); } catch (e) { return []; }
  }
  async function rssFeed(url, defSource) {
    const t = await getText(url);
    if (!t) return [];
    try { return rssParse(t, null, defSource, false); } catch (e) { return []; }
  }
  async function quote(sym) {
    const t = await getText('https://query1.finance.yahoo.com/v8/finance/chart/' + encodeURIComponent(sym) + '?range=1mo&interval=1d');
    if (!t) return null;
    try {
      const r = JSON.parse(t).chart.result[0], m = r.meta;
      const closes = (r.indicators.quote[0].close || []).filter(v => v != null);
      const highs = (r.indicators.quote[0].high || []).filter(v => v != null);
      const p = m.regularMarketPrice, prev = m.chartPreviousClose && closes.length > 1 ? closes[closes.length - 2] : m.previousClose;
      const hi = Math.max(...highs, p);
      return { p, day: prev ? (p / prev - 1) * 100 : null, fromHigh: hi ? (p / hi - 1) * 100 : null };
    } catch (e) { return null; }
  }

  let ARCHIVE_T = null, ARCHIVE_N = 0;
  // archivio GitHub: completo solo se la cache e' vuota o troppo vecchia, altrimenti solo le ultime 6 ore
  async function archiveNews() {
    const needFull = !CACHE.archive || Date.now() - CACHE.archive > FULL_ARCHIVE_MS;
    const files = needFull ? ['news.json'] : ['news-latest.json', 'news.json'];
    for (const f of files) {
      try {
        // no-cache: il browser rivalida (304 se il file non e' cambiato) invece di riscaricarlo
        const r = await fetch(f, { cache: 'no-cache' });
        if (!r.ok) continue;
        const d = await r.json();
        const upd = d.updated ? Date.parse(d.updated) : null;
        // file "ultime 6 ore" piu' recente della cache ma con un buco rispetto a essa: serve il completo
        if (f === 'news-latest.json' && d.since && CACHE.archive && d.since > CACHE.archive) continue;
        ARCHIVE_T = upd; ARCHIVE_N = (d.items || []).length;
        if (upd) CACHE.archive = upd;
        return (d.items || []).map(n => Object.assign({}, n, { t: typeof n.t === 'number' ? n.t : Date.parse(n.t) || 0 }));
      } catch (e) { /* file successivo */ }
    }
    return [];
  }

  /* ----------------------------- cache ----------------------------- */
  // { items: [...], quotes: {...}, fetched: ms ultimo aggiornamento, archive: ms versione archivio }
  let CACHE = { items: [], quotes: {}, fetched: 0, archive: 0 };
  function loadCache() {
    const c = load(K_CACHE, null);
    if (!c || !Array.isArray(c.items)) return;
    const cutoff = Date.now() - MAX_AGE_H * 3600e3;
    CACHE = { items: c.items.filter(n => n && n.title && n.t >= cutoff), quotes: c.quotes || {},
              fetched: c.fetched || 0, archive: c.archive || 0 };
  }
  function saveCache() {
    const cutoff = Date.now() - MAX_AGE_H * 3600e3;
    let items = ITEMS.filter(n => n.t >= cutoff).slice(0, CACHE_MAX)
      .map(n => ({ title: n.title, link: n.link, source: n.source, summary: n.summary || '', img: n.img || null,
                   t: n.t, sym: n.sym || null, score: n.score, tags: n.tags, launch: n.launch }));
    // se lo spazio del browser non basta, conserva le notizie piu' recenti
    while (items.length) {
      try {
        localStorage.setItem(K_CACHE, JSON.stringify({ items, quotes: QUOTES, fetched: CACHE.fetched, archive: CACHE.archive }));
        return;
      } catch (e) { items = items.slice(0, Math.floor(items.length / 2)); }
    }
  }
  const stale = () => !CACHE.fetched || Date.now() - CACHE.fetched > REFRESH_MS;

  // riconosce la societa' dal titolo quando la notizia non riporta il ticker ("Nvidia reinstates Huang")
  const NAME_RE = Object.keys(NAMES).map(s => [s, new RegExp('\\b' + NAMES[s].split(' ')[0].replace(/[^A-Za-z0-9-]/g, '') + '\\b', 'i')]);
  function symFromTitle(title) {
    const m = title.match(/\((?:NASDAQ|NYSE)?:?\s?([A-Z]{1,5})\)|\b(?:NASDAQ|NYSE):\s?([A-Z]{1,5})\b/);
    if (m) return m[1] || m[2];
    for (const [s, re] of NAME_RE) if (re.test(title)) return s;
    return null;
  }

  /* ---------------------------- stato ---------------------------- */
  let SOURCES_OK = true, READY = false;   // READY: elenco dei titoli pronto (evita un primo giro a vuoto)
  let WATCH = [], ITEMS = [], QUOTES = {}, FILTER = load(K_FILTER, 'all'), busy = false, lastOk = null;

  async function baseTickers() {
    try {
      const d = await (await fetch('data.json?' + Date.now())).json();
      const lists = (d.screeners && d.screeners.lists) || {};
      const tops = Object.values(lists).flatMap(rows => (rows || []).slice(0, 5).filter(r => r.qualified).map(r => r.symbol));
      return [...new Set([...tops, ...(d.open || []), ...(d.pending || [])].map(x => x.symbol || x))];
    } catch (e) { return []; }
  }
  function buildWatch(fromApp) {
    const hide = new Set(load(K_HIDE, []));
    const user = load(K_WATCH, []);
    const all = [...new Set([...fromApp, ...user, ...DEFAULT_WATCH])].filter(s => !hide.has(s) || fromApp.includes(s));
    return all.slice(0, 20);
  }

  /* --------------------------- raccolta --------------------------- */
  // unisce nuove notizie a quelle gia' in memoria/cache; ritorna quante sono davvero nuove
  function merge(list) {
    const seen = new Map(), cutoff = Date.now() - MAX_AGE_H * 3600e3;
    ITEMS.forEach(n => { if (n.t >= cutoff) seen.set(norm(n.title), n); });
    let fresh = 0;
    (list || []).filter(Boolean).forEach(n => {
      if (!n.title || !n.t || n.t < cutoff) return;
      // ticker: quello richiesto, altrimenti estratto dal titolo (es. "(NVDA)", "NASDAQ:NVDA")
      const sym = n.sym || symFromTitle(n.title);
      const key = norm(n.title);
      const prev = seen.get(key);
      // gia' in cache e senza informazioni in piu': non serve rielaborarla
      if (prev && n.t <= prev.t && (prev.img || !n.img) && (prev.summary || !n.summary) && (prev.sym || !sym)) return;
      if (!prev) fresh++;
      seen.set(key, Object.assign({}, prev || {}, n, {
        sym: (prev && prev.sym) || sym || null,
        img: n.img || (prev && prev.img) || null,
        summary: n.summary || (prev && prev.summary) || '',
        t: Math.max(n.t, prev ? prev.t : 0) }, classify(n.title)));
    });
    ITEMS = [...seen.values()].sort((a, b) => b.t - a.t).slice(0, CACHE_MAX);
    return fresh;
  }

  async function refresh(force) {
    if (busy) return;
    if (!force && !stale()) { render(); return; }      // notizie in cache ancora fresche: nessun download
    busy = true;
    setStatus('Aggiornamento news...', '');
    OKREQ = 0; KOREQ = 0;
    let fresh = 0;
    try {
      // 1) archivio GitHub (veloce): solo le ultime 6 ore se la cache e' gia' piena; salvato subito
      fresh += merge(await archiveNews());
      if (ITEMS.length) { lastOk = new Date(); saveCache(); render(); }

      // 2) fonti live: con la cache piena bastano le ultime 24 ore
      const syms = WATCH;
      const win = CACHE.fetched && Date.now() - CACHE.fetched < 24 * 3600e3 ? '1d' : '7d';
      // le notizie citano il nome ("Nvidia"), non sempre il ticker ("NVDA"): cerca entrambi
      const q = s => nameOf(s) ? '("' + nameOf(s).split(' ')[0] + '" OR ' + s + ')' : '(' + s + ' stock)';
      const jobs = [
        ...syms.map(s => () => yahooNews(s)),
        ...syms.map(s => () => googleNews(q(s) + ' when:' + win, s)),
        ...syms.map(s => () => googleNews(q(s) + ' stock when:' + win, s)),
        // giornale di mercato: notizie generali, nessun evento specifico cercato apposta
        () => rssFeed('https://news.google.com/rss/headlines/section/topic/BUSINESS?hl=en-US&gl=US&ceid=US:en', 'Google News'),
        () => rssFeed('https://feeds.finance.yahoo.com/rss/2.0/headline?s=QQQ,SPY,DIA,%5EIXIC,%5EGSPC&region=US&lang=en-US', 'Yahoo Finance'),
        () => googleNews('(Nasdaq OR "Wall Street" OR "S&P 500" OR "stock market") when:' + (win === '1d' ? '1d' : '2d'), null),
        () => googleNews('(earnings OR guidance OR analyst OR outlook) stocks when:' + win, null),
        () => googleNews('(merger OR acquisition OR launch OR unveils OR deal OR lawsuit) stock when:' + win, null),
      ];
      const [res, quotes] = await Promise.all([pool(jobs, j => j()), pool(syms, quote)]);
      syms.forEach((s, i) => { if (quotes[i]) QUOTES[s] = quotes[i]; });
      fresh += merge(res.flat());
      lastOk = ITEMS.length ? new Date() : lastOk;
      if (OKREQ > 0 || ARCHIVE_N > 0) CACHE.fetched = Date.now();
      saveCache();
    } finally {
      busy = false;
    }
    render();
    notifyNew();
    if (document.body.classList.contains('nw-mode')) markSeen(); else updateBadge();
    const n = ITEMS.length, live = OKREQ, tot = OKREQ + KOREQ;
    const arch = ARCHIVE_T ? ' · archivio GitHub delle ' + new Date(ARCHIVE_T).toLocaleTimeString('it-IT', { hour: '2-digit', minute: '2-digit' }) : ' · archivio GitHub non raggiunto';
    SOURCES_OK = live > 0 || ARCHIVE_N > 0 || n > 0;
    if (n) setStatus('Aggiornate alle ' + new Date().toLocaleTimeString('it-IT') + ' · ' + n + ' notizie (' + fresh + ' nuove, le altre dalla cache) · fonti live ' + live + '/' + tot + arch, live || ARCHIVE_N ? 'on' : 'off');
    else setStatus('Fonti news non raggiungibili (live 0/' + tot + arch + '): riprovo tra 10 minuti', 'off');
  }

  /* -------------------- valutazione per titolo -------------------- */
  function verdictFor(sym, items) {
    // ultime 48 ore = peso pieno, giorni 3-7 = meta' peso (la notizia e' in parte gia' nel prezzo)
    const score = Math.round(items.filter(n => Date.now() - n.t < periodH() * 3600e3)
      .reduce((s, n) => s + n.score * (Date.now() - n.t < 48 * 3600e3 ? 1 : 0.5), 0) * 10) / 10;
    const q = QUOTES[sym];
    let label = 'Neutra', cls = 'neu', hint = '';
    if (score >= 3) { label = 'Catalizzatore positivo'; cls = 'pos'; }
    else if (score >= 1) { label = 'Leggermente positiva'; cls = 'pos'; }
    else if (score <= -3) { label = 'Rischio elevato'; cls = 'neg'; }
    else if (score <= -1) { label = 'Leggermente negativa'; cls = 'neg'; }
    if (q) {
      if (score >= 2 && q.day != null && q.day > 8) hint = 'Già salito del ' + q.day.toFixed(1) + '% oggi: rischio di inseguire il gap.';
      else if (score >= 2 && q.fromHigh != null && q.fromHigh < -15) hint = 'Notizia positiva su un titolo ancora ' + Math.abs(q.fromHigh).toFixed(0) + '% sotto il massimo del mese: possibile rimbalzo da valutare.';
      else if (items.some(n => n.launch && Date.now() - n.t < 7 * 86400e3) && q.day != null && q.day < 0)
        hint = 'Nuovo prodotto annunciato ma titolo in calo oggi: il mercato potrebbe averlo già scontato ("sell the news").';
      else if (score <= -2 && q.day != null && q.day < -5) hint = 'Notizia negativa con il titolo già in calo del ' + Math.abs(q.day).toFixed(1) + '%: meglio aspettare.';
    }
    return { score, label, cls, hint };
  }

  /* --------------------------- notifiche --------------------------- */
  function notifyNew() {
    const seenIds = new Set(load(K_SEEN, []));
    const fresh = ITEMS.filter(n => n.sym && Math.abs(n.score) >= 2 && Date.now() - n.t < 6 * 3600e3 && !seenIds.has(norm(n.title)));
    fresh.forEach(n => seenIds.add(norm(n.title)));
    save(K_SEEN, [...seenIds].slice(-400));
    if (!load(K_NOTIFY, false) || !('Notification' in window) || Notification.permission !== 'granted') return;
    fresh.slice(0, 3).forEach(n => {
      try {
        new Notification((n.score > 0 ? '▲ ' : '▼ ') + n.sym + ' · notizia ' + (n.score > 0 ? 'positiva' : 'negativa'),
                         { body: n.title, icon: 'icon-192.png', tag: norm(n.title) });
      } catch (e) {}
    });
  }

  /* --------------------------- interfaccia --------------------------- */
  function setStatus(text, state) {
    const el = $('nw-status'); if (!el) return;
    el.innerHTML = '<span class="nw-dot ' + (state || '') + '"></span>' + esc(text);
  }
  // unico indicatore mostrato: impatto probabile sulla borsa (i calcoli restano dietro le quinte)
  function pill(n) {
    if (!n.score) return '';
    return n.score > 0 ? '<span class="nw-pill pos">▲ Positiva</span>' : '<span class="nw-pill neg">▼ Negativa</span>';
  }
  const hm = t => new Date(t).toLocaleTimeString('it-IT', { hour: '2-digit', minute: '2-digit' });
  function byline(n) {
    return '<div class="np-by">' + (n.sym ? '<b>' + esc(n.sym) + '</b> · ' : '') + esc(n.source) + ' · ' + hm(n.t) + ' · ' + ago(n.t) + '</div>';
  }
  function article(n, kind) {
    const img = n.img && (kind === 'lead' || kind === 'std') ? '<div class="np-img" style="background-image:url(\'' + esc(n.img).replace(/'/g, '%27') + '\')"></div>' : '';
    return '<article class="np-art ' + kind + '"><a href="' + esc(n.link) + '" target="_blank" rel="noopener noreferrer">' + img +
      '<div class="np-kick">' + pill(n) + '</div>' +
      '<h3 class="np-hl">' + esc(n.title) + '</h3>' +
      (n.summary && kind !== 'brief' ? '<p class="np-sum">' + esc(n.summary) + '</p>' : '') +
      byline(n) + '</a></article>';
  }
  let SHOWN = 40;
  function row(n, showSym) {
    return '<a class="nw-item" href="' + esc(n.link) + '" target="_blank" rel="noopener noreferrer">' +
      '<div class="nw-meta">' + (showSym && n.sym ? '<b>' + esc(n.sym) + '</b> · ' : '') + esc(n.source) + ' · ' + ago(n.t) + '</div>' +
      '<div class="nw-title">' + esc(n.title) + '</div>' + pill(n) + '</a>';
  }
  function render() {
    const box = $('nw-list'); if (!box) return;
    document.querySelectorAll('#nw-seg button').forEach(b => b.classList.toggle('on', b.dataset.f === FILTER));
    document.querySelectorAll('#nw-per button').forEach(b => b.classList.toggle('on', b.dataset.p === String(load(K_PERIOD, '7'))));
    const inP = n => Date.now() - n.t < periodH() * 3600e3;
    if (FILTER === 'launch') FILTER = 'all';
    const keep = n => inP(n) && (FILTER === 'all' ? true : FILTER === 'pos' ? n.score > 0 : n.score < 0);

    // 1) giornale: prima pagina + notizie divise per giorno
    const now = new Date();
    $('np-date').textContent = now.toLocaleDateString('it-IT', { weekday: 'long', day: 'numeric', month: 'long', year: 'numeric' });
    $('np-ed').textContent = 'Edizione delle ' + hm(now) + ' · ' + periodText().replace(/^nelle |^negli /, '');
    const all = ITEMS.filter(keep);
    if (!all.length) {
      $('np-front').innerHTML = '';
      $('nw-radar').innerHTML = '<div class="nw-empty">' + (busy ? 'Caricamento delle notizie...' : SOURCES_OK ? 'Nessuna notizia ' + periodText() + ' per questo filtro.'
        : 'Non riesco a leggere le notizie in questo momento. Riprovo tra 10 minuti.') + '</div>';
      $('np-more').hidden = true;
    } else {
      // apertura: la notizia piu' rilevante delle ultime 24 ore (con immagine se possibile), poi le piu' recenti
      const day = all.filter(n => Date.now() - n.t < 24 * 3600e3);
      const pool_ = day.length ? day : all;
      const rank = n => Math.abs(n.score) * 2 + (n.img ? 1 : 0) + (n.summary ? 0.5 : 0) + (n.sym && WATCH.includes(n.sym) ? 1 : 0);
      const lead = [...pool_].sort((a, b) => rank(b) - rank(a) || b.t - a.t)[0];
      const side = pool_.filter(n => n !== lead).sort((a, b) => rank(b) - rank(a) || b.t - a.t).slice(0, 3);
      $('np-front').innerHTML = '<div class="np-lead">' + article(lead, 'lead') + '</div>' +
        '<div class="np-side">' + side.map(n => article(n, 'side')).join('') + '</div>';
      const used = new Set([lead, ...side]);
      const rest = all.filter(n => !used.has(n));
      const list = rest.slice(0, SHOWN);
      const groups = [];
      list.forEach(n => { const d = dayLabel(n.t); if (!groups.length || groups[groups.length - 1].d !== d) groups.push({ d, items: [] }); groups[groups.length - 1].items.push(n); });
      $('nw-radar').innerHTML = groups.map(g => '<div class="np-sec"><h4 class="np-sech"><span>' + g.d + '</span></h4><div class="np-cols">' +
        g.items.map(n => article(n, n.img || n.summary ? 'std' : 'brief')).join('') + '</div></div>').join('');
      $('np-more').hidden = rest.length <= SHOWN;
      $('np-more').textContent = 'Mostra altre notizie (' + (rest.length - SHOWN) + ')';
    }

    // 2) titoli seguiti
    const cards = WATCH.map(sym => {
      const items = ITEMS.filter(n => n.sym === sym);
      return { sym, items, v: verdictFor(sym, items) };
    }).filter(c => c.items.some(keep))
      .sort((a, b) => Math.abs(b.v.score) - Math.abs(a.v.score) || (b.items[0] ? b.items[0].t : 0) - (a.items[0] ? a.items[0].t : 0));

    box.innerHTML = cards.length ? cards.map(c => {
      const q = QUOTES[c.sym];
      const qtxt = q ? '<div class="nw-q"><b>' + q.p.toFixed(2) + ' $</b>' +
        (q.day != null ? ' <span class="' + (q.day >= 0 ? 'nw-up' : 'nw-down') + '">' + (q.day >= 0 ? '+' : '') + q.day.toFixed(2) + '% oggi</span>' : '') +
        (q.fromHigh != null ? '<span class="s">' + q.fromHigh.toFixed(1) + '% dal massimo del mese</span>' : '') + '</div>' : '';
      return '<div class="nw-card">' +
        '<div class="nw-head"><div class="nw-sym"><span class="nw-tick">' + esc(c.sym) + '</span><span class="nw-v ' + c.v.cls + '">' + esc(c.v.label) + '</span>' +
        '<button type="button" class="nw-x" data-nw-del="' + esc(c.sym) + '" title="Smetti di seguire" aria-label="Smetti di seguire ' + esc(c.sym) + '">×</button></div>' + qtxt + '</div>' +
        (c.v.hint ? '<div class="nw-hint">' + esc(c.v.hint) + '</div>' : '') +
        c.items.filter(keep).slice(0, 5).map(n => row(n, false)).join('') + '</div>';
    }).join('') : '<div class="nw-card"><div class="nw-empty">' + (busy ? 'Caricamento...' : 'Nessuna notizia per questo filtro.') + '</div></div>';

    $('nw-chips').innerHTML = WATCH.map(s => '<span class="nw-chip">' + esc(s) + '</span>').join('');
    const nb = $('nw-notify');
    if (nb) nb.textContent = load(K_NOTIFY, false) && 'Notification' in window && Notification.permission === 'granted' ? '🔔 Avvisi attivi' : '🔕 Avvisami';
  }

  function injectCss() {
    const css = `
    .nw-wrap{--nw-surface:#1a1522;--nw-text:#f5f3f9;--nw-mute:#a9a3b5;--nw-faint:#8e879b;--nw-line:rgba(255,255,255,.09);--nw-track:#2b2436;
      --nw-accent:#a77bff;--nw-gold:#ffc83d;--nw-up:#30d158;--nw-down:#ff453a;--nw-up-bg:rgba(48,209,88,.14);--nw-down-bg:rgba(255,69,58,.14);
      --nw-bo:#b18cff;--nw-bo-bg:rgba(167,123,255,.17);--nw-warn-bg:rgba(255,200,61,.16);--nw-shadow:0 0 0 1px rgba(255,255,255,.05);
      margin-top:40px;color:var(--nw-text);font-family:-apple-system,BlinkMacSystemFont,"SF Pro Text","Segoe UI",Inter,Roboto,sans-serif;letter-spacing:-.015em}
    :root[data-theme="light"] .nw-wrap{--nw-surface:#fff;--nw-text:#1d1d1f;--nw-mute:#6e6e73;--nw-faint:#8a8794;--nw-line:rgba(40,10,80,.09);--nw-track:#ebe7f2;
      --nw-accent:#6f2fd6;--nw-gold:#b07a00;--nw-up:#1a9e4b;--nw-down:#e0362c;--nw-up-bg:rgba(52,199,89,.12);--nw-down-bg:rgba(255,59,48,.10);
      --nw-bo:#6f2fd6;--nw-bo-bg:rgba(111,47,214,.11);--nw-warn-bg:rgba(242,183,5,.18);--nw-shadow:0 2px 6px rgba(40,10,80,.04),0 12px 32px rgba(40,10,80,.07)}
    .nw-wrap *{box-sizing:border-box}
    body:not(.nw-mode) #news{display:none}
    body.nw-mode main > section:not(#news){display:none !important}
    body.nw-mode #news{margin-top:18px}
    body.nw-mode #news .nw-h h2, body.nw-mode #news .nw-h .sub{display:none}
    .seg button[data-f="news"].on{background:linear-gradient(135deg,#a77bff,#ffc83d);color:#2a0f4f}
    .nw-badge{display:inline-block;min-width:17px;height:17px;padding:0 5px;margin-left:6px;border-radius:999px;background:#ff453a;color:#fff;font-size:11px;font-weight:700;line-height:17px;vertical-align:1px}
    @media(max-width:520px){.seg button{padding:8px 13px}}
    .nw-h{display:flex;align-items:flex-end;justify-content:space-between;gap:12px;flex-wrap:wrap;margin:0 4px 12px}
    .nw-h h2{font-family:inherit;text-transform:none;font-size:clamp(26px,4vw,34px);line-height:1.1;font-weight:700;letter-spacing:-.03em;margin:0;color:var(--nw-text)}
    .nw-h .sub{color:var(--nw-mute);font-size:15px;margin-top:4px}
    .nw-tools{display:flex;gap:8px;flex-wrap:wrap;align-items:center}
    .nw-seg{display:inline-flex;padding:3px;border-radius:999px;background:var(--nw-track);gap:2px}
    .nw-seg button{border:0;background:transparent;color:var(--nw-text);font:500 13.5px inherit;font-family:inherit;padding:7px 14px;border-radius:999px;cursor:pointer}
    .nw-seg button.on{background:var(--nw-surface);font-weight:600;box-shadow:0 1px 3px rgba(0,0,0,.18)}
    .nw-btn{border:0;border-radius:999px;padding:8px 14px;font:600 13.5px inherit;font-family:inherit;cursor:pointer;background:var(--nw-track);color:var(--nw-text)}
    .nw-btn.pri{background:var(--nw-accent);color:#fff}
    .nw-status{font-size:13.5px;color:var(--nw-mute);margin:0 4px 14px}
    .nw-dot{display:inline-block;width:8px;height:8px;border-radius:50%;background:var(--nw-faint);margin-right:7px;vertical-align:1px}
    .nw-dot.on{background:var(--nw-up);box-shadow:0 0 0 4px var(--nw-up-bg)} .nw-dot.off{background:var(--nw-down)}
    .nw-radar{position:relative;overflow:hidden;border-radius:22px;padding:22px 24px;color:#fff;isolation:isolate;margin-bottom:14px}
    .nw-radar::before{content:"";position:absolute;inset:0;z-index:-2;background:url(fluid-dark.webp) center/cover,linear-gradient(135deg,#4b1a8f,#14062a)}
    .nw-radar::after{content:"";position:absolute;inset:0;z-index:-1;background:linear-gradient(180deg,rgba(14,4,28,.78),rgba(14,4,28,.9))}
    .nw-radar h3{margin:0 0 4px;font-size:19px;letter-spacing:-.02em;color:#fff}
    .nw-radar .sub{font-size:13px;color:rgba(255,255,255,.75);margin-bottom:8px}
    .nw-radar .nw-item{border-color:rgba(255,255,255,.12)}
    .nw-radar .nw-meta{color:rgba(255,255,255,.7)} .nw-radar .nw-meta b{color:#ffc83d} .nw-radar .nw-title{color:#fff}
    .nw-radar .nw-pill.pos{background:rgba(48,209,88,.18);color:#7dffa6} .nw-radar .nw-pill.neg{background:rgba(255,69,58,.2);color:#ff8a80}
    .nw-empty{color:var(--nw-mute);padding:16px 0;text-align:center;font-size:15px} .nw-radar .nw-empty{color:rgba(255,255,255,.75)}
    .nw-grid{display:grid;gap:14px}
    @media(min-width:860px){.nw-grid{grid-template-columns:1fr 1fr}}
    .nw-card{background:var(--nw-surface);color:var(--nw-text);border-radius:22px;box-shadow:var(--nw-shadow);padding:20px 22px}
    .nw-head{display:flex;justify-content:space-between;gap:10px;align-items:flex-start;margin-bottom:6px}
    .nw-sym{display:flex;align-items:center;gap:8px;flex-wrap:wrap}
    .nw-tick{font-size:22px;font-weight:700;letter-spacing:-.03em}
    .nw-q{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap;font-size:15px}
    .nw-q .s{display:block;font-size:12.5px;color:var(--nw-mute)}
    .nw-up{color:var(--nw-up)} .nw-down{color:var(--nw-down)}
    .nw-v{display:inline-block;white-space:nowrap;font-size:11.5px;font-weight:600;padding:3px 9px;border-radius:999px;background:var(--nw-track);color:var(--nw-mute)}
    .nw-v.pos{background:var(--nw-up-bg);color:var(--nw-up)} .nw-v.neg{background:var(--nw-down-bg);color:var(--nw-down)}
    .nw-x{border:0;background:none;color:var(--nw-faint);font-size:18px;line-height:1;cursor:pointer;padding:0 4px}
    .nw-x:hover{color:var(--nw-down)}
    .nw-hint{margin:6px 0 4px;padding:9px 12px;border-radius:10px;background:var(--nw-warn-bg);color:var(--nw-text);font-size:13.5px;font-weight:500}
    .nw-item{display:block;padding:11px 0;border-top:1px solid var(--nw-line);text-decoration:none;color:inherit}
    .nw-item:hover .nw-title{text-decoration:underline}
    .nw-meta{font-size:12px;color:var(--nw-mute)} .nw-meta b{color:var(--nw-gold)}
    .nw-title{font-size:14.5px;font-weight:500;line-height:1.35;margin-top:2px;color:var(--nw-text)}
    .nw-pill{display:inline-block;margin-top:6px;font-size:11.5px;font-weight:600;padding:3px 9px;border-radius:999px}
    .nw-pill.pos{background:var(--nw-up-bg);color:var(--nw-up)} .nw-pill.neg{background:var(--nw-down-bg);color:var(--nw-down)}
    .nw-pill.new{background:var(--nw-bo-bg);color:var(--nw-bo)} .nw-radar .nw-pill.new{background:rgba(255,200,61,.18);color:#ffc83d}
    .nw-day{margin:14px 0 2px;font-size:12px;font-weight:700;text-transform:uppercase;letter-spacing:.06em;color:#ffc83d}
    .nw-day:first-child{margin-top:4px}
    .nw-add{display:flex;gap:8px;align-items:center;flex-wrap:wrap;margin:10px 4px 14px;font-size:13.5px;color:var(--nw-mute)}
    .nw-add input{width:110px;padding:8px 12px;border-radius:999px;border:1px solid var(--nw-line);background:var(--nw-surface);color:var(--nw-text);font:600 13.5px inherit;font-family:inherit;text-transform:uppercase;outline:none}
    .nw-add input:focus{border-color:var(--nw-accent)}
    .nw-chips{display:flex;gap:6px;flex-wrap:wrap}
    .nw-chip{font-size:12px;font-weight:600;padding:3px 9px;border-radius:999px;background:var(--nw-bo-bg);color:var(--nw-bo)}
    .np{--np-paper:#15111c;--np-ink:#f3efe6;--np-mute:#b3aba0;--np-rule:rgba(243,239,230,.18);
      background:var(--np-paper);color:var(--np-ink);border-radius:22px;padding:22px 26px 26px;box-shadow:var(--nw-shadow);
      font-family:Georgia,"Iowan Old Style","Times New Roman",serif}
    :root[data-theme="light"] .np{--np-paper:#fbf8f1;--np-ink:#1b1a17;--np-mute:#5f5a52;--np-rule:rgba(27,26,23,.2)}
    .np a{color:inherit;text-decoration:none;display:block}
    .np a:hover .np-hl{text-decoration:underline;text-decoration-thickness:1px;text-underline-offset:3px}
    .np-mast{text-align:center;border-bottom:3px double var(--np-rule);padding-bottom:12px;margin-bottom:18px}
    .np-top{display:flex;justify-content:space-between;gap:10px;flex-wrap:wrap;font:600 11.5px/1.4 -apple-system,"Segoe UI",Inter,sans-serif;
      text-transform:uppercase;letter-spacing:.08em;color:var(--np-mute);border-bottom:1px solid var(--np-rule);padding-bottom:8px}
    .np-name{font-size:clamp(30px,6vw,52px);font-weight:700;letter-spacing:-.01em;line-height:1.05;margin:12px 0 6px;
      font-family:"Old English Text MT","UnifrakturMaguntia",Georgia,serif}
    .np-tag{font-style:italic;font-size:13.5px;color:var(--np-mute)}
    .np-front{display:grid;gap:22px;border-bottom:1px solid var(--np-rule);padding-bottom:20px;margin-bottom:6px}
    @media(min-width:860px){.np-front{grid-template-columns:1.7fr 1fr}.np-side{border-left:1px solid var(--np-rule);padding-left:22px}}
    .np-side .np-art+.np-art{border-top:1px solid var(--np-rule);padding-top:14px;margin-top:14px}
    .np-art{break-inside:avoid;margin:0}
    .np-img{width:100%;aspect-ratio:16/9;background:#2b2436 center/cover no-repeat;border-radius:6px;margin-bottom:10px;filter:saturate(.9)}
    .np-kick{min-height:2px}
    .np-kick .nw-pill{margin:0 0 6px;font-family:-apple-system,"Segoe UI",Inter,sans-serif}
    .np-hl{margin:0;font-weight:700;line-height:1.18;letter-spacing:-.005em;font-size:19px}
    .np-art.lead .np-hl{font-size:clamp(26px,3.6vw,38px);line-height:1.1}
    .np-art.side .np-hl{font-size:18px}
    .np-art.brief .np-hl{font-size:16.5px;font-weight:600}
    .np-sum{margin:8px 0 0;font-size:15px;line-height:1.5;color:var(--np-ink);opacity:.86}
    .np-art.lead .np-sum{font-size:17px}
    .np-by{margin-top:8px;font:500 12px/1.4 -apple-system,"Segoe UI",Inter,sans-serif;color:var(--np-mute)}
    .np-by b{color:var(--nw-gold)}
    .np-sec{margin-top:18px}
    .np-sech{display:flex;align-items:center;gap:12px;margin:0 0 14px;font:700 12px/1 -apple-system,"Segoe UI",Inter,sans-serif;
      text-transform:uppercase;letter-spacing:.12em;color:var(--np-mute)}
    .np-sech::before,.np-sech::after{content:"";flex:1;height:1px;background:var(--np-rule)}
    .np-cols{column-gap:26px;column-rule:1px solid var(--np-rule)}
    @media(min-width:640px){.np-cols{columns:2}} @media(min-width:960px){.np-cols{columns:3}}
    .np-cols .np-art{padding-bottom:14px;margin-bottom:14px;border-bottom:1px solid var(--np-rule);display:inline-block;width:100%}
    .np .nw-empty{color:var(--np-mute);font-family:-apple-system,"Segoe UI",Inter,sans-serif}
    .np-morebtn{display:block;margin:16px auto 0}
    .np-yours{margin:28px 4px 0;font-size:22px;letter-spacing:-.02em}
    .nw-note{font-size:12px;line-height:1.5;color:var(--nw-faint);margin:12px 4px 0}
    `;
    const st = document.createElement('style'); st.textContent = css; document.head.appendChild(st);
  }

  function injectSection() {
    const sec = document.createElement('section');
    sec.className = 'nw-wrap'; sec.id = 'news';
    sec.innerHTML = `
      <div class="nw-h">
        <div><h2>News.</h2><div class="sub">Le notizie di mercato, live, come su un giornale.</div></div>
        <div class="nw-tools">
          <div class="nw-seg" id="nw-seg">
            <button type="button" data-f="all">Tutte</button><button type="button" data-f="pos">Positive</button><button type="button" data-f="neg">Negative</button>
          </div>
          <div class="nw-seg" id="nw-per">
            <button type="button" data-p="1">24 h</button><button type="button" data-p="2">48 h</button><button type="button" data-p="7">7 giorni</button>
          </div>
          <button type="button" class="nw-btn" id="nw-notify">🔕 Avvisami</button>
          <button type="button" class="nw-btn pri" id="nw-refresh">Aggiorna news</button>
        </div>
      </div>
      <div class="nw-status" id="nw-status"><span class="nw-dot"></span>News live: in attesa</div>
      <div class="np">
        <header class="np-mast">
          <div class="np-top"><span id="np-date"></span><span id="np-ed"></span></div>
          <div class="np-name">Il Corriere dei Segnali</div>
          <div class="np-tag">Mercati · Nasdaq · Wall Street — notizie live da Yahoo Finance e Google News</div>
        </header>
        <div class="np-front" id="np-front"></div>
        <div id="nw-radar"></div>
        <button type="button" class="nw-btn np-morebtn" id="np-more" hidden>Mostra altre notizie</button>
      </div>
      <h3 class="np-yours">I tuoi titoli</h3>
      <div class="nw-add">
        <span>Titoli seguiti:</span><div class="nw-chips" id="nw-chips"></div>
        <input id="nw-input" maxlength="6" placeholder="Ticker" aria-label="Aggiungi ticker">
        <button type="button" class="nw-btn" id="nw-addbtn">+ Segui</button>
      </div>
      <div class="nw-grid" id="nw-list"></div>
      <p class="nw-note">▲ Positiva / ▼ Negativa indicano solo l'impatto probabile sulla borsa, stimato dalle parole del titolo: la valutazione è tua.
      Non fa parte dei segnali né del backtest. Le notizie sono in lingua originale (inglese), con qualche minuto di ritardo; gli avvisi funzionano mentre l'app è aperta.</p>`;
    const first = document.querySelector('main > section');
    if (first && first.parentNode) first.parentNode.insertBefore(sec, first);
    else (document.querySelector('main') || document.body).appendChild(sec);
  }

  function bind() {
    $('nw-refresh').addEventListener('click', () => refresh(true));
    $('np-more').addEventListener('click', () => { SHOWN += 40; render(); });
    $('nw-per').addEventListener('click', e => {
      const b = e.target.closest('button'); if (!b) return;
      save(K_PERIOD, b.dataset.p); render();
    });
    $('nw-seg').addEventListener('click', e => {
      const b = e.target.closest('button'); if (!b) return;
      FILTER = b.dataset.f; save(K_FILTER, FILTER); render();
    });
    const add = () => {
      const s = $('nw-input').value.trim().toUpperCase().replace(/[^A-Z.\-]/g, '');
      if (!s) return;
      save(K_WATCH, [...new Set([s, ...load(K_WATCH, [])])]);
      save(K_HIDE, load(K_HIDE, []).filter(x => x !== s));
      $('nw-input').value = '';
      if (!WATCH.includes(s)) WATCH = [s, ...WATCH].slice(0, 20);
      refresh(true);
    };
    $('nw-addbtn').addEventListener('click', add);
    $('nw-input').addEventListener('keydown', e => { if (e.key === 'Enter') add(); });
    $('nw-list').addEventListener('click', e => {
      const b = e.target.closest('[data-nw-del]'); if (!b) return;
      const s = b.dataset.nwDel;
      save(K_HIDE, [...new Set([...load(K_HIDE, []), s])]);
      save(K_WATCH, load(K_WATCH, []).filter(x => x !== s));
      WATCH = WATCH.filter(x => x !== s); render();
    });
    $('nw-notify').addEventListener('click', async () => {
      if (!('Notification' in window)) { alert('Questo browser non supporta gli avvisi.'); return; }
      if (load(K_NOTIFY, false) && Notification.permission === 'granted') { save(K_NOTIFY, false); render(); return; }
      const p = Notification.permission === 'granted' ? 'granted' : await Notification.requestPermission();
      save(K_NOTIFY, p === 'granted'); render();
      if (p !== 'granted') alert('Avvisi non autorizzati: puoi abilitarli dalle impostazioni del browser.');
    });
    setInterval(() => { if (document.visibilityState === 'visible') refresh(); }, REFRESH_MS);
    document.addEventListener('visibilitychange', () => { if (document.visibilityState === 'visible') refresh(); });
    setInterval(() => { if (ITEMS.length) render(); }, 60000);   // aggiorna "x min fa"
  }

  /* ------------------ scheda "News" nel selettore ------------------ */
  const NEWS_INFO = 'Notizie live su tutto il mercato e sui titoli che segui: catalizzatori positivi e rischi.';
  let TAB = null, stratText = '';
  function setMode(on) {
    document.body.classList.toggle('nw-mode', on);
    save(K_MODE, on);
    const tabs = document.getElementById('tabs');
    if (tabs) tabs.querySelectorAll('button').forEach(b => b.classList.toggle('on', on ? b === TAB : b.classList.contains('on') && b !== TAB));
    const info = document.getElementById('stratinfo');
    if (info) {
      if (on) { if (info.textContent !== NEWS_INFO) stratText = info.textContent; info.textContent = NEWS_INFO; }
      else if (info.textContent === NEWS_INFO) info.textContent = stratText;
    }
    // apertura della scheda: mostra subito la cache; scarica solo se l'ultimo aggiornamento e' vecchio
    if (on) { markSeen(); render(); if (READY) refresh(); window.scrollTo({ top: 0, behavior: 'smooth' }); }
  }
  // contatore delle notizie forti non ancora viste nella scheda
  const K_TABSEEN = 'segnali-news-tabseen';
  function strongCount() {
    const since = load(K_TABSEEN, 0);
    return ITEMS.filter(n => (Math.abs(n.score) >= 2 || n.launch) && n.t > since && Date.now() - n.t < 48 * 3600e3).length;
  }
  function markSeen() { save(K_TABSEEN, Date.now()); updateBadge(); }
  function updateBadge() {
    if (!TAB) return;
    const n = document.body.classList.contains('nw-mode') ? 0 : strongCount();
    TAB.innerHTML = 'News' + (n ? '<span class="nw-badge">' + (n > 9 ? '9+' : n) + '</span>' : '');
  }
  function addTab() {
    const tabs = document.getElementById('tabs');
    if (!tabs) return false;
    TAB = document.createElement('button');
    TAB.type = 'button'; TAB.dataset.f = 'news'; TAB.textContent = 'News';
    tabs.appendChild(TAB);
    // il clic su "News" non deve arrivare al selettore delle strategie
    TAB.addEventListener('click', e => { e.stopPropagation(); setMode(true); });
    // clic su Tutte / Breakout / Rimbalzo: esce dalla modalita' News (il resto lo fa l'app)
    tabs.addEventListener('click', e => {
      const b = e.target.closest('button');
      if (b && b !== TAB && document.body.classList.contains('nw-mode')) {
        document.body.classList.remove('nw-mode'); save(K_MODE, false);
        const info = document.getElementById('stratinfo');
        if (info && info.textContent === NEWS_INFO) info.textContent = stratText;
        updateBadge();
      }
    }, true);
    // se l'app ridisegna il selettore mentre siamo in News, rimetti la scheda attiva
    new MutationObserver(() => {
      if (!document.body.classList.contains('nw-mode')) return;
      if (!TAB.classList.contains('on')) TAB.classList.add('on');
      tabs.querySelectorAll('button').forEach(b => { if (b !== TAB && b.classList.contains('on')) b.classList.remove('on'); });
      const info = document.getElementById('stratinfo');
      if (info && info.textContent !== NEWS_INFO) { stratText = info.textContent; info.textContent = NEWS_INFO; }
    }).observe(tabs, { subtree: true, attributes: true, attributeFilter: ['class'] });
    return true;
  }

  async function init() {
    injectCss(); injectSection(); bind();
    loadCache();
    ITEMS = CACHE.items.slice().sort((a, b) => b.t - a.t); QUOTES = CACHE.quotes || {};
    if (ITEMS.length) {
      lastOk = new Date(CACHE.fetched || Date.now());
      setStatus('Dalla cache: ' + ITEMS.length + ' notizie · ultimo aggiornamento ' + ago(CACHE.fetched || Date.now()), 'on');
    }
    const hasTab = addTab();
    if (!hasTab) document.body.classList.add('nw-mode');      // pagina senza selettore: mostra sempre le news
    else if (load(K_MODE, false)) setTimeout(() => setMode(true), 0);
    WATCH = buildWatch(await baseTickers());
    READY = true;
    render(); updateBadge();
    refresh();       // scarica solo se la cache e' piu' vecchia di REFRESH_MS
  }
  if (document.readyState === 'loading') document.addEventListener('DOMContentLoaded', init); else init();

  // per i test
  window.__radarNews = { classify, verdictFor: (s, i) => verdictFor(s, i) };
})();
