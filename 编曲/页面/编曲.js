import { busy, card, keysHelp, onLeave, showError, timeSig } from '/共用/程序.js';
import {
  BASE_SOLO_BUS_CALIBRATION,
  computePartGain,
  computeSoloBusCompensation,
  computeStemClockTime,
  decodeStemsWithConcurrency,
  scheduleStemsPlayback,
  stopStemsPlayback,
} from './混音引擎.js';
const $ = id => document.getElementById(id), key = new URLSearchParams(location.search).get('k'), api = p => `/${p}${p.includes('?') ? '' : '?'}k=${key}`;
const INK = '#111827', INK2 = '#374151', INK3 = '#5b6570', RED = '#dc2626', BLUE = '#2563eb', AMBER = '#b45309', TEAL = '#0d9488', LINE = '#e5e8ec';
const ICON = {
  play: '<svg viewBox="0 0 24 24"><path d="M7 4.500v15l13-7.500z"/></svg>',
  stop: '<svg viewBox="0 0 24 24"><path d="M6 5h4.500v14H6zM13.500 5H18v14h-4.500z"/></svg>'
};
const aliveEs = new EventSource(api('alive'));
const send = async (p, method, body) => {
  const r = await fetch(api(p), { method, body: body && JSON.stringify(body) }), t = await r.text();
  if (!r.ok) throw new Error(t || `出错了（${r.status}）`);
  return t ? JSON.parse(t) : null;
};
let lastSay = '';
let sayTimer = 0;
const say = t => {                    // 停一会儿自己消失；同一句再说一次就重新计时
  const v = t ?? ''; clearTimeout(sayTimer); if (v) sayTimer = setTimeout(() => say(''), 6000);
  if (v === lastSay) return; lastSay = v; $('say').textContent = v;
};
const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };

// ── 角色配色（与 听音 统一）──
function roleColor(L) {
  if (L.fx) return { main: '#d46a20', bg: 'rgba(212,106,32,.11)', border: 'rgba(212,106,32,.35)' };
  if (L.类 === '鼓' || /鼓/.test(L.名)) return { main: '#d94e34', bg: 'rgba(217,78,52,.11)', border: 'rgba(217,78,52,.35)' };
  if (L.贝斯 || /贝斯|低音/.test(L.名)) return { main: '#1d6fa5', bg: 'rgba(29,111,165,.11)', border: 'rgba(29,111,165,.35)' };
  if (L.主旋律 || /钢琴|马林巴|钟琴|木琴|竖琴|颤音琴|钩子|主/.test(L.名 + L.乐器)) return { main: '#c87d14', bg: 'rgba(200,125,20,.12)', border: 'rgba(200,125,20,.38)' };
  if (/琶音|玻璃|合成|锯齿|电子/.test(L.名 + L.乐器)) return { main: '#148f8b', bg: 'rgba(20,143,139,.11)', border: 'rgba(20,143,139,.35)' };
  if (/弦乐|圆号|长笛|木管|铜管/.test(L.名 + L.乐器)) return { main: '#7a52a8', bg: 'rgba(122,82,168,.11)', border: 'rgba(122,82,168,.35)' };
  return { main: '#4f6d7a', bg: 'rgba(79,109,122,.11)', border: 'rgba(79,109,122,.35)' };
}
const NOTE_NAMES = ['C', 'C#', 'D', 'Eb', 'E', 'F', 'F#', 'G', 'Ab', 'A', 'Bb', 'B'];
const midiName = m => `${NOTE_NAMES[((m % 12) + 12) % 12]}${Math.floor(m / 12) - 1}`;

// ── 状态 ──
const ROW_H = 68;
let followOn = true;
const setFollow = on => { followOn = !!on; $('follow')?.setAttribute('aria-checked', String(followOn)); };
$('follow').onclick = () => setFollow(!followOn);
let V = null, R = null, instCatalog = [], ver = { 谱: -1, 出: -1 }, carded = false;
let src = { kind: 'full' };         // full（成品/实时分轨）| step(2..4) | loop(第1步某项)
let pps = 0, viewStart = 0, userZoomed = false; // 横向缩放（像素/秒）与视口左边界（秒）
let loopRange = null;               // { a, z, label } 段落或 A-B 局部循环
let selRange = null;                // { a, z, layer } Shift 框选区间
let noteRange = null;               // { 在, 到, 层 } 留言区间
let inspectCell = null;             // { 层, 段, from, 小节, pat } 双击放大镜
let hover = null, clickTimer = 0;

// 实时混音状态
const muted = new Set(), soloed = new Set(), partPick = new Set();
const liveDb = {};                  // 层名 -> 当前推子 dB（未保存前实时监听）
const savedDb = {};                 // 层名 -> 编曲.json 里保存的 dB

const rows = () => V ? V.层.concat(V.点缀?.下 ? [{ 名: '点缀', 类: '点缀', 乐器: V.点缀.乐器.join('、'), 响: V.点缀.响, fx: true, 说: '点缀：镲、定音鼓、上扬这类只响一下的，写在谱的“点缀”里' }] : []) : [];
const allParts = () => {
  if (R?.声部?.length) return R.声部;
  if (R?.听) return Object.keys(R.听).map(k => ({ 名: k, 层: k.split('·', 1)[0], 乐器: k.includes('·') ? k.split('·', 1)[1] : null, 送: 0, 有: true }));
  return [];
};
const partsOf = name => allParts().filter(p => p.层 === name);
const sections = () => V?.段?.length ? V.段.map((x, i) => ({ ...x, i })) : V ? [{ 名: '循环（还没排段落）', 从: 0, 小节: V.循环.小节, 用: V.循环.用, i: null }] : [];
const barsAll = () => sections().reduce((a, x) => a + x.小节, 0);
const total = () => V ? Math.max(V.开头空 + barsAll() * V.小节秒, R?.时长 ?? 0, 1) : 1;
const barT = b => V.开头空 + b * V.小节秒;
const onSong = () => src.kind !== 'loop';
function where(t) {
  const u = Math.max(0, t - V.开头空), b = Math.floor(u / V.小节秒), k = Math.floor((u - b * V.小节秒) / (V.小节秒 / V.每小节拍));
  return [Math.min(b + 1, Math.max(1, barsAll())), Math.min(k + 1, V.每小节拍)];
}

// ── 音频引擎：Step 5 用 Web Audio AudioBufferSourceNode 共享采样钟 0ms 精确同步 + 独奏总线轻量响度补偿 ──
const au = new Audio(); au.preload = 'auto';
const video = $('video');
let actx = null, masterGain = null, safetyLimiter = null, soloBusGain = null;
let reverbIn = null, reverbNode = null, revGain = null, reverbSec = -1, stemCacheVer = -1;
const stemPool = new Map();         // partName -> { part, layer, url, buffer, rms, srcNode, gain, sendGain, analyser, data }
const stemBuffers = new Map();      // partName -> { ver, url, buffer, rms }
const stemInFlight = new Map();
let playing = false, useStems = false, pausedAt = 0;
let playSessionId = 0, stemStartCtxTime = 0, stemStartOffset = 0;

function ensureCtx() {
  if (!actx) {
    actx = new AudioContext();
    soloBusGain = actx.createGain();
    soloBusGain.gain.value = BASE_SOLO_BUS_CALIBRATION;
    safetyLimiter = actx.createDynamicsCompressor();
    safetyLimiter.threshold.value = -2;
    safetyLimiter.knee.value = 3;
    safetyLimiter.ratio.value = 12;
    safetyLimiter.attack.value = 0.002;
    safetyLimiter.release.value = 0.08;
    masterGain = actx.createGain();
    masterGain.gain.value = 0.9;
    soloBusGain.connect(safetyLimiter);
    safetyLimiter.connect(masterGain);
    masterGain.connect(actx.destination);

    reverbIn = actx.createGain();
    reverbIn.gain.value = 1;
    revGain = actx.createGain();
    revGain.gain.value = 0.85;
    revGain.connect(soloBusGain);
  }
  const sec = R?.混响秒 ?? 0.35;
  if (!reverbNode || Math.abs(sec - reverbSec) > 0.05) {
    reverbSec = sec;
    const len = Math.max(1, Math.floor(actx.sampleRate * Math.min(3.5, Math.max(0.2, sec))));
    const ir = actx.createBuffer(2, len, actx.sampleRate);
    for (let ch = 0; ch < 2; ch++) {
      const d = ir.getChannelData(ch);
      for (let i = 0; i < len; i++) d[i] = (Math.random() * 2 - 1) * Math.pow(1 - i / len, 2.6) * 0.45;
    }
    const nextRev = actx.createConvolver();
    nextRev.buffer = ir;
    if (reverbNode) {
      try { reverbIn.disconnect(reverbNode); reverbNode.disconnect(); } catch { }
    }
    reverbNode = nextRev;
    reverbIn.connect(reverbNode);
    reverbNode.connect(revGain);
  }
  return actx;
}

function clearStems(clearDecoded = false) {
  stopStemsPlayback(stemPool.values());
  for (const n of stemPool.values()) {
    try { n.gain.disconnect(); n.sendGain.disconnect(); n.analyser.disconnect(); } catch { }
  }
  stemPool.clear();
  if (clearDecoded) {
    stemBuffers.clear();
    stemInFlight.clear();
  }
}

function ensureStemPool() {
  const list = allParts().filter(p => p.有 && R?.听?.[p.名]);
  if (!list.length) return false;
  if (stemCacheVer === ver.出 && stemPool.size) return true;
  clearStems(stemCacheVer !== ver.出);
  const ctx = ensureCtx();
  for (const p of list) {
    const url = `/出/${R.听[p.名].split('/').map(encodeURIComponent).join('/')}?v=${ver.出}`;
    const gain = ctx.createGain(), sendGain = ctx.createGain(), analyser = ctx.createAnalyser();
    analyser.fftSize = 512;
    gain.connect(analyser); analyser.connect(soloBusGain);
    sendGain.connect(reverbIn);
    const cached = stemBuffers.get(p.名);
    const hasCached = cached && cached.ver === ver.出 && cached.url === url;
    stemPool.set(p.名, {
      part: p, layer: p.层, url,
      buffer: hasCached ? cached.buffer : null,
      rms: hasCached ? cached.rms : 0,
      srcNode: null,
      gain, sendGain, analyser, data: new Float32Array(analyser.fftSize),
    });
  }
  stemCacheVer = ver.出;
  applyLiveGains();
  return stemPool.size > 0;
}

