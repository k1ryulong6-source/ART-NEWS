(function (root) {
  'use strict';
  const channels = { film: '电影', art: '艺术', photography: '摄影' };
  const kinds = { news: '资讯', interview: '访谈', work: '作品', photobook: '摄影集', industry_buzz: '圈内动态' };
  const eventTypes = { cinema_release: '院线上映', festival_screening: '影展放映', streaming_release: '流媒体首播', exhibition: '展览', call_deadline: '征集截止' };
  const statusNames = { want_to_see: '想看', planning: '准备去', seen: '已看过' };
  const evidenceNames = { official_confirmed: '官方确认', media_reported: '媒体报道', firsthand_response: '当事人回应', unverified: '未证实' };
  const registry = root.CULTURE_BOOTSTRAP?.regions || (typeof module !== 'undefined' && module.exports ? require('../config/regions.json') : { regions: [], languages: {} });
  const countryLabels = { ...Object.fromEntries(registry.regions.map(r => [r.code, r.label])), GLOBAL: '全球征集' };
  const cityCountries = Object.fromEntries(registry.regions.flatMap(r => r.cities.map(city => [city, r.code])));
  const languageLabels = registry.languages;
  const locations = row => {
    if (row.locations_json) { try { const values = JSON.parse(row.locations_json); if (Array.isArray(values) && values.length) return values; } catch {} }
    return row.country ? [{ country: row.country, city: row.city }] : [];
  };
  const locationLabel = row => { const names = locations(row).map(place => place.city || countryLabels[place.country] || place.country); return names.length ? (row.geography_status === 'mentioned' ? '涉及 ' : '') + [...new Set(names)].join(' / ') : '地点未说明'; };
  const escape = value => String(value ?? '').replace(/[&<>"']/g, c => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
  const safeUrl = value => { try { const url = new URL(value); return ['http:', 'https:'].includes(url.protocol) ? url.href : ''; } catch { return ''; } };
  const calendarEventAllowed = row => row.event_type !== 'streaming_release' || row.is_demo
    || (!row.program && row.date_precision === 'day' && Boolean(row.start_date && row.platform)
      && ['official_announcement','verified_release','reported_premiere'].includes(row.premiere_basis)
      && safeUrl(row.premiere_source_url).startsWith('https://'));
  const originalPageUrl = row => safeImageUrl(row.original_page_url || row.canonical_url);
  // The static site ships article bodies separately (row.body_ref) and attaches them when a view needs one.
  const bodyPending = row => Boolean(row?.body_ref) && !row.body_loaded;
  const wantedBodies = new Set();
  const needBody = row => { if (bodyPending(row) && !row.body_failed) wantedBodies.add(row); return !bodyPending(row); };
  const takeWantedBodies = () => { const rows = [...wantedBodies]; wantedBodies.clear(); return rows; };
  const attachBody = (row, body) => { for (const [key, value] of Object.entries(body && typeof body === 'object' ? body : {})) if (!(key in row)) row[key] = value; row.body_loaded = true; };
  const searchTexts = new Map();
  const setSearchTexts = texts => { for (const [id, text] of Object.entries(texts && typeof texts === 'object' ? texts : {})) if (typeof text === 'string') searchTexts.set(id, text); };
  const editorialReady = row => ['reviewed','translated'].includes(row.editorial_status) && Boolean((row.editorial_blocks_json || (bodyPending(row) && row.has_editorial_body)) && row.editorial_title_zh);
  const headlineReady = row => {
    if (typeof row.headline_ready === 'boolean') return row.headline_ready;
    // Current builds provide the flag after paragraph, numeric/source checks.
    // Older cached datasets still need a complete AI body, never a title alone.
    try {
      const original = JSON.parse(row.article_blocks_json || '[]');
      if (!Array.isArray(original) || !original.length) return false;
      if (row.language === 'zh') return original.some(b=>b?.type !== 'image' && typeof b?.text === 'string' && b.text.trim());
      if (!editorialReady(row)) return false;
      const translated = JSON.parse(row.editorial_blocks_json);
      return Array.isArray(translated) && translated.length === original.length && original.every((b,i)=> {
        const field=b.type === 'image' ? 'caption' : 'text', text=translated[i]?.[field];
        return typeof text === 'string' && (!b[field] || text.trim()) &&
          !(b.type !== 'image' && b.type !== 'heading' && b[field]?.length > 100 && text === b[field]);
      });
    } catch { return false; }
  };
  const machineReady = row => row.machine_translation_ready !== false && String(row.article_translation_provider || '').startsWith('offline-m2m100:') && row.translation_status === 'machine' && Boolean(row.article_translation_hash && (row.article_translation_json || (bodyPending(row) && row.has_translation_body)) && row.translated_title_zh);
  const priorityOf = row => { const value = root.CULTURE_BOOTSTRAP?.priorities?.[row.id]; return value?.source_title === row.title_original ? value : null; };
  const priorityRank = row => Number(priorityOf(row)?.priority?.slice(1) || 2);
  // The public news list has its own freshness curve. Queue priority is
  // retained for explicit filters, but no longer pins month-old P1 stories.
  const newsScores = new WeakMap();
  function newsScore(row, now) {
    const rank = priorityOf(row) || {}, cfg = root.CULTURE_BOOTSTRAP?.preferences?.frontpage || {};
    const cached = newsScores.get(row);
    if (cached && cached.now === now && cached.rank === rank && cached.cfg === cfg && cached.date === row.published_at) return cached.score;
    const points = cfg.editorial_points || {};
    const category = rank.frontpage_editorial?.category || 'ordinary';
    const published = Date.parse(row.published_at);
    const hours = (now - published) / 3600000;
    const age = Number.isFinite(hours) && hours >= -2 ? Math.max(0, hours) : 30 * 24;
    const relevance = points[category] ?? ({major:56,outcome:46,announcement:42,programme:30,reporting:22,ordinary:16,service:6}[category] ?? 16);
    let urgency = null;
    if (rank.due?.date && rank.due.timezone) {
      try { urgency = daysBetween(localDate(rank.due.timezone, new Date(now)), rank.due.date); }
      catch { urgency = null; }
    }
    const windowDays = Math.max(1, cfg.event_window_days ?? 7);
    const timeBonus = urgency !== null && urgency >= 0 && urgency <= windowDays ? (cfg.event_points ?? 8) * (1 - urgency / windowDays) : 0;
    const score = relevance + (cfg.freshness_points ?? 20) * Math.max(0, 1 - age / Math.max(1, cfg.freshness_hours ?? 72)) - age / 4 + timeBonus
      - (rank.recommendation_penalty || 0) - (rank.obituary ? cfg.obituary_penalty ?? 32 : 0);
    newsScores.set(row, {now, rank, cfg, date:row.published_at, score});
    return score;
  }
  function priorityCompare(a,b) {
    const now = Math.floor(Date.now() / 60000) * 60000;
    return newsScore(b,now) - newsScore(a,now) || String(b.published_at || '').localeCompare(String(a.published_at || ''))
      || String(a.id).localeCompare(String(b.id));
  }
  function distinctNews(rows) {
    const groups = new Map();
    const quality = row => Number(headlineReady(row)) * 2 + Number(row.article_status === 'collected');
    for (const row of rows) {
      const key = row.news_group || row.id, current = groups.get(key);
      if (!current || quality(row) > quality(current)) groups.set(key, row);
    }
    return [...groups.values()];
  }
  const articleBlocks = (row, translated = false) => {
    try {
      const blocks = JSON.parse((translated ? (editorialReady(row) ? row.editorial_blocks_json : machineReady(row) ? row.article_translation_json : null) : row.article_blocks_json) || '[]');
      if (!Array.isArray(blocks)) return [];
      return blocks.slice(0, 2000).filter(block => block && ['paragraph','heading','quote','list_item','image'].includes(block.type)).map(block => block.type === 'image' ? { ...block, url: safeImageUrl(block.url) } : { ...block, text: String(block.text || ''), links: (Array.isArray(block.links) ? block.links : []).filter(link => link && typeof link === 'object').map(link => ({ text: String(link.text || ''), url: safeImageUrl(link.url) })).filter(link => link.url) }).filter(block => block.type === 'image' ? block.url : block.text);
    } catch { return []; }
  };

  const searchTextCache = new WeakMap();
  function sourceText(row) {
    if (typeof row.article_text === 'string') return row.article_text;
    const cached = searchTextCache.get(row);
    if (cached && cached.blocks === row.article_blocks_json) return cached.text;
    const text = articleBlocks(row).filter(block => block.type !== 'image').map(block => block.text).join('\n\n');
    searchTextCache.set(row, { blocks: row.article_blocks_json, text });
    return text;
  }
  const readingTextCache = new WeakMap();
  function readingText(row) {
    const key = editorialReady(row) ? row.editorial_blocks_json : machineReady(row) ? row.article_translation_json : '';
    const cached = readingTextCache.get(row);
    if (cached && cached.key === key) return cached.text;
    const text = key ? articleBlocks(row, true).map(block => block.text || block.caption || '').join('\n\n') : '';
    readingTextCache.set(row, {key, text});
    return text;
  }

  const readerRoute = id => '#reader/' + encodeURIComponent(id);
  const calendarRoute = id => '#calendar/' + encodeURIComponent(id);
  function babelReaderUrl(row) {
    const integration = root.CULTURE_BOOTSTRAP?.integrations?.babel;
    if (integration?.enabled === false || row.is_demo || !/^live-[a-f0-9]{24}$/.test(row.id) || !/^[a-f0-9]{64}$/.test(row.article_hash || '') || (bodyPending(row) ? !row.has_original_body : !sourceText(row).trim() || !articleBlocks(row).length)) return '';
    try {
      const url = new URL(integration?.reader_url || 'https://k1ryulong6-source.github.io/babel/');
      if (url.protocol !== 'https:' && !(url.protocol === 'http:' && ['localhost','127.0.0.1'].includes(url.hostname))) return '';
      if (url.username || url.password) return '';
      url.searchParams.set('intermission', row.id);
      url.hash = 'reading';
      return url.href;
    } catch { return ''; }
  }
  function parseRoute(hash) {
    const value = (hash || '').replace(/^#/, '');
    if (value.startsWith('reader/')) { try { const id = decodeURIComponent(value.slice(7)); return id ? { view: 'reader', id } : { view: 'today' }; } catch { return { view: 'today' }; } }
    const [section, id, extra] = value.split('/');
    if (id !== undefined && (section === 'exhibition' || section === 'calendar')) {
      const valid = extra === undefined && /^[A-Za-z0-9][A-Za-z0-9_-]{0,99}$/.test(id);
      if (section === 'calendar') return valid ? { view: 'calendar-detail', id } : { view: 'calendar' };
      return valid ? { view: 'exhibition', id } : { view: 'exhibitions' };
    }
    return { view: ['today','explore','exhibitions','calendar','bookmarks','settings','coverage','attention'].includes(value) ? value : 'today' };
  }
  async function fetchTimed(url, options = {}, milliseconds = 8000) {
    if (typeof AbortController !== 'function') return fetch(url, options);
    if (typeof AbortSignal !== 'undefined' && typeof AbortSignal.timeout === 'function') return fetch(url, {...options, signal: AbortSignal.timeout(milliseconds)});
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), milliseconds);
    try { return await fetch(url, {...options, signal: controller.signal}); }
    finally { clearTimeout(timer); }
  }
  const reviewedHeadline = row => { const pack = root.CULTURE_BOOTSTRAP?.headlines?.[row.id]; return pack?.source_title === row.title_original ? pack.title_zh : null; };
  const displayTitle = row => (editorialReady(row) ? row.editorial_title_zh : null) || reviewedHeadline(row) || row.title_zh || (machineReady(row) ? row.translated_title_zh : null) || row.title_original || '标题未取得';
  const readingSummary = row => (editorialReady(row) ? row.editorial_excerpt_zh : null) || row.summary_zh || (machineReady(row) ? row.translated_excerpt_zh : null) || row.excerpt_original || row.body_preview || articleBlocks(row).find(block => ['paragraph','quote'].includes(block.type))?.text.slice(0,400) || '正文尚未取得';
  const safeImageUrl = value => { try { const u = new URL(value); return u.protocol === 'https:' && !u.username && !u.password && !['localhost', '127.0.0.1', '[::1]'].includes(u.hostname) ? u.href : ''; } catch { return ''; } };
  const translatedArticleUrl = row => { const original = safeUrl(row.original_page_url || row.canonical_url || row.evidence_url); return original ? 'https://translate.google.com/translate?sl=auto&tl=zh-CN&u=' + encodeURIComponent(original) : ''; };
  const dateNumber = value => { if (!/^\d{4}-\d{2}-\d{2}$/.test(value || '')) return null; const [y, m, d] = value.split('-').map(Number), date = new Date(Date.UTC(y, m - 1, d)); return date.getUTCFullYear() === y && date.getUTCMonth() === m - 1 && date.getUTCDate() === d ? date.getTime() / 86400000 : null; };
  const localDate = (timezone, instant = new Date()) => { const parts = new Intl.DateTimeFormat('en', { timeZone: timezone, year: 'numeric', month: '2-digit', day: '2-digit' }).formatToParts(instant); const get = type => parts.find(part => part.type === type).value; return `${get('year')}-${get('month')}-${get('day')}`; };
  const daysBetween = (start, end) => { const a = dateNumber(start), b = dateNumber(end); return a === null || b === null ? null : b - a; };
  const dateLabel = value => value ? value.replace(/-/g, '.') : '时间待确认';
  function matches(row, filters = {}) {
    if (row.source_id && filters.disabledSources?.includes(row.source_id)) return false;
    if (filters.reviewedOnly && !editorialReady(row)) return false;
    if (filters.priority && filters.priority !== 'all' && priorityOf(row)?.priority !== filters.priority) return false;
    if (filters.disabledEventIds?.includes(row.id)) return false;
    if (filters.channel && filters.channel !== 'all' && row.channel !== filters.channel) return false;
    if (filters.kind && filters.kind !== 'all' && row.kind !== filters.kind && row.event_type !== filters.kind) return false;
    const places = locations(row);
    if (filters.country && filters.country !== 'all' && (filters.country === 'unknown' ? places.length > 0 : !places.some(place => place.country === filters.country))) return false;
    if (filters.city && filters.city !== 'all' && !places.some(place => place.city === filters.city || (!place.city && place.country === cityCountries[filters.city] && (['cinema_release', 'streaming_release'].includes(row.event_type) || place.basis === 'source_structured')))) return false;
    if (filters.language && filters.language !== 'all' && row.language && row.language !== filters.language) return false;
    if (filters.buzz === false && row.kind === 'industry_buzz') return false;
    const needle = (filters.query || '').trim().toLocaleLowerCase();
    return !needle || [displayTitle(row), row.title_zh, row.translated_title_zh, row.title_original, row.editorial_title_zh, row.editorial_excerpt_zh, row.summary_zh, row.translated_excerpt_zh, row.excerpt_original, ...(bodyPending(row) ? [searchTexts.get(row.id)] : [sourceText(row), readingText(row)]), row.city, row.venue].join(' ').toLocaleLowerCase().includes(needle);
  }
  function isCurrentContent(row, reference, linkedEvents = [], maxAge = 30) {
    const published = row.published_at?.slice(0, 10);
    const age = daysBetween(published, reference);
    if (age !== null) return age >= -1 && age <= maxAge;
    // A date from a real calendar can support an undated listing, but the
    // fetch timestamp never becomes an invented publication date.
    return linkedEvents.some(event => {
      if (event.date_precision !== 'day') return false;
      if (eventInstant(event) && new Date(eventInstant(event)) <= new Date()) return false;
      const today = event.is_demo ? reference : localDate(event.timezone);
      const start = daysBetween(today, event.start_date), end = daysBetween(today, event.end_date || event.start_date);
      return start !== null && end !== null && (event.event_type === 'call_deadline' ? start >= 0 && start <= 120 : start <= 14 && end >= 0);
    });
  }
  function selectToday(rows, preferences, context = null) {
    const limit = preferences.daily_selection_limit || 10;
    const buzz = preferences.industry_buzz || { enabled: true, max_share: 0.1 };
    const interests = [...(preferences.interests || []), ...(preferences.followed_entities || [])];
    const scored = rows.filter(r => r.evidence_status !== 'unverified' && (buzz.enabled || r.kind !== 'industry_buzz') && (!context || isCurrentContent(r, context.reference_date, (context.content_events || []).filter(link => link.content_id === r.id).map(link => (context.events || []).find(event => event.id === link.event_id)).filter(Boolean), preferences.recent_news_days || 30))).map(row => {
      const text = [row.title_original, displayTitle(row), row.summary_zh].join(' ').toLocaleLowerCase();
      const synonyms = { 电影: ['film', 'cinema', 'película'], 艺术: ['art', 'exhibition'], 摄影: ['photograph', '写真'], 摄影集: ['photobook', '写真集'], 电影访谈: ['interview'], 街头摄影: ['street photography'] };
      const interestScore = interests.filter(x => x && [x, ...(synonyms[x] || [])].some(term => text.includes(term.toLocaleLowerCase()))).length * 4;
      const cityBoost = preferences.news_scope === 'follow_city' && row.city === preferences.default_city;
      const score = interestScore + (cityBoost ? 2 : 0) - (priorityOf(row)?.recommendation_penalty || 0);
      return { ...row, selection_reason: priorityOf(row)?.exhibition_deprioritized ? '非日本普通展览，按偏好稍后阅读' : score >= 4 ? '与你关注的主题相关' : cityBoost ? `发生在你关注的${preferences.default_city}` : '全球文化动态', score };
    }).sort((a, b) => b.score - a.score || String(b.published_at || '').localeCompare(String(a.published_at || '')));
    // Balance channels and publishers before filling spare slots by relevance.
    const balanced = [], remaining = [...scored];
    const sourceCounts = {}, channelCounts = {};
    while (remaining.length) {
      let best = 0, bestScore = -Infinity;
      remaining.forEach((row, index) => { const value = row.score - (sourceCounts[row.source_id] || 0) * 6 - (channelCounts[row.channel] || 0) * 4; if (value > bestScore) { best = index; bestScore = value; } });
      const [row] = remaining.splice(best, 1); balanced.push(row);
      sourceCounts[row.source_id] = (sourceCounts[row.source_id] || 0) + 1;
      channelCounts[row.channel] = (channelCounts[row.channel] || 0) + 1;
    }
    const selected = [], deferred = [];
    let buzzCount = 0;
    const maxBuzz = Math.floor(limit * (buzz.max_share ?? 0.1));
    for (const row of balanced) {
      if (row.kind === 'industry_buzz') {
        if (buzzCount < maxBuzz) { deferred.push(row); buzzCount++; }
      } else if (selected.length < limit) selected.push(row);
    }
    // Keep the ratio bounded even when fewer than the configured limit exist.
    const allowed = buzz.enabled && buzz.max_share > 0 ? Math.min(deferred.length, buzz.max_share === 1 ? limit : Math.floor(selected.length * buzz.max_share / (1 - buzz.max_share))) : 0;
    return [...selected.slice(0, limit - allowed), ...deferred.slice(0, allowed)].slice(0, limit);
  }
  function frontpageRows(available, preferences, context) {
    const cfg = preferences.frontpage || {}, leadHours = cfg.lead_hours ?? 72, fallbackHours = cfg.fallback_hours ?? 168;
    const importance = {major:56,outcome:46,announcement:42,programme:30,reporting:22,ordinary:16,service:6,...cfg.editorial_points};
    const freshnessHours = Math.max(1, cfg.freshness_hours ?? 72), eventWindowDays = Math.max(1, cfg.event_window_days ?? 7);
    const instant = context?.mode === 'demo' && context.reference_date ? new Date(context.reference_date + 'T12:00:00Z') : new Date();
    const eventDays = due => {
      if (due?.date && due.timezone) {
        try { return daysBetween(localDate(due.timezone, instant), due.date); }
        catch { return null; }
      }
      return Number.isFinite(due?.days) ? due.days : null;
    };
    const sameStory = (first, second) => {
      const a = first.frontpage_editorial, b = second.frontpage_editorial;
      if (!a.story || a.story !== b.story) return false;
      if (a.edition_year && b.edition_year && a.edition_year !== b.edition_year) return false;
      const age = first.frontpage_age_hours, otherAge = second.frontpage_age_hours;
      return age === null || otherAge === null || Math.abs(age - otherAge) <= (cfg.story_window_hours ?? fallbackHours);
    };
    const titleKeys = row => [row.title_original,displayTitle(row)].filter(Boolean).map(title => title.normalize('NFKC').toLowerCase().trim());
    let known = [], undated = [];
    for (const original of available) {
      if ((original.is_demo && context?.mode !== 'demo') || original.evidence_status === 'unverified') continue;
      const rank = priorityOf(original) || {}, published = Date.parse(original.published_at || '');
      const days = eventDays(rank.due);
      let age = null;
      if (Number.isFinite(published)) {
        const elapsed = (instant.getTime() - published) / 3600000;
        if (elapsed < -2 || elapsed > fallbackHours) continue;
        age = Math.max(0, elapsed);
      } else if (days === null || days < 0 || days > (cfg.undated_event_days ?? 2)) continue;
      const obituary = Boolean(rank.obituary);
      const editorial = rank.frontpage_editorial || {};
      const freshness = age === null ? 0 : (cfg.freshness_points ?? 20) * Math.max(0, 1 - age / freshnessHours);
      const event = days !== null && days >= 0 && days <= eventWindowDays ? (cfg.event_points ?? 8) * (1 - days / eventWindowDays) : 0;
      const fallbackDecay = age === null ? 0 : (cfg.fallback_decay_points ?? 18)
        * Math.min(1, Math.max(0, age - freshnessHours) / Math.max(1, fallbackHours - freshnessHours));
      const score = (importance[editorial.category] ?? importance.ordinary) + freshness + event - fallbackDecay
        - (rank.recommendation_penalty || 0) - (obituary ? cfg.obituary_penalty ?? 32 : 0);
      const row = {...original, frontpage_score:score, frontpage_age_hours:age, frontpage_obituary:obituary, frontpage_editorial:editorial, frontpage_basis:age === null ? 'confirmed_upcoming_event' : 'published_at'};
      (age === null ? undated : known).push(row);
    }
    const tailCompare = (a,b)=>(a.frontpage_age_hours ?? fallbackHours)-(b.frontpage_age_hours ?? fallbackHours) || (a.id < b.id ? -1 : a.id > b.id ? 1 : 0);
    const compare = (a,b)=>b.frontpage_score-a.frontpage_score || tailCompare(a,b);
    const versions = [...known,...undated].filter(r=>r.frontpage_editorial.story).sort((a,b)=>
      Number(headlineReady(b))-Number(headlineReady(a)) || Number(a.frontpage_age_hours === null)-Number(b.frontpage_age_hours === null) || compare(a,b));
    const representatives = [], redundant = new Set();
    for (const row of versions) {
      if (representatives.some(other=>other.channel !== row.channel && sameStory(row,other))) redundant.add(row.id);
      else representatives.push(row);
    }
    known = known.filter(r=>!redundant.has(r.id));
    undated = undated.filter(r=>!redundant.has(r.id));
    const isHeadline = r=>r.kind !== 'industry_buzz' && !r.frontpage_obituary && r.frontpage_editorial.category !== 'service' && headlineReady(r);
    const eligible = known.filter(isHeadline), recent = eligible.filter(r=>r.frontpage_age_hours <= leadHours);
    const leadPool = recent.length ? recent : eligible.length ? eligible : undated.filter(isHeadline);
    const lead = [...leadPool].sort(compare)[0];
    if (!lead) return [];
    const rows = [lead], seenIds = new Set([lead.id]), seenTitles = new Set(titleKeys(lead)), counts = {[lead.source_id]:1};
    let obituaries = 0;
    for (const [channel,maximum] of [['film',5],['art',5],['photography',5],['industry_buzz',4]]) {
      let count = maximum;
      if (channel === 'industry_buzz') {
        if (preferences.industry_buzz?.enabled === false) continue;
        const share = Math.max(0, Math.min(1, preferences.industry_buzz?.max_share ?? 0.1));
        if (share < 1) count = Math.min(count, Math.floor(rows.length * share / (1 - share)));
      }
      const matches = r=>channel === 'industry_buzz' ? r.kind === 'industry_buzz' : r.kind !== 'industry_buzz' && r.channel === channel;
      let candidates = known.filter(matches); if (!candidates.length) candidates = undated.filter(matches);
      for (let i=0;i<count;i++) {
        candidates = candidates.filter(r=>!seenIds.has(r.id) && !titleKeys(r).some(title=>seenTitles.has(title))
          && !rows.some(picked=>sameStory(r,picked)));
        const choices = i === 0 && channel !== 'industry_buzz' ? candidates.filter(isHeadline)
          : candidates.filter(r=>!r.frontpage_obituary || obituaries < (cfg.obituary_limit ?? 1));
        if (!choices.length) break;
        const adjusted = r=>r.frontpage_score-(counts[r.source_id]||0)*(cfg.source_repeat_penalty ?? 6);
        const row = choices.sort((a,b)=>adjusted(b)-adjusted(a) || tailCompare(a,b))[0];
        rows.push(row); seenIds.add(row.id); titleKeys(row).forEach(title=>seenTitles.add(title)); counts[row.source_id]=(counts[row.source_id]||0)+1;
        obituaries += Number(row.frontpage_obituary);
      }
    }
    return rows;
  }
  const eventInstant = event => event.event_type === 'call_deadline' ? event.deadline_at : event.start_at;
  const timeLabel = event => { const value = eventInstant(event); return value ? new Intl.DateTimeFormat('zh-CN', { timeZone: event.timezone, year: 'numeric', month: '2-digit', day: '2-digit', hour: '2-digit', minute: '2-digit', hourCycle: 'h23' }).format(new Date(value)) + ' · ' + event.timezone : dateLabel(event.start_date) + (event.time_status === 'conflict' ? ' · 时刻有冲突' : ''); };
  function eventState(event, reference, instant = new Date()) {
    if (event.date_precision !== 'day') return { label: event.date_precision === 'month' ? '月份已公布' : '时间待确认', tone: 'muted' };
    const untilStart = daysBetween(reference, event.start_date);
    if (event.event_type === 'call_deadline') {
      if ((event.deadline_at && new Date(event.deadline_at) <= instant) || untilStart < 0) return { label: '已截止', tone: 'muted' };
      if (untilStart === 0) return { label: event.time_status === 'conflict' ? '今日截止 · 时刻需核对' : '今日截止', tone: 'urgent' };
      return { label: `${untilStart} 天后截止`, tone: untilStart <= 7 ? 'urgent' : 'upcoming' };
    }
    if (event.start_at && new Date(event.start_at) <= instant && !event.end_at) return { label: '已开始', tone: 'muted' };
    const untilEnd = daysBetween(reference, event.end_date);
    if (untilEnd !== null && untilEnd < 0) return { label: '已结束', tone: 'muted' };
    if (untilStart !== null && untilStart > 0) return { label: `${untilStart} 天后${event.event_type === 'exhibition' ? '开幕' : '开始'}`, tone: 'upcoming' };
    if (untilEnd !== null && untilEnd <= 7) return { label: untilEnd === 0 ? '今日结束' : `还有 ${untilEnd} 天结束`, tone: 'urgent' };
    if (event.event_type === 'exhibition') return { label: '正在展出', tone: 'active' };
    return { label: untilStart === 0 ? '今日开始' : '已开始', tone: 'active' };
  }
  function validateImport(data, dataset, defaults, { allowUnloadedContent = false } = {}) {
    if (!data || data.schema_version !== 1 || !Array.isArray(data.bookmarks) || !data.preferences || data.bookmarks.length > 5000) throw new Error('不是兼容的幕间休息导出文件');
    const preferences = { ...defaults, ...data.preferences };
    if (!Number.isInteger(preferences.daily_selection_limit) || preferences.daily_selection_limit < 1 || preferences.daily_selection_limit > 50) throw new Error('精选数量无效');
    if (!Array.isArray(preferences.interests) || !Array.isArray(preferences.followed_entities) || [...preferences.interests, ...preferences.followed_entities].some(x => typeof x !== 'string' || x.length > 200)) throw new Error('兴趣或关注名单无效');
    if (typeof preferences.default_city !== 'string' || preferences.default_city.length > 80) throw new Error('城市无效');
    if (preferences.disabled_sources && (!Array.isArray(preferences.disabled_sources) || preferences.disabled_sources.some(id => typeof id !== 'string'))) throw new Error('来源设置无效');
    const buzz = preferences.industry_buzz;
    if (!buzz || typeof buzz.enabled !== 'boolean' || typeof buzz.max_share !== 'number' || buzz.max_share < 0 || buzz.max_share > 1) throw new Error('圈内动态设置无效');
    try { localDate(preferences.reading_timezone); } catch { throw new Error('时区无效'); }
    if (!['global', 'follow_city'].includes(preferences.news_scope)) throw new Error('阅读范围无效');
    preferences.industry_buzz = { ...buzz, include_unverified_in_today: false };
    preferences.excluded_topics = defaults.excluded_topics;
    const seen = new Map();
    for (const row of data.bookmarks) {
      const type = row.content_id ? 'content' : 'event', id = row.content_id || row.event_id;
      if (Boolean(row.content_id) === Boolean(row.event_id) || typeof id !== 'string' || id.length > 200 || !Object.prototype.hasOwnProperty.call(statusNames, row.status)) throw new Error('收藏格式无效');
      const records = type === 'content' ? dataset.content : dataset.events;
      if (!(allowUnloadedContent && type === 'content') && !records.some(x => x.id === id)) throw new Error('收藏引用了不存在的内容，请先恢复对应内容库');
      if (typeof (row.note || '') !== 'string' || (row.note || '').length > 2000) throw new Error('收藏备注无效');
      seen.set(`${type}:${id}`, { ...row, note: row.note || '' });
    }
    return { schema_version: 1, preferences, bookmarks: [...seen.values()] };
  }
  function calendarFile(events) {
    const clean = value => String(value || '').replace(/\\/g, '\\\\').replace(/\r\n|\r|\n/g, '\\n').replace(/,/g, '\\,').replace(/;/g, '\\;');
    const lines = ['BEGIN:VCALENDAR', 'VERSION:2.0', 'PRODID:-//Intermission//Arts News Calendar//ZH', 'X-WR-CALNAME:幕间休息', 'CALSCALE:GREGORIAN'];
    for (const event of events) {
      if (event.date_precision !== 'day' || dateNumber(event.start_date) === null) continue;
      const end = new Date((dateNumber(event.end_date || event.start_date) + 1) * 86400000).toISOString().slice(0, 10);
      const value = eventInstant(event);
      const stamp = date => new Date(date).toISOString().replace(/[-:]/g, '').split('.')[0] + 'Z';
      const dates = value ? ['DTSTART:' + stamp(value), ...(event.end_at ? ['DTEND:' + stamp(event.end_at)] : [])] : ['DTSTART;VALUE=DATE:' + event.start_date.replace(/-/g, ''), 'DTEND;VALUE=DATE:' + end.replace(/-/g, '')];
      const notes = [event.is_demo ? '虚构示例，不能作为实际安排。' : '', event.time_note, event.closure_note || '开放日与预约请核对原文。', event.price_text, event.eligibility_note, event.booking_url].filter(Boolean).join(' ');
      lines.push('BEGIN:VEVENT', 'UID:' + clean(event.id) + '@culture-desk.local', 'DTSTAMP:' + stamp(new Date()), ...dates, 'SUMMARY:' + clean(displayTitle(event)), 'LOCATION:' + clean([event.city, event.venue].filter(Boolean).join(' ')), 'DESCRIPTION:' + clean(notes), 'URL:' + safeUrl(event.evidence_url), 'END:VEVENT');
    }
    lines.push('END:VCALENDAR');
    // RFC 5545 folds at 75 octets, not 75 Unicode characters.
    const encoder = new TextEncoder();
    return lines.map(line => { let parts = [], current = '', size = 0; for (const char of line) { const bytes = encoder.encode(char).length; if (size + bytes > 75) { parts.push(current); current = ' '; size = 1; } current += char; size += bytes; } parts.push(current); return parts.join('\r\n'); }).join('\r\n') + '\r\n';
  }
  const api = { fetchTimed, bodyPending, needBody, takeWantedBodies, attachBody, setSearchTexts, frontpageRows, distinctNews, babelReaderUrl, sourceText, priorityOf, priorityRank, priorityCompare, editorialReady, headlineReady, machineReady, originalPageUrl, articleBlocks, readerRoute, calendarRoute, parseRoute, displayTitle, readingSummary, safeImageUrl, translatedArticleUrl, channels, kinds, eventTypes, statusNames, evidenceNames, countryLabels, cityCountries, languageLabels, registry, locations, locationLabel, escape, safeUrl, daysBetween, dateLabel, localDate, matches, isCurrentContent, selectToday, eventInstant, timeLabel, eventState, validateImport, calendarFile, calendarEventAllowed };
  if (typeof module !== 'undefined' && module.exports) module.exports = api;
  root.CultureCore = api;
})(typeof window !== 'undefined' ? window : globalThis);