async function ensureDecodedStems(ctx, sessionId) {
  const items = [...stemPool.values()].map(entry => ({
    key: entry.part.名,
    url: entry.url,
    onDecoded: cached => {
      entry.buffer = cached.buffer;
      entry.rms = cached.rms;
    },
  }));
  await decodeStemsWithConcurrency({
    items,
    cache: stemBuffers,
    cacheVer: ver.出,
    inFlight: stemInFlight,
    fetchBuffer: async url => {
      const r = await fetch(url);
      if (!r.ok) throw new Error(`加载分轨失败（${r.status}）`);
      return r.arrayBuffer();
    },
    decodeAudioData: ab => ctx.decodeAudioData(ab),
    concurrency: 4,
    shouldAbort: () => playSessionId !== sessionId,
  });
}

function applyLiveGains() {
  if (!actx) return;
  const now = actx.currentTime;
  const state = { soloed, muted, partPick, liveDb, savedDb };
  const gainsMap = new Map();
  const partsMeta = [];
  for (const n of stemPool.values()) {
    const g = computePartGain(n.part, state);
    gainsMap.set(n.part.名, g);
    partsMeta.push({ 名: n.part.名, rms: n.rms ?? 0 });
    n.gain.gain.setTargetAtTime(g, now, 0.012);
    n.sendGain.gain.setTargetAtTime(g * (n.part.送 ?? 0), now, 0.012);
  }
  if (soloBusGain) {
    const isSoloActive = soloed.size > 0 || partPick.size > 0;
    const comp = computeSoloBusCompensation(partsMeta, gainsMap, isSoloActive);
    soloBusGain.gain.setTargetAtTime(comp, now, 0.025);
  }
}

const hasDirtyMix = () => Object.keys(liveDb).some(k => Math.abs((liveDb[k] ?? 0) - (savedDb[k] ?? 0)) > 0.05);
const needsLiveStems = () => soloed.size > 0 || muted.size > 0 || partPick.size > 0 || hasDirtyMix();
const masterPath = () => R?.步?.['5'] ?? R?.步?.['4'] ?? R?.步?.['3'] ?? R?.步?.['2'] ?? null;
function preloadMaster() {
  const p = masterPath();
  if (!p) return;
  const u = `/出/${p.split('/').map(encodeURIComponent).join('/')}?v=${ver.出}`;
  if (au.dataset.u !== u) { au.src = u; au.dataset.u = u; au.load(); }
}

function ensureLiveMode() {
  if (R?.缺分轨) {
    say('这个旧工程的 出/听/ 分轨文件不在磁盘上，请先点右上角「生成分轨」才能独奏/静音和显示实时电平');
    markPlaying(); drawAll();
    return;
  }
  if (src.kind !== 'full') src = { kind: 'full' };
  if (playing && !useStems && needsLiveStems()) startAudio(curTime());
  else applyLiveGains();
  markPlaying(); drawAll();
}

function curTime() {
  if (!playing) return pausedAt;
  if (useStems && actx) return computeStemClockTime(actx.currentTime, stemStartCtxTime, stemStartOffset, total());
  return au.currentTime || 0;
}

function stopAudio(keepPos = true) {
  playSessionId++;
  if (keepPos && playing) pausedAt = curTime();
  stopStemsPlayback(stemPool.values());
  au.pause(); video.pause();
  playing = false;
  useStems = false;
  $('play').innerHTML = ICON.play;
  clearMeters();
  drawAll();
}

async function startAudio(fromSec = pausedAt) {
  if (!R) return say('还没出声，等一下');
  stopAudio(false);
  const mySession = ++playSessionId;
  const startAt = Math.max(0, Math.min(total() - 0.05, fromSec));
  pausedAt = startAt;
  // 只有开启独奏/静音/单听鼓件/拖动推子时才启动多轨分轨池；平时直接播预加载好的母带成品，点击即响（<15ms）
  const wantStems = src.kind === 'full' && !R?.缺分轨 && allParts().length > 0 && needsLiveStems();
  if (wantStems && ensureStemPool()) {
    try {
      const ctx = ensureCtx();
      await ctx.resume();
      if (playSessionId !== mySession) return;
      await ensureDecodedStems(ctx, mySession);
      if (playSessionId !== mySession) return;
      applyLiveGains();
      const sched = scheduleStemsPlayback({ ctx, entries: stemPool.values(), startAt, leadSec: 0.015 });
      stemStartCtxTime = sched.startCtxTime;
      stemStartOffset = sched.startOffset;
      useStems = true; playing = true;
      $('play').innerHTML = ICON.stop;
      if (V.画面) { video.currentTime = startAt; video.play().catch(() => { }); }
      tick();
      return;
    } catch (e) {
      if (playSessionId !== mySession) return;
      say(`分轨启动失败，切回成品文件：${e.message}`);
    }
  }
  if (playSessionId !== mySession) return;
  // 成品母带（预加载即播）或 Step 1–4
  const p = src.kind === 'loop' ? src.path : src.kind === 'step' ? R?.步?.[src.n] : masterPath();
  if (!p) return say('这一步还没出声');
  const u = `/出/${p.split('/').map(encodeURIComponent).join('/')}?v=${ver.出}`;
  if (au.dataset.u !== u) { au.src = u; au.dataset.u = u; }
  useStems = false;
  try {
    const dur = Number.isFinite(au.duration) ? au.duration : total();
    au.currentTime = src.kind === 'loop' ? 0 : Math.min(startAt, Math.max(0, dur - 0.05));
    await au.play();
    if (playSessionId !== mySession) { au.pause(); return; }
    playing = true; $('play').innerHTML = ICON.stop;
    if (V.画面 && onSong()) { video.currentTime = au.currentTime; video.play().catch(() => { }); }
    tick();
  } catch (e) { say(`放不出来：${e.message}`); }
}

au.onended = () => { if (playing && !useStems) { if (src.kind === 'loop') { au.currentTime = 0; au.play(); } else stopAudio(true); } };

function seek(t, autoStart = false) {
  const clamped = Math.max(0, Math.min(total() - 0.01, t));
  pausedAt = clamped;
  if (V.画面 && onSong()) { try { video.currentTime = clamped; } catch { } }
  if (playing) {
    if (useStems || src.kind === 'loop') {
      startAudio(clamped);
      return;
    }
    try { au.currentTime = clamped; } catch { }
    ensureVisible(clamped); drawAll();
  } else if (autoStart) {
    startAudio(clamped);
  } else {
    playSessionId++;
    ensureVisible(clamped); drawAll();
  }
}

function clearMeters() {
  for (const m of document.querySelectorAll('#names .meter i')) m.style.height = '0%';
}
function updateMeters() {
  if (!playing) return;
  const levels = {};
  if (useStems && stemPool.size) {
    for (const n of stemPool.values()) {
      n.analyser.getFloatTimeDomainData(n.data);
      let pk = 0;
      for (let i = 0; i < n.data.length; i++) { const v = Math.abs(n.data[i]); if (v > pk) pk = v; }
      levels[n.layer] = Math.max(levels[n.layer] ?? 0, pk);
    }
    for (const row of document.querySelectorAll('#names .row')) {
      const pk = levels[row.dataset.name] ?? 0;
      const db = pk > 1e-4 ? 20 * Math.log10(pk) : -60;
      const pct = Math.max(0, Math.min(100, Math.round((db + 54) / 51 * 100)));
      const bar = row.querySelector('.meter i');
      if (bar) {
        bar.style.height = `${pct}%`;
        bar.style.background = db > -6 ? '#d94e34' : db > -18 ? '#c87d14' : '#26a67a';
      }
    }
    return;
  }
  // 无分轨文件（或 Step 2-4）时：按当前播放时刻各层事件强弱给出参考电平跳动
  const t = curTime();
  for (const row of document.querySelectorAll('#names .row')) {
    const nm = row.dataset.name, ev = R?.事件?.[nm] ?? [];
    let lv = 0;
    for (const [et, , ed, v] of ev) {
      if (t >= et && t <= et + Math.max(0.18, ed)) {
        const decay = Math.max(0.25, 1 - (t - et) / Math.max(0.25, ed));
        lv = Math.max(lv, Math.min(1, v * decay));
      }
    }
    const bar = row.querySelector('.meter i');
    if (bar) {
      bar.style.height = `${Math.round(lv * 88)}%`;
      bar.style.background = lv > 0.78 ? '#d94e34' : lv > 0.48 ? '#c87d14' : '#26a67a';
    }
  }
}

function tick() {
  if (!playing) return;
  const t = curTime();
  if (onSong() && loopRange && t >= loopRange.z - 0.03) {
    startAudio(loopRange.a);
    return;
  }
  if (useStems && t >= total() - 0.04) {
    if (loopRange) { startAudio(loopRange.a); return; }
    stopAudio(false); pausedAt = 0; drawAll(); return;
  }
  if (V.画面 && onSong() && Math.abs(video.currentTime - t) > 0.08) video.currentTime = t;
  if (onSong() && followOn) followPlayhead(t);
  updateMeters();
  drawAll();
  requestAnimationFrame(tick);
}

// ── 混音脏状态 ──
function checkMixDirty() {
  const dirty = Object.keys(liveDb).some(k => Math.abs((liveDb[k] ?? 0) - (savedDb[k] ?? 0)) > 0.05);
  $('saveMix').hidden = $('resetMix').hidden = !dirty;
  for (const row of document.querySelectorAll('#names .row')) {
    const nm = row.dataset.name;
    row.querySelector('.fader')?.classList.toggle('dirty', Math.abs((liveDb[nm] ?? 0) - (savedDb[nm] ?? 0)) > 0.05);
  }
}
$('saveMix').onclick = async () => {
  try {
    await send('mix', 'PUT', { 混音: { ...liveDb } });
    for (const k of Object.keys(liveDb)) savedDb[k] = liveDb[k];
    checkMixDirty();
    say('混音已写进 编曲.json，后台正在重出母带成品…');
  } catch (e) { say(e.message); }
};
$('resetMix').onclick = () => {
  for (const k of Object.keys(savedDb)) liveDb[k] = savedDb[k];
  for (const row of document.querySelectorAll('#names .row')) {
    const nm = row.dataset.name, v = savedDb[nm] ?? 0;
    const inp = row.querySelector('input'), out = row.querySelector('output');
    if (inp) inp.value = v;
    if (out) out.textContent = `${v > 0 ? '+' : ''}${v} dB`;
  }
  applyLiveGains(); checkMixDirty(); say('已还原到上次保存的混音');
};

// ── 数据刷新 ──
function updateFactsDisplay() {
  if (!V) return;
  const bpmInp = $('bpmInput');
  if (bpmInp && document.activeElement !== bpmInp) bpmInp.value = String(V.速度);
  const bars = V.段.reduce((a, x) => a + x.小节, 0);
  const actualSec =
    (Number.isFinite(au.duration) && au.duration > 0.2 ? au.duration : null) ??
    R?.成品秒 ??
    R?.时长 ??
    total();
  const durLabel = actualSec >= 60
    ? `${Math.floor(actualSec / 60)}:${String(Math.round(actualSec % 60)).padStart(2, '0')}`
    : `${actualSec.toFixed(1)} 秒`;
  $('facts').textContent = `· ${timeSig(V.每小节拍, V)} · ` + (bars ? `${V.段.length} 段 ${bars} 小节 · ${durLabel}` : `循环 ${V.循环.小节} 小节 · ${durLabel}`);
}
au.addEventListener('loadedmetadata', () => updateFactsDisplay());

async function refresh() {
  const s = await (await fetch(api('state'))).json();
  if (s.结果) R = s.结果;
  if (Array.isArray(s.音色库)) instCatalog = s.音色库;
  showState(s);
  const outChanged = s.出版 !== ver.出;
  ver = { 谱: s.谱版, 出: s.出版 };
  if (!s.谱) {
    if (V) return;                       // AI 正改到一半、谱暂时有错：留着上一版的画面和声音，状态栏说哪里错
    showError('编曲谱打不开', s.谱错 || s.错 || '谱文件格式有误，请检查编曲.json。', '编曲');
    return;
  }
  V = s.谱; R = s.结果;
  $('wait').hidden = true;
  document.title = `编曲 · ${V.名}`;
  $('name').textContent = V.名;
  $('name').title = V.目录名 && V.目录名 !== V.名 ? `${V.名}（目录：${V.目录名}）` : V.名;
  const bars = V.段.reduce((a, x) => a + x.小节, 0);
  updateFactsDisplay();
  if (V.画面 && !video.src) { video.src = `/画/${encodeURIComponent(V.画面)}`; $('film').hidden = false; }
  for (const L of rows()) {
    const wasDirty = savedDb[L.名] != null && Math.abs((liveDb[L.名] ?? savedDb[L.名]) - savedDb[L.名]) > 0.05;
    savedDb[L.名] = L.响;
    if (!wasDirty || liveDb[L.名] == null) liveDb[L.名] = L.响;
  }
  buildNames(); buildSteps(); buildNotes(); layout();
  if (outChanged) {
    stemCacheVer = -1; clearStems(true);
    preloadMaster();
    if (playing) startAudio(curTime());
  } else if (!au.dataset.u) {
    preloadMaster();
  }
  if (R && !carded) { carded = true; card(`${V.层.length} 层 · ${bars} 小节`, $('map')); }
}

let isBusy = false, sseCancelledState = false;
function syncBusy(on) {
  const next = !!on;
  if (next === isBusy) return;
  isBusy = next;
  busy(isBusy);
}
$('genStems').onclick = async () => {
  try {
    sseCancelledState = false;
    syncBusy(true);
    await send('again', 'POST');
    $('genStems').hidden = true;
    say('正在重新出声并生成分轨文件，完成后即可独奏/静音和显示实时电平…');
  } catch (e) {
    syncBusy(false);
    say(e.message);
  }
};
$('cancelRender').onclick = async () => {
  $('cancelRender').hidden = true;
  syncBusy(false);
  sseCancelledState = true;
  $('state').className = 'quiet';
  $('state').textContent = '已取消重渲';
  try {
    await send('cancel', 'POST');
  } catch (e) {
    say(e.message);
  }
};
function trouble(text) {                 // 错误整句写在标题下面，不截断；没错就收起来
  const box = $('trouble'), full = text && V ? `${text}（上一版还能接着听，改好会自己更新）` : text;
  if (box.textContent === full) return;
  box.textContent = full; box.hidden = !full; if (V) layout();
}
function showState(s) {
  const p = s.进度;
  const busyNow = !!(s.正在 || p?.busy);
  syncBusy(busyNow);
  const st = $('state');
  trouble(busyNow ? '' : s.谱错 ? `谱有错 ${s.谱错}` : s.错 ? `出声出错：${s.错}` : '');
  const cancelBtn = $('cancelRender');
  if (cancelBtn) cancelBtn.hidden = !busyNow;
  $('genStems').hidden = !R?.缺分轨 || busyNow;
  if (busyNow) {
    sseCancelledState = false;
    st.className = 'busy';
    st.textContent = p?.label ? `重渲中 ${p.label}…` : '后台重出中…（旧音频可继续听）';
  } else if (s.谱错 || s.错) {
    sseCancelledState = false;
    st.className = 'bad';
    st.textContent = s.谱错 ? '谱有错' : '出声出错';
  } else if (p?.cancelled || sseCancelledState) {
    st.className = 'quiet';
    st.textContent = '已取消重渲';
  } else if (R?.缺分轨) {
    st.className = 'bad';
    st.textContent = '缺分轨文件（独奏/静音需先点「生成分轨」）';
  } else if (R?.旧) {
    st.className = 'bad';
    st.textContent = '谱改过，成品还是上一版';
  } else {
    st.className = 'quiet';
    st.textContent = R ? `已出声 ${new Date(R.做于 * 1000).toLocaleTimeString().slice(0, -3)}` : '';
  }
}
aliveEs.addEventListener('progress', async e => {
  let p;
  try { p = JSON.parse(e.data); } catch { return; }
  const st = $('state'), cancelBtn = $('cancelRender');
  if (p.busy) {
    sseCancelledState = false;
    if (cancelBtn) cancelBtn.hidden = false;
    $('genStems').hidden = true;
    syncBusy(true);
    st.className = 'busy';
    st.textContent = `重渲中 ${p.label || ''}…`;
  } else {
    if (cancelBtn) cancelBtn.hidden = true;
    syncBusy(false);
    if (p.cancelled) {
      sseCancelledState = true;
      st.className = 'quiet';
      st.textContent = '已取消重渲';
      $('genStems').hidden = !R?.缺分轨;
    } else if (p.done) {
      sseCancelledState = false;
      if (p.err) {
        st.className = 'bad';
        st.textContent = '出声出错';
      }
      await refresh();
    }
  }
});
const pollTimer = setInterval(async () => {
  try {
    const s = await (await fetch(api('status'))).json();
    showState(s);
    if (s.谱版 !== ver.谱 || s.出版 !== ver.出) await refresh();
  } catch { }
}, 1200);

onLeave(() => {
  clearInterval(pollTimer);
  try { aliveEs.close(); } catch { }
  stopAudio(false);
  clearStems(true);
  try { au.removeAttribute('src'); au.load(); } catch { }
  try { video.pause(); video.removeAttribute('src'); video.load(); } catch { }
  if (actx) { try { actx.close(); } catch { } actx = null; masterGain = null; safetyLimiter = null; soloBusGain = null; reverbIn = null; reverbNode = null; revGain = null; }
});

// ── 顶部步骤栏 ──
function buildSteps() {
  const loop = $('loop'); loop.replaceChildren();
  (R?.步?.['1'] ?? []).forEach(([name, path], i) => {
    if (i) loop.append(el('i', '', '→'));
    const b = el('button', '', i ? `＋${name}` : name);
    b.dataset.path = path;
    b.onclick = () => setSrc({ kind: 'loop', path, 名: R.步['1'].slice(0, i + 1).map(x => x[0]).join('+') });
    loop.append(b);
  });
  for (const b of document.querySelectorAll('#stepbar [data-step]')) {
    const n = b.dataset.step;
    b.disabled = n === '1' ? !(R?.步?.['1']?.length) : !R?.步?.[n];
    b.onclick = () => {
      if (n === '1') {
        const first = R?.步?.['1']?.[0];
        if (first) setSrc({ kind: 'loop', path: first[1], 名: first[0] });
      } else setSrc(n === '5' ? { kind: 'full' } : { kind: 'step', n });
    };
  }
  const pts = R?.对点?.length ? R.对点 : (V?.对点 ?? []).filter(p => p.轻重 === '重' || p.轻重 === '中');
  const bad = pts.filter(p => p.结果 && p.结果 !== '好');
  $('sync').hidden = !pts.length;
  if (pts.length) {
    $('sync').textContent = bad.length ? `画面 ${pts.length} 动作 · ${bad.length} 未卡好` : `画面 ${pts.length} 动作全部卡上`;
    $('sync').className = bad.length ? 'badge sync bad' : 'badge sync';
  }
  const sbox = $('syncList'); sbox.replaceChildren();
  pts.forEach(p => {
    const [b, k] = where(p.秒), isBad = p.结果 && p.结果 !== '好';
    const label = `${isBad ? '⚠ ' : ''}${b}.${k}${p.动作 ? ' ' + p.动作 : ''}`;
    const btn = el('button', isBad ? 'bad' : '', label);
    btn.dataset.sec = p.秒;
    btn.title = `${p.秒.toFixed(2)} 秒【${p.轻重}】${p.动作 || ''}${p.结果 ? `：${p.结果 === '好' ? `卡上，变响 ${p.变响} dB` : p.结果}` : ''}（点一下跳到这里）`;
    btn.onclick = () => { seek(Math.max(0, p.秒 - 0.35), false); ensureVisible(p.秒); drawAll(); };
    sbox.append(btn);
  });
  updateSubbar();
  markPlaying();
}
function updateSubbar() {
  const showLoop = src.kind === 'loop';
  $('loopbox').hidden = !showLoop;
  $('syncbar').hidden = showLoop || !$('syncList').children.length;
}
function setSrc(s) {
  const was = playing, t = onSong() ? curTime() : pausedAt;
  src = s;
  updateSubbar();
  markPlaying();
  if (was) startAudio(s.kind === 'loop' ? 0 : t);
  else drawAll();
}
function markPlaying() {
  for (const b of document.querySelectorAll('#stepbar button, #loop button')) b.classList.remove('playing');
  if (src.kind === 'loop') {
    document.querySelector('#stepbar [data-step="1"]')?.classList.add('playing');
    document.querySelector(`#loop button[data-path="${CSS.escape(src.path)}"]`)?.classList.add('playing');
  } else if (src.kind === 'step') document.querySelector(`#stepbar [data-step="${src.n}"]`)?.classList.add('playing');
  else document.querySelector('#stepbar [data-step="5"]')?.classList.add('playing');

  const label = src.kind === 'loop' ? `循环：${src.名}`
    : src.kind === 'step' ? ['', '', '2 旋律', '3 段落', '4 点缀'][src.n]
    : R?.缺分轨 ? '5 成品（无分轨，仅整首）'
    : partPick.size ? `只听 ${[...partPick].join('、')}`
    : soloed.size ? `独奏 ${[...soloed].join('、')}`
    : muted.size ? `成品（已静音 ${muted.size} 层）`
    : hasDirtyMix() ? '成品（实时混音）'
    : '5 成品';
  $('nowbadge').textContent = label.length > 36 ? label.slice(0, 36) + '…' : label;

  for (const row of document.querySelectorAll('#names .row')) {
    const nm = row.dataset.name;
    const isDim = (soloed.size && !soloed.has(nm)) || muted.has(nm);
    row.classList.toggle('dim', isDim);
    row.querySelector('.mute')?.classList.toggle('on', muted.has(nm));
    row.querySelector('.solo')?.classList.toggle('on', soloed.has(nm));
    for (const c of row.querySelectorAll('.chips button')) c.classList.toggle('on', partPick.has(c.dataset.part));
  }
}

function openDrumInstPopover(anchorBtn, L) {
  const pop = $('drumInstPop');
  if (!pop) return;
  const drumOpts = instCatalog.filter(x => x.类 === '鼓');
  const head = el('div', 'pop-head');
  head.append(el('span', '', `${L.名} · 鼓件音色`));
  const closeBtn = el('button', '', '×');
  closeBtn.onclick = () => { pop.hidden = true; };
  head.append(closeBtn);
  const items = [head];
  for (const [lane, curInst] of Object.entries(L.乐器表 || {})) {
    const row = el('div', 'pop-row');
    row.append(el('span', '', lane));
    const sel = el('select');
    for (const opt of drumOpts) {
      const o = el('option', '', opt.名 + (opt.有 === false ? '（没装）' : ''));
      o.disabled = opt.有 === false && opt.名 !== curInst;
      o.value = opt.名;
      o.title = opt.说;
      sel.append(o);
    }
    sel.value = curInst;
    sel.onchange = async () => {
      try {
        await send('instrument', 'PUT', { 层: L.名, 道: lane, 乐器: sel.value });
        say(`已将「${L.名}·${lane}」改为 ${sel.value}，后台重渲中…`);
        await refresh();
      } catch (e) {
        sel.value = curInst;
        say(e.message);
      }
    };
    row.append(sel);
    items.push(row);
  }
  pop.replaceChildren(...items);
  const r = anchorBtn.getBoundingClientRect();
  pop.hidden = false;
  pop.style.left = `${Math.min(window.innerWidth - 250, Math.max(8, r.left))}px`;
  pop.style.top = `${Math.min(window.innerHeight - 220, r.bottom + 6)}px`;
}

// ── 左侧轨道头 ──
function buildNames() {
  const box = $('names'); box.replaceChildren();
  for (const L of rows()) {
    const col = roleColor(L), row = el('div', 'row');
    row.dataset.name = L.名;
    const sw = el('div', 'swatch'); sw.style.background = col.main;
    const who = el('div', 'who');
    const top = el('div', 'topLine');
    const nm = el('span', 'nm', L.名); nm.title = L.说;
    const ps = partsOf(L.名);
    top.append(nm);
    if (!L.fx && !L.道 && instCatalog.some(x => x.类 === L.类)) {
      const sel = el('select', 'inst-pick');
      sel.title = `${L.说}（可直接切换音色）`;
      sel.setAttribute('aria-label', `${L.名} 音色`);
      for (const item of instCatalog.filter(x => x.类 === L.类)) {
        const o = el('option', '', item.名 + (item.有 === false ? '（没装）' : ''));
        o.disabled = item.有 === false && item.名 !== L.乐器;
        o.value = item.名;
        o.title = item.说;
        sel.append(o);
      }
      sel.value = L.乐器;
      sel.onchange = async () => {
        const prev = L.乐器;
        try {
          await send('instrument', 'PUT', { 层: L.名, 乐器: sel.value });
          say(`已将「${L.名}」音色切换为 ${sel.value}，后台重渲中…`);
          await refresh();
        } catch (e) {
          sel.value = prev;
          say(e.message);
        }
      };
      top.append(sel);
    } else {
      const subText = ps.length > 1
        ? (L.fx ? `${ps.length} 处音效` : `${ps.length} 件打击乐`)
        : [L.乐器, L.主旋律 && '主旋律', L.贝斯 && '贝斯'].filter(Boolean).join(' · ');
      const sub = el('span', 'sub', subText); sub.title = L.说;
      top.append(sub);
      if (L.道 && L.乐器表 && instCatalog.some(x => x.类 === '鼓')) {
        const ib = el('button', 'inst-btn', '音色');
        ib.type = 'button';
        ib.title = '切换鼓层各声部的音色';
        ib.onclick = ev => { ev.stopPropagation(); openDrumInstPopover(ib, L); };
        top.append(ib);
      }
    }
    who.append(top);
    if (ps.length > 1) {
      const chips = el('div', 'chips');
      for (const p of ps) {
        const c = el('button', '', p.乐器); c.dataset.part = p.名; c.disabled = !p.有;
        c.title = p.有 ? `0ms 实时只听「${L.名}·${p.乐器}」` : '整首未响';
        c.onclick = () => {
          if (partPick.has(p.名)) partPick.delete(p.名); else partPick.add(p.名);
          ensureLiveMode();
        };
        chips.append(c);
      }
      who.append(chips);
    }
    const ms = el('div', 'ms');
    const mb = el('button', 'mute', 'M'); mb.title = '静音此层（0ms 实时）'; mb.setAttribute('aria-label', `静音 ${L.名}`);
    mb.onclick = () => {
      if (muted.has(L.名)) muted.delete(L.名); else muted.add(L.名);
      ensureLiveMode();
    };
    const sb = el('button', 'solo', 'S'); sb.title = '独奏此层（可多选，0ms 实时）'; sb.setAttribute('aria-label', `独奏 ${L.名}`);
    sb.onclick = () => {
      if (soloed.has(L.名)) soloed.delete(L.名); else soloed.add(L.名);
      partPick.clear();
      ensureLiveMode();
    };
    ms.append(mb, sb);

    const fader = el('div', 'fader'), inp = el('input'), out = el('output');
    inp.type = 'range'; inp.min = -24; inp.max = 6; inp.step = 0.5; inp.value = liveDb[L.名] ?? L.响;
    const fmt = v => `${v > 0 ? '+' : ''}${v} dB`;
    out.textContent = fmt(+inp.value);
    inp.oninput = () => {
      const v = +inp.value;
      liveDb[L.名] = v; out.textContent = fmt(v);
      checkMixDirty(); ensureLiveMode();
    };
    fader.append(inp, out);

    const meter = el('div', 'meter'); meter.append(el('i'));
    row.append(sw, who, ms, fader, meter);
    box.append(row);
  }
  checkMixDirty();
  markPlaying();
}

// ── 同步纵向滚动（加源锁，彻底消除互相回写导致的卡顿/发涩）──
let scrollSrc = null, scrollUnlock = 0;
function syncScroll(from, to) {
  if (scrollSrc && scrollSrc !== from) return;
  scrollSrc = from;
  if (Math.abs(to.scrollTop - from.scrollTop) >= 1) to.scrollTop = from.scrollTop;
  clearTimeout(scrollUnlock);
  scrollUnlock = setTimeout(() => { scrollSrc = null; }, 80);
}
$('mapWrap').addEventListener('scroll', () => syncScroll($('mapWrap'), $('names')), { passive: true });
$('names').addEventListener('scroll', () => syncScroll($('names'), $('mapWrap')), { passive: true });

// ── 画布尺寸与缩放 ──
const ovCv = $('overview'), ovG = ovCv.getContext('2d');
const ruCv = $('ruler'), ruG = ruCv.getContext('2d');
const mpCv = $('map'), mpG = mpCv.getContext('2d');
const dtCv = $('detail'), dtG = dtCv.getContext('2d');
let W = 800, H = 400, OV_W = 800, OV_H = 46;

function fitCanvas(c, w, h) {
  const dpr = devicePixelRatio || 1;
  c.width = Math.max(1, Math.round(w * dpr));
  c.height = Math.max(1, Math.round(h * dpr));
  const ctx = c.getContext('2d');
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
}
function minPps() { return W / total(); }
function clampView() {
  pps = Math.max(minPps(), Math.min(320, pps));
  const maxStart = Math.max(0, total() - W / pps);
  viewStart = Math.max(0, Math.min(maxStart, viewStart));
}
function ensureVisible(t) {
  const span = W / pps;
  if (t < viewStart || t > viewStart + span) {
    viewStart = t - span * 0.25;
    clampView();
  }
}
function followPlayhead(t) {
  const span = W / pps;
  if (span >= total() - 0.1) return;
  const x = (t - viewStart) * pps;
  if (x > W * 0.72 || x < W * 0.08) {
    viewStart = t - span * 0.28;
    clampView();
  }
}
function zoomBy(factor, anchorPx = W * 0.4) {
  userZoomed = true;
  const tAt = viewStart + anchorPx / pps;
  pps *= factor;
  clampView();
  viewStart = tAt - anchorPx / pps;
  clampView();
  drawAll();
}

function layout() {
  if (!V) return;
  const mw = $('mapWrap'), or = ovCv.getBoundingClientRect();
  W = Math.max(200, mw.clientWidth);
  H = Math.max(ROW_H, rows().length * ROW_H);
  OV_W = Math.max(200, or.width); OV_H = or.height || 46;
  mpCv.style.width = `${W}px`; mpCv.style.height = `${H}px`;
  ruCv.style.width = `${W}px`;
  fitCanvas(mpCv, W, H);
  fitCanvas(ruCv, W, 78);
  fitCanvas(ovCv, OV_W, OV_H);
  // 默认一屏完整展示整首歌（含全部段落与副歌），不再裁切后半段
  if (!pps || !userZoomed) pps = minPps();
  clampView();
  if (!$('drawer').hidden) {
    const dr = dtCv.getBoundingClientRect();
    fitCanvas(dtCv, Math.max(200, dr.width), dr.height || 156);
  }
  drawAll();
}
new ResizeObserver(layout).observe($('arr'));
new ResizeObserver(layout).observe($('stage'));

const X = t => (t - viewStart) * pps;
const T = x => viewStart + x / pps;

// ── 绘制：1. 全曲缩略 + 响度曲线 ──
function drawOverview() {
  const g = ovG, tot = total(), sx = t => t / tot * OV_W;
  g.clearRect(0, 0, OV_W, OV_H);
  const secs = sections(), louds = R?.每段响 ?? [];
  secs.forEach((s, i) => {
    const a = sx(barT(s.从)), z = sx(barT(s.从 + s.小节));
    g.fillStyle = i % 2 ? '#eef2f3' : '#f7f9f9';
    g.fillRect(a, 0, z - a, OV_H);
    const lufs = louds[i]?.[1];
    if (lufs != null && Number.isFinite(lufs)) {
      const h = Math.max(4, Math.min(OV_H - 18, (lufs + 32) / 24 * (OV_H - 18)));
      g.fillStyle = '#8fa4b088';
      g.fillRect(a + 1, OV_H - h, Math.max(1, z - a - 2), h);
    }
    g.strokeStyle = '#d3dbde'; g.beginPath(); g.moveTo(a + .5, 0); g.lineTo(a + .5, OV_H); g.stroke();
    if (z - a > 28) {
      g.font = '600 11px "Microsoft YaHei UI", sans-serif'; g.fillStyle = INK2; g.textBaseline = 'top';
      g.save(); g.beginPath(); g.rect(a + 2, 0, z - a - 4, 16); g.clip(); g.fillText(s.名, a + 4, 3); g.restore();
    }
  });
  if (loopRange) {
    g.fillStyle = 'rgba(20,143,139,.22)';
    g.fillRect(sx(loopRange.a), 0, Math.max(2, sx(loopRange.z) - sx(loopRange.a)), OV_H);
  }
  // 当前视口框
  const va = sx(viewStart), vz = sx(Math.min(tot, viewStart + W / pps));
  g.fillStyle = 'rgba(36,81,166,.12)'; g.fillRect(va, 0, Math.max(4, vz - va), OV_H);
  g.strokeStyle = BLUE; g.lineWidth = 1.5; g.strokeRect(va + .75, .75, Math.max(4, vz - va) - 1.5, OV_H - 1.5); g.lineWidth = 1;
  // 播放线
  if (onSong()) {
    const px = sx(curTime());
    g.fillStyle = RED; g.fillRect(px - 1, 0, 2, OV_H);
  }
}

// ── 绘制：2. 顶部标尺（段落、和弦条、小节号、点缀/留言/对点）──
function drawRuler() {
  const g = ruG, secs = sections(), nb = barsAll(), barW = V.小节秒 * pps;
  g.clearRect(0, 0, W, 78);
  // Row 1 (0..24): 段落块（点击循环该段）
  secs.forEach((s, i) => {
    const a = X(barT(s.从)), z = X(barT(s.从 + s.小节));
    if (z < 0 || a > W) return;
    const isLoop = loopRange && Math.abs(loopRange.a - barT(s.从)) < 0.02 && Math.abs(loopRange.z - barT(s.从 + s.小节)) < 0.02;
    g.fillStyle = isLoop ? '#d8f1ef' : (i % 2 ? '#eef1f2' : '#f7f9fa');
    g.fillRect(a, 0, z - a, 24);
    if (isLoop) { g.fillStyle = TEAL; g.fillRect(a, 0, z - a, 3); }
    g.strokeStyle = '#cfd6da'; g.beginPath(); g.moveTo(Math.round(a) + .5, 0); g.lineTo(Math.round(a) + .5, 78); g.stroke();
    const lufs = R?.每段响?.[i]?.[1];
    const lbl = `${isLoop ? '↻ ' : ''}${s.名}${lufs != null ? ` (${lufs})` : ''}`;
    g.font = '600 12px "Microsoft YaHei UI", sans-serif'; g.fillStyle = isLoop ? '#0d6864' : INK; g.textBaseline = 'middle';
    g.save(); g.beginPath(); g.rect(Math.max(0, a) + 4, 0, Math.max(0, z - Math.max(0, a) - 6), 24); g.clip();
    g.fillText(lbl, Math.max(0, a) + 6, 13); g.restore();
  });
  g.strokeStyle = LINE; g.beginPath(); g.moveTo(0, 24.5); g.lineTo(W, 24.5); g.stroke();

  // Row 2 (24..44): 和弦进行条
  g.font = '600 11.5px "Segoe UI", sans-serif'; g.textBaseline = 'middle';
  for (const c of V.和弦条 ?? []) {
    const a = X(barT(c.小节)), z = X(barT(c.小节 + 1));
    if (z < 0 || a > W) continue;
    g.fillStyle = '#4f6d7a';
    if (z - a > 22) {
      g.save(); g.beginPath(); g.rect(a + 2, 25, z - a - 4, 18); g.clip();
      g.fillText(c.和弦, a + 5, 34); g.restore();
    }
  }
  g.strokeStyle = LINE; g.beginPath(); g.moveTo(0, 44.5); g.lineTo(W, 44.5); g.stroke();

  // Row 3 (44..61): 小节号 & 拍刻度
  const every = barW > 32 ? 1 : barW > 14 ? 2 : barW > 7 ? 4 : 8;
  g.font = '11px "Segoe UI", sans-serif'; g.fillStyle = INK3; g.textBaseline = 'middle';
  for (let b = 0; b < nb; b++) {
    const bx = X(barT(b));
    if (bx + barW < 0 || bx > W) continue;
    if (b % every === 0) g.fillText(b + 1, bx + 4, 53);
    if (barW > 48) {
      for (let k = 1; k < V.每小节拍; k++) {
        const kx = Math.round(X(barT(b) + k * V.小节秒 / V.每小节拍)) + .5;
        g.strokeStyle = '#dde3e6'; g.beginPath(); g.moveTo(kx, 55); g.lineTo(kx, 61); g.stroke();
      }
    }
  }
  g.strokeStyle = LINE; g.beginPath(); g.moveTo(0, 61.5); g.lineTo(W, 61.5); g.stroke();

  // Row 4 (61..78): 对点、点缀、留言、循环/框选条
  if (loopRange) {
    g.fillStyle = 'rgba(20,143,139,.25)';
    g.fillRect(X(loopRange.a), 62, Math.max(2, X(loopRange.z) - X(loopRange.a)), 16);
  }
  if (selRange) {
    g.fillStyle = 'rgba(36,81,166,.22)';
    g.fillRect(X(selRange.a), 62, Math.max(2, X(selRange.z) - X(selRange.a)), 16);
  }
  const pts = R?.对点?.length ? R.对点 : V.对点.filter(p => p.轻重 === '重' || p.轻重 === '中');
  for (const p of pts) {
    const x = X(p.秒); if (x < -8 || x > W + 8) continue;
    const r = p.轻重 === '重' ? 5.5 : 4;
    g.fillStyle = p.结果 && p.结果 !== '好' ? AMBER : INK;
    g.beginPath(); g.moveTo(x - r, 64); g.lineTo(x + r, 64); g.lineTo(x, 64 + r * 1.6); g.fill();
  }
  for (const [t] of R?.点缀 ?? []) {
    const x = X(t); if (x < -6 || x > W + 6) continue;
    g.fillStyle = '#d46a20'; g.beginPath(); g.moveTo(x, 66); g.lineTo(x + 3.5, 70); g.lineTo(x, 74); g.lineTo(x - 3.5, 70); g.fill();
  }
  for (const m of V.留言) {
    const x = X(m.秒);
    g.fillStyle = BLUE;
    if (m.止秒) g.fillRect(x, 65, Math.max(4, X(m.止秒) - x), 10);
    g.beginPath(); g.arc(x, 70, 4.5, 0, 7); g.fill();
  }
  if (onSong()) {
    const px = Math.round(X(curTime())) + .5;
    if (px >= 0 && px <= W) {
      g.strokeStyle = RED; g.lineWidth = 2; g.beginPath(); g.moveTo(px, 0); g.lineTo(px, 78); g.stroke(); g.lineWidth = 1;
      // Tactile Playhead Shield Handle on Ruler
      g.fillStyle = RED;
      g.beginPath(); g.roundRect(px - 6, 0, 12, 13, [2, 2, 5, 5]); g.fill();
    }
  }
  if (scrubGhostT != null) {
    const gx = Math.round(X(scrubGhostT)) + .5;
    if (gx >= 0 && gx <= W) {
      g.strokeStyle = 'rgba(15,23,42,0.28)'; g.setLineDash([3, 3]); g.beginPath(); g.moveTo(gx, 0); g.lineTo(gx, 78); g.stroke(); g.setLineDash([]);
      const [gb, gk] = where(scrubGhostT);
      const tag = `${gb}.${gk}`;
      g.font = '600 10.5px "Segoe UI", sans-serif';
      const tw = g.measureText(tag).width + 10;
      const bx = Math.max(2, Math.min(W - tw - 2, gx - tw / 2));
      g.fillStyle = 'rgba(15,23,42,0.88)'; g.beginPath(); g.roundRect(bx, 44, tw, 17, 4); g.fill();
      g.fillStyle = '#fff'; g.textBaseline = 'middle'; g.fillText(tag, bx + 5, 52.5);
    }
  }
}

// ── 绘制：3. 主编曲表画布 ──
function drawMap() {
  const g = mpG, secs = sections(), nb = barsAll(), rs = rows(), barW = V.小节秒 * pps;
  g.clearRect(0, 0, W, H);
  // 段落交替底色
  secs.forEach((s, j) => {
    const a = X(barT(s.从)), z = X(barT(s.从 + s.小节));
    if (z < 0 || a > W) return;
    if (j % 2) { g.fillStyle = '#f8fafa'; g.fillRect(a, 0, z - a, rs.length * ROW_H); }
  });
  // 网格线
  for (let b = 0; b <= nb; b++) {
    const x = Math.round(X(barT(b))) + .5;
    if (x < -2 || x > W + 2) continue;
    const edge = secs.some(s => s.从 === b) || b === nb;
    g.strokeStyle = edge ? '#c2cacf' : '#eef1f2';
    g.beginPath(); g.moveTo(x, 0); g.lineTo(x, rs.length * ROW_H); g.stroke();
    if (barW > 75 && b < nb) {
      g.strokeStyle = '#f4f6f7';
      for (let k = 1; k < V.每小节拍; k++) {
        const kx = Math.round(X(barT(b) + k * V.小节秒 / V.每小节拍)) + .5;
        g.beginPath(); g.moveTo(kx, 0); g.lineTo(kx, rs.length * ROW_H); g.stroke();
      }
    }
  }
  // 每一行
  rs.forEach((L, i) => {
    const y0 = i * ROW_H, col = roleColor(L), ev = R?.事件?.[L.名] ?? [];
    const dim = (soloed.size && !soloed.has(L.名)) || muted.has(L.名) || (partPick.size && !partsOf(L.名).some(p => partPick.has(p.名)));
    g.save();
    g.globalAlpha = dim ? 0.25 : 1;

    if (L.fx) {
      const ins = V.点缀.乐器;
      g.fillStyle = col.bg; g.fillRect(0, y0 + 4, W, ROW_H - 8);
      for (const [t, nm] of R?.点缀 ?? []) {
        const x = X(t); if (x < -6 || x > W + 6) continue;
        const y = y0 + 10 + (ins.indexOf(nm) + .5) / ins.length * (ROW_H - 20);
        g.fillStyle = partPick.size && !partPick.has(`点缀·${nm}`) && !partPick.has('点缀') ? INK3 : col.main;
        g.beginPath(); g.moveTo(x, y - 4.5); g.lineTo(x + 4.5, y); g.lineTo(x, y + 4.5); g.lineTo(x - 4.5, y); g.fill();
      }
      g.restore();
      g.strokeStyle = LINE; g.beginPath(); g.moveTo(0, y0 + ROW_H - .5); g.lineTo(W, y0 + ROW_H - .5); g.stroke();
      return;
    }

    secs.forEach(s => {
      const a = X(barT(s.从)) + 2, z = X(barT(s.从 + s.小节)) - 2;
      if (z < 0 || a > W) return;
      const on = s.用[L.名] != null;
      const isHov = hover && hover.层 === L.名 && hover.from === s.从;
      const isInsp = inspectCell && inspectCell.层 === L.名 && inspectCell.from === s.从;
      if (on) {
        g.fillStyle = col.bg;
        g.beginPath(); g.roundRect(a, y0 + 4, Math.max(2, z - a), ROW_H - 8, 5); g.fill();
        g.strokeStyle = isInsp ? col.main : col.border;
        g.lineWidth = isInsp ? 2 : 1;
        g.stroke(); g.lineWidth = 1;
      } else {
        g.setLineDash([4, 3]); g.strokeStyle = '#d3dade';
        g.strokeRect(a + .5, y0 + 4.5, Math.max(2, z - a) - 1, ROW_H - 9);
        g.setLineDash([]);
      }
      if (isHov) {
        g.strokeStyle = BLUE; g.lineWidth = 1.5; g.strokeRect(a + 1, y0 + 5, Math.max(2, z - a) - 2, ROW_H - 10); g.lineWidth = 1;
        // 右上角显示清晰的“关”或“＋开”按钮，避免误触开关
        const bw = on ? 26 : 36, bx = Math.min(W - bw - 4, z - bw - 4), by = y0 + 7;
        if (bx >= a + 2) {
          g.fillStyle = on ? '#1b2226cc' : BLUE;
          g.beginPath(); g.roundRect(bx, by, bw, 18, 4); g.fill();
          g.font = '600 11px "Microsoft YaHei UI", sans-serif'; g.fillStyle = '#fff'; g.textAlign = 'center'; g.textBaseline = 'middle';
          g.fillText(on ? '关' : '＋开', bx + bw / 2, by + 9.5); g.textAlign = 'left';
        }
      }
      if (on && z - a > 28) {
        g.font = '600 10.5px "Segoe UI", sans-serif'; g.fillStyle = col.main; g.textBaseline = 'top';
        g.fillText(String(s.用[L.名]), Math.max(2, a) + 5, y0 + 6);
      }
    });

    // 音符 / 鼓点
    if (ev.length) {
      const lanes = L.道?.length, ps = ev.map(e => e[1]), lo = Math.min(...ps), hi = Math.max(...ps);
      const yOf = m => lanes ? y0 + 10 + (m + .5) / lanes * (ROW_H - 20) : y0 + ROW_H - 10 - (hi > lo ? (m - lo) / (hi - lo) : .5) * (ROW_H - 22);
      g.fillStyle = col.main;
      for (const [t, m, d, v] of ev) {
        const x = X(t), nw = lanes ? Math.max(2.5, Math.min(6, pps * 0.08)) : Math.max(2.5, d * pps - 1);
        if (x + nw < 0 || x > W) continue;
        g.globalAlpha = (dim ? 0.25 : 1) * (0.4 + 0.6 * Math.min(1, v));
        g.fillRect(x, yOf(m) - 1.8, nw, 3.6);
      }
    }
    g.restore();
    g.strokeStyle = LINE; g.beginPath(); g.moveTo(0, y0 + ROW_H - .5); g.lineTo(W, y0 + ROW_H - .5); g.stroke();
  });

  // 停一口
  for (const [a, z, keep] of R?.停 ?? []) {
    const xa = X(a), xz = X(z); if (xz < 0 || xa > W) continue;
    rs.forEach((L, i) => {
      if (keep.includes(L.名)) return;
      g.fillStyle = 'rgba(200,50,31,.16)'; g.fillRect(xa, i * ROW_H + 4, Math.max(3, xz - xa), ROW_H - 8);
    });
  }
  // 留言标线与区间高亮
  for (const m of V.留言) {
    const x = X(m.秒);
    const li = m.层 ? rs.findIndex(r => r.名 === m.层) : -1;
    const ry = li >= 0 ? li * ROW_H : 0, rh = li >= 0 ? ROW_H : rs.length * ROW_H;
    if (m.止秒) {
      g.fillStyle = 'rgba(36,81,166,.12)'; g.fillRect(x, ry, Math.max(4, X(m.止秒) - x), rh);
    }
    g.fillStyle = BLUE; g.fillRect(x - .75, ry, 1.5, rh);
  }
  // Shift 框选高亮
  if (selRange) {
    const li = selRange.layer ? rs.findIndex(r => r.名 === selRange.layer) : -1;
    const ry = li >= 0 ? li * ROW_H : 0, rh = li >= 0 ? ROW_H : rs.length * ROW_H;
    g.fillStyle = 'rgba(36,81,166,.16)'; g.fillRect(X(selRange.a), ry, Math.max(2, X(selRange.z) - X(selRange.a)), rh);
    g.strokeStyle = BLUE; g.strokeRect(X(selRange.a) + .5, ry + .5, Math.max(2, X(selRange.z) - X(selRange.a)) - 1, rh - 1);
  }
  // 播放线
  if (onSong()) {
    const px = Math.round(X(curTime())) + .5;
    if (px >= 0 && px <= W) { g.strokeStyle = RED; g.lineWidth = 2; g.beginPath(); g.moveTo(px, 0); g.lineTo(px, rs.length * ROW_H); g.stroke(); g.lineWidth = 1; }
  }
}

// ── 绘制：4. 局部放大镜（钢琴窗 / 鼓机步进网格）──
function drawDetail() {
  if ($('drawer').hidden || !inspectCell || !V) return;
  const g = dtG, w = dtCv.clientWidth, h = dtCv.clientHeight;
  g.clearRect(0, 0, w, h);
  const L = rows().find(r => r.名 === inspectCell.层); if (!L) return;
  const col = roleColor(L), t0 = barT(inspectCell.from), dur = inspectCell.小节 * V.小节秒, t1 = t0 + dur;
  const LEFT = 62, TOP = 18, pw = w - LEFT - 8, ph = h - TOP - 6;
  const dx = t => LEFT + (t - t0) / dur * pw;
  const ev = (R?.事件?.[L.名] ?? []).filter(e => e[0] >= t0 - 0.01 && e[0] < t1 - 0.01);
  const steps = inspectCell.小节 * V.每小节拍 * (V.每拍格 || 4);

  // 步进网格线
  for (let s = 0; s <= steps; s++) {
    const x = Math.round(LEFT + s / steps * pw) + .5;
    const isBar = s % (V.每小节拍 * (V.每拍格 || 4)) === 0;
    const isBeat = s % (V.每拍格 || 4) === 0;
    g.strokeStyle = isBar ? '#b8c2c7' : isBeat ? '#dce2e5' : '#f0f3f4';
    g.beginPath(); g.moveTo(x, TOP); g.lineTo(x, h - 6); g.stroke();
    if (isBar && s < steps) {
      g.font = '600 11px "Segoe UI", sans-serif'; g.fillStyle = INK2; g.textBaseline = 'top';
      g.fillText(`第 ${inspectCell.from + 1 + Math.floor(s / (V.每小节拍 * (V.每拍格 || 4)))} 小节`, x + 4, 2);
    }
  }

  if (L.道?.length) {
    const lanes = L.道, lh = ph / lanes.length;
    lanes.forEach((nm, i) => {
      const y = TOP + i * lh;
      if (i % 2) { g.fillStyle = '#f3f6f7'; g.fillRect(LEFT, y, pw, lh); }
      g.font = '600 11.5px "Microsoft YaHei UI", sans-serif'; g.fillStyle = INK2; g.textBaseline = 'middle';
      g.fillText(nm, 6, y + lh / 2);
      g.strokeStyle = LINE; g.beginPath(); g.moveTo(0, y + lh - .5); g.lineTo(w, y + lh - .5); g.stroke();
    });
    for (const [t, m, d, v] of ev) {
      const x = dx(t), y = TOP + m * lh + 3, bw = Math.max(6, (V.小节秒 / (V.每小节拍 * (V.每拍格 || 4))) / dur * pw - 2);
      g.fillStyle = col.main; g.globalAlpha = 0.4 + 0.6 * Math.min(1, v);
      g.beginPath(); g.roundRect(x, y, bw, Math.max(6, lh - 6), 3); g.fill();
    }
    g.globalAlpha = 1;
  } else if (ev.length) {
    const ps = ev.map(e => e[1]), lo = Math.min(...ps) - 1, hi = Math.max(...ps) + 1, span = Math.max(4, hi - lo + 1), lh = ph / span;
    for (let m = lo; m <= hi; m++) {
      const y = TOP + (hi - m) * lh;
      if ([1, 3, 6, 8, 10].includes(((m % 12) + 12) % 12)) { g.fillStyle = '#f2f5f6'; g.fillRect(LEFT, y, pw, lh); }
      if (lh >= 10 || m % 3 === 0) {
        g.font = '10.5px "Segoe UI", sans-serif'; g.fillStyle = INK3; g.textBaseline = 'middle';
        g.fillText(midiName(m), 8, y + lh / 2);
      }
    }
    for (const [t, m, d, v] of ev) {
      const x = dx(t), nw = Math.max(4, d / dur * pw - 1), y = TOP + (hi - m) * lh + 1;
      g.fillStyle = col.main; g.globalAlpha = 0.45 + 0.55 * Math.min(1, v);
      g.beginPath(); g.roundRect(x, y, nw, Math.max(5, lh - 2), 2.5); g.fill();
    }
    g.globalAlpha = 1;
  } else {
    g.font = '13px "Microsoft YaHei UI", sans-serif'; g.fillStyle = INK3; g.fillText('这一格里还没有音符事件（可能正在出声或已关闭）', LEFT + 16, TOP + ph / 2);
  }
  const ct = curTime();
  if (onSong() && ct >= t0 && ct <= t1) {
    const px = Math.round(dx(ct)) + .5;
    g.strokeStyle = RED; g.lineWidth = 2; g.beginPath(); g.moveTo(px, TOP); g.lineTo(px, h - 6); g.stroke(); g.lineWidth = 1;
  }
}

function updateHScroll() {
  const track = $('hscroll'), thumb = $('hthumb');
  if (!track || !thumb || !V) return;
  const tw = track.clientWidth, tot = total(), span = Math.min(tot, W / pps);
  const ratio = span / tot;
  const bw = Math.max(28, Math.round(tw * ratio));
  const maxLeft = Math.max(0, tw - bw);
  const maxStart = Math.max(0.0001, tot - span);
  const left = tot <= span + 0.01 ? 0 : Math.round((viewStart / maxStart) * maxLeft);
  thumb.style.width = `${bw}px`;
  thumb.style.left = `${left}px`;
  thumb.style.opacity = tot <= span + 0.05 ? '0.45' : '1';
}

function panView(newStart) {
  viewStart = newStart;
  clampView();
  if (playing && followOn) setFollow(false);
  drawAll();
}

function drawAll() {
  if (!V) return;
  drawOverview(); drawRuler(); drawMap(); drawDetail(); updateHScroll();
  if (onSong()) {
    const ct = curTime(), [b, k] = where(ct);
    $('bar').textContent = b; $('beat').textContent = k;
    if (!noteRange) $('at').textContent = `第 ${b} 小节第 ${k} 拍`;
    for (const btn of $('syncList').children) btn.classList.toggle('now', Math.abs(+btn.dataset.sec - ct) < 0.35);
  }
}

// ── 循环管理 ──
function setLoop(range) {
  loopRange = range;
  $('loopbadge').hidden = $('clearLoop').hidden = !range;
  if (range) $('loopbadge').textContent = `循环：${range.label}`;
  drawAll();
}
$('clearLoop').onclick = () => setLoop(null);

// ── 底部左右滑动视窗滑块（只移动视野，绝不改播放位置）──
$('hscroll').onpointerdown = e => {
  const track = $('hscroll'), thumb = $('hthumb'), tr = track.getBoundingClientRect();
  const tw = track.clientWidth, bw = thumb.offsetWidth, maxLeft = Math.max(1, tw - bw);
  const tot = total(), span = Math.min(tot, W / pps), maxStart = Math.max(0, tot - span);
  if (maxStart <= 0.01) return;
  track.setPointerCapture(e.pointerId);
  const onThumb = e.target === thumb;
  const grabOffset = onThumb ? (e.clientX - thumb.getBoundingClientRect().left) : bw / 2;
  const move = ev => {
    const lx = Math.max(0, Math.min(maxLeft, ev.clientX - tr.left - grabOffset));
    panView((lx / maxLeft) * maxStart);
  };
  move(e);
  track.onpointermove = move;
  track.onpointerup = track.onpointercancel = () => { track.onpointermove = track.onpointerup = track.onpointercancel = null; };
};
$('jumpPlay').onclick = () => {
  setFollow(true);
  const t = curTime();
  viewStart = t - (W / pps) * 0.3;
  clampView(); drawAll();
};

// ── 缩略图交互：全域点按或拖动＝直接丝滑挪播放线（按住 Alt 才只挪蓝框视窗）──
let scrubGhostT = null;
ovCv.onpointerdown = e => {
  ovCv.setPointerCapture(e.pointerId);
  const r = ovCv.getBoundingClientRect(), tot = total(), span = W / pps;
  if (e.altKey && span < tot - 0.1) {
    const startView = viewStart, startX = e.clientX;
    ovCv.onpointermove = ev => {
      const dt = (ev.clientX - startX) / OV_W * tot;
      panView(startView + dt);
    };
  } else {
    const go = ev => {
      const t = Math.max(0, Math.min(tot, (ev.clientX - r.left) / OV_W * tot));
      if (t < viewStart || t > viewStart + span) { viewStart = t - span * 0.35; clampView(); }
      seek(t, false);
    };
    go(e);
    ovCv.onpointermove = go;
  }
  ovCv.onpointerup = ovCv.onpointercancel = () => { ovCv.onpointermove = ovCv.onpointerup = ovCv.onpointercancel = null; };
};
const wheelDelta = e => (Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY);
ovCv.onmousemove = e => {
  if (e.buttons || !V) return;
  ovCv.style.cursor = e.altKey ? 'grab' : 'ew-resize';
};
ovCv.onwheel = e => {
  if (e.shiftKey) {
    e.preventDefault();
    panView(viewStart + wheelDelta(e) / pps);
  } else if (e.ctrlKey) {
    e.preventDefault();
    zoomBy(Math.exp(-e.deltaY / 500), e.clientX - ovCv.getBoundingClientRect().left);
  }
};

// ── 标尺交互：全域按住左右拖动＝实时丝滑拖播放线；双击段落名＝循环该段 ──
ruCv.onpointerdown = e => {
  if (e.button !== 0) return;
  ruCv.setPointerCapture(e.pointerId);
  const r = ruCv.getBoundingClientRect();
  const go = ev => seek(Math.max(0, Math.min(total(), T(ev.clientX - r.left))), false);
  go(e);
  ruCv.onpointermove = go;
  ruCv.onpointerup = ruCv.onpointercancel = () => { ruCv.onpointermove = ruCv.onpointerup = ruCv.onpointercancel = null; };
};
ruCv.ondblclick = e => {
  const r = ruCv.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top, t = T(x);
  if (y < 28) {
    const b = Math.floor((t - V.开头空) / V.小节秒), s = sections().find(s => b >= s.从 && b < s.从 + s.小节);
    if (!s) return;
    const a = barT(s.从), z = barT(s.从 + s.小节);
    if (loopRange && Math.abs(loopRange.a - a) < 0.02 && Math.abs(loopRange.z - z) < 0.02) setLoop(null);
    else { setLoop({ a, z, label: `${s.名} (${s.从 + 1}–${s.从 + s.小节}小节)` }); seek(a, playing); }
  }
};
ruCv.onmousemove = e => {
  if (!V) return;
  const r = ruCv.getBoundingClientRect();
  scrubGhostT = Math.max(0, Math.min(total(), T(e.clientX - r.left)));
  drawRuler();
};
ruCv.onmouseleave = () => { scrubGhostT = null; drawRuler(); };
ruCv.onwheel = e => {
  e.preventDefault();
  if (e.shiftKey) {
    panView(viewStart + wheelDelta(e) / pps);
  } else {
    zoomBy(Math.exp(-e.deltaY / 500), e.clientX - ruCv.getBoundingClientRect().left);
  }
};

// ── 主画布交互：Ctrl+滚轮缩放、Shift+滚轮横移、普通滚轮上下滚轨、点角标开关、点格子挪线、双击放大镜 ──
function cellAt(e) {
  const r = mpCv.getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top, t = T(x);
  const i = Math.floor(y / ROW_H), L = rows()[i];
  const b = Math.floor((t - V.开头空) / V.小节秒), s = sections().find(s => b >= s.从 && b < s.从 + s.小节);
  if (!L || !s) return null;
  const a = X(barT(s.从)) + 2, z = X(barT(s.从 + s.小节)) - 2, y0 = i * ROW_H, on = s.用[L.名] != null;
  const bw = on ? 26 : 36, bx = Math.min(W - bw - 4, z - bw - 4), by = y0 + 7;
  const onToggle = !L.fx && bx >= a + 2 && x >= bx - 2 && x <= bx + bw + 2 && y >= by - 2 && y <= by + 20;
  return { 层: L.名, L, 段: s.i, s, from: s.从, t, onToggle };
}

mpCv.onwheel = e => {
  if (e.ctrlKey) {
    e.preventDefault();
    zoomBy(Math.exp(-e.deltaY / 500), e.clientX - mpCv.getBoundingClientRect().left);
  } else if (e.shiftKey) {
    e.preventDefault();
    panView(viewStart + wheelDelta(e) / pps);
  }
  // 普通滚轮：不拦截，交给 #mapWrap 自然上下滚动轨道
};

mpCv.onpointerdown = e => {
  const r = mpCv.getBoundingClientRect(), sx = e.clientX - r.left, sy = e.clientY - r.top;
  const startT = T(sx), startView = viewStart;
  const hitRow = rows()[Math.floor(sy / ROW_H)];
  let moved = false;

  if (e.shiftKey) {
    mpCv.setPointerCapture(e.pointerId);
    selRange = { a: startT, z: startT, layer: hitRow && !hitRow.fx ? hitRow.名 : '' };
    mpCv.onpointermove = ev => {
      moved = true;
      const nt = Math.max(0, Math.min(total(), T(ev.clientX - r.left)));
      selRange = { a: Math.min(startT, nt), z: Math.max(startT, nt), layer: selRange.layer };
      drawAll();
    };
    mpCv.onpointerup = mpCv.onpointercancel = () => {
      mpCv.onpointermove = mpCv.onpointerup = mpCv.onpointercancel = null;
      if (selRange && selRange.z - selRange.a > 0.25) {
        const [b1, k1] = where(selRange.a), [b2, k2] = where(selRange.z);
        setLoop({ a: selRange.a, z: selRange.z, label: `${b1}.${k1}–${b2}.${k2}` });
        setNoteRange(`${b1}.${k1}`, `${b2}.${k2}`, selRange.layer);
        say(`已框选 ${b1}.${k1}–${b2}.${k2}（已开启区间循环，可直接写留言）`);
      }
      selRange = null; drawAll();
    };
    return;
  }

  // Alt+拖动＝横向平移视窗；普通点按或拖动＝立即零延迟丝滑拖播放线！
  if (e.altKey) {
    mpCv.setPointerCapture(e.pointerId);
    mpCv.onpointermove = ev => {
      const dx = ev.clientX - e.clientX;
      if (Math.abs(dx) > 3) moved = true;
      if (moved) panView(startView - dx / pps);
    };
    mpCv.onpointerup = mpCv.onpointercancel = () => { mpCv.onpointermove = mpCv.onpointerup = mpCv.onpointercancel = null; };
    return;
  }

  const downCell = cellAt(e);
  if (downCell?.onToggle) {
    mpCv.setPointerCapture(e.pointerId);
    mpCv.onpointerup = mpCv.onpointercancel = async () => {
      mpCv.onpointerup = mpCv.onpointercancel = null;
      const sec = downCell.段 == null ? V.循环 : V.段[downCell.段], was = sec.用[downCell.层];
      if (was != null) delete sec.用[downCell.层]; else sec.用[downCell.层] = '…';
      drawAll();
      try { await send('toggle', 'PUT', { 层: downCell.层, 段: downCell.段 }); say(`已${was != null ? '关闭' : '打开'}【${downCell.s.名}】的「${downCell.层}」`); }
      catch (err) { if (was != null) sec.用[downCell.层] = was; else delete sec.用[downCell.层]; drawAll(); say(err.message); }
    };
    return;
  }

  // 直接拖动红线（零 220ms 延迟！）
  mpCv.setPointerCapture(e.pointerId);
  const goScrub = ev => seek(Math.max(0, Math.min(total(), T(ev.clientX - r.left))), false);
  goScrub(e);
  mpCv.onpointermove = ev => {
    if (Math.abs(ev.clientX - e.clientX) > 3) moved = true;
    goScrub(ev);
  };
  mpCv.onpointerup = mpCv.onpointercancel = () => {
    mpCv.onpointermove = mpCv.onpointerup = mpCv.onpointercancel = null;
  };
};
mpCv.ondblclick = e => {
  const c = cellAt(e);
  if (c && !c.L.fx && !c.onToggle) openDrawer(c);
};

mpCv.onmousemove = e => {
  if (e.buttons || !V) return;
  const r = mpCv.getBoundingClientRect();
  scrubGhostT = Math.max(0, Math.min(total(), T(e.clientX - r.left)));
  const c = cellAt(e), was = hover;
  hover = c && !c.L.fx ? { 层: c.层, from: c.from } : null;
  say(c?.L?.fx ? c.L.说 : c?.onToggle ? `点击开关【${c.s.名}】· ${c.层}` : '');
  drawRuler();
  if (JSON.stringify(was) !== JSON.stringify(hover)) drawMap();
};
mpCv.onmouseleave = () => { hover = null; scrubGhostT = null; say(''); drawRuler(); drawMap(); };

// ── 局部放大镜控制 ──
function openDrawer(c) {
  inspectCell = { 层: c.层, 段: c.段, from: c.from, 小节: c.s.小节, 名: c.s.名, pat: c.s.用[c.层] };
  $('drawer').hidden = false;
  $('drawerTitle').textContent = `放大镜：【${c.s.名}】· ${c.层}`;
  $('drawerInfo').textContent = `第 ${c.from + 1}–${c.from + c.s.小节} 小节 · ${c.L.乐器}${inspectCell.pat ? ` · 型 ${inspectCell.pat}` : '（已关）'}`;
  layout();
}
$('drawerClose').onclick = () => { $('drawer').hidden = true; inspectCell = null; layout(); };
$('drawerLoop').onclick = () => {
  if (!inspectCell) return;
  const a = barT(inspectCell.from), z = barT(inspectCell.from + inspectCell.小节);
  setLoop({ a, z, label: `${inspectCell.名} (${inspectCell.from + 1}–${inspectCell.from + inspectCell.小节}小节)` });
  seek(a, true);
};
$('drawerNote').onclick = () => {
  if (!inspectCell) return;
  setNoteRange(`${inspectCell.from + 1}.1`, `${inspectCell.from + inspectCell.小节 + 1}.1`, inspectCell.层);
  $('words').focus();
};

// ── 缩放按钮与快捷键 ──
$('zIn').onclick = () => zoomBy(1.45);
$('zOut').onclick = () => zoomBy(1 / 1.45);
$('zFit').onclick = () => { userZoomed = false; pps = minPps(); viewStart = 0; drawAll(); };
$('play').innerHTML = ICON.play;
$('play').onclick = () => playing ? stopAudio(true) : startAudio(pausedAt);
$('bpmInput').onkeydown = e => { if (e.key === 'Enter') { e.preventDefault(); $('bpmInput').blur(); } };
$('bpmInput').onchange = async () => {
  if (!V) return;
  const val = Math.round(Number($('bpmInput').value) * 10) / 10;
  if (!Number.isFinite(val) || val < 20 || val > 320) {
    $('bpmInput').value = String(V.速度);
    return say('BPM 速度需在 20 到 320 之间');
  }
  if (Math.abs(val - V.速度) < 0.05) return;
  try {
    await send('tempo', 'PUT', { 速度: val });
    say(`速度已改为 ${val} BPM，后台重渲中…`);
    await refresh();
  } catch (e) {
    $('bpmInput').value = String(V.速度);
    say(e.message);
  }
};
$('sendJsonCut').onclick = async () => {
  const btn = $('sendJsonCut');
  btn.blur();
  btn.disabled = true;
  try {
    const r = await send('send_jsoncut', 'POST');
    say(r?.说 || (r?.好 ? '已送到 JsonCut' : '未连接到 JsonCut'));
  } catch (e) {
    say(e.message);
  } finally {
    btn.disabled = false;
  }
};
addEventListener('pointerdown', e => {
  const pop = $('drumInstPop');
  if (pop && !pop.hidden && !pop.contains(e.target) && !e.target.closest?.('.inst-btn')) pop.hidden = true;
});
addEventListener('keydown', e => {
  const tag = e.target?.tagName;
  if (/SELECT|TEXTAREA/.test(tag) || (tag === 'INPUT' && e.target.type !== 'range')) return;
  if (e.code === 'Space') { e.preventDefault(); playing ? stopAudio(true) : startAudio(pausedAt); return; }
  if (e.key === 'Escape') {
    if (!$('drawer').hidden) $('drawerClose').click();
    if ($('drumInstPop') && !$('drumInstPop').hidden) $('drumInstPop').hidden = true;
    return;
  }
  if (tag === 'INPUT') return;
  const dir = { ArrowLeft: -1, ArrowRight: 1 }[e.key];
  if (dir && V) {
    e.preventDefault();
    const nb = barsAll();
    if (nb > 0) {
      const t = curTime();
      const i = Math.max(0, Math.min(nb - 1, Math.floor((t - V.开头空 + 0.02) / V.小节秒)));
      const k = dir > 0 ? Math.min(nb - 1, i + 1) : (t - barT(i) > 0.4 ? i : Math.max(0, i - 1));
      seek(barT(k), false);
    }
  }
});

keysHelp([
  ['播放', [['播放 / 停', '空格'], ['上一小节 / 下一小节', '← / →'], ['关闭放大镜、弹窗', 'Esc']]],
  ['编曲表', [['缩放时间轴', 'Ctrl+滚轮'], ['左右平移', 'Shift+滚轮'], ['框选区间（循环＋留言）', 'Shift+拖'], ['只挪视窗不挪播放线', 'Alt+拖'], ['放大看音符', '双击'], ['循环该段', '双击段落名']]],
  ['文件', [['打开别的工程', 'Ctrl+O'], ['发送留言', 'Enter'], ['查看快捷键', '?']]],
], $('side'));

// ── 留言（支持单点 & 区间 + 快捷词）──
function setNoteRange(a, b, layer) {
  noteRange = { 在: a, 到: b, 层: layer || '' };
  $('at').textContent = `${a} – ${b}`;
  $('clearRange').hidden = false;
  if (layer) $('who').value = layer;
}
$('clearRange').onclick = () => { noteRange = null; $('clearRange').hidden = true; drawAll(); };
for (const b of document.querySelectorAll('#quick button')) {
  b.onclick = () => {
    const cur = $('words').value.trim();
    $('words').value = cur ? `${cur}，${b.textContent}` : b.textContent;
    $('words').focus();
  };
}
function buildNotes() {
  const who = $('who'), keep = who.value; who.replaceChildren(el('option', '', '整首'));
  who.firstChild.value = '';
  for (const L of V.层) { const o = el('option', '', L.名); o.value = L.名; who.append(o); }
  who.value = V.层.some(L => L.名 === keep) ? keep : '';
  $('list').replaceChildren(...V.留言.map((m, i) => {
    const pos = m.到 ? `${m.在}–${m.到}` : m.在;
    const c = el('span', 'chip', `${pos}${m.层 ? ` ${m.层}` : ''}：${m.话}`);
    c.onclick = () => { seek(m.秒, false); ensureVisible(m.秒); drawAll(); };
    const x = el('button', '', '×');
    x.title = '删掉这条留言';
    x.onclick = async ev => { ev.stopPropagation(); try { await send('unnote', 'PUT', { 第: i, 在: m.在, 话: m.话 }); } catch (e) { say(e.message); } };
    c.title = `${m.时 ?? ''} 留的（点一下跳转）。AI 改完会删掉`;
    c.append(x); return c;
  }));
}
$('send').onclick = async () => {
  const words = $('words').value.trim();
  if (!words) return say('先写一句话');
  const [b, k] = where(onSong() ? curTime() : 0);
  const payload = noteRange
    ? { 在: noteRange.在, 到: noteRange.到, 层: $('who').value, 话: words }
    : { 在: `${b}.${k}`, 层: $('who').value, 话: words };
  try {
    await send('note', 'POST', payload);
    $('words').value = ''; noteRange = null; $('clearRange').hidden = true;
    say('留好了。跟 AI 说一声“看留言”');
  } catch (e) { say(e.message); }
};
$('words').onkeydown = e => { if (e.key === 'Enter') $('send').click(); };
$('undo').onclick = async () => { try { const r = await send('undo', 'POST'); say(r.好 ? '退回上一次了，正在重新出声' : r.说); } catch (e) { say(e.message); } };

try { await refresh(); } catch (e) { showError('编曲页面打不开', e?.message || '请确认编曲工程文件完整。', '编曲'); throw e; }
