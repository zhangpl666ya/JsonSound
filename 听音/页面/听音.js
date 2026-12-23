import { busy, card, keysHelp, onLeave, pickOther, timeSig } from './程序.js';
const $ = id => document.getElementById(id), key = new URLSearchParams(location.search).get('k'), api = p => `/${p}${p.includes('?') ? '' : '?'}k=${key}`;
const INK = '#111827', RED = '#dc2626', BLUE = '#2563eb', TOP = '#7c3aed', ICON = { play: '<svg viewBox="0 0 24 24"><path d="M7 4.500v15l13-7.500z"/></svg>', stop: '<svg viewBox="0 0 24 24"><path d="M6 5h4.500v14H6zM13.500 5H18v14h-4.500z"/></svg>' };
const aliveEs = new EventSource(api('alive'));
onLeave(() => { try { aliveEs.close(); } catch { } });
const get = async p => { const r = await fetch(api(p)); if (!r.ok) throw new Error(await r.text()); return r; };
const post = async (p, body = '{}', method = 'POST') => { const r = await fetch(api(p), { method, body }); if (!r.ok) throw new Error(await r.text()); return r; };
const clock = t => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, '0')}`;

// ── 开窗就能用的部分：歌名、播放、走到哪一步。分析结果来了 main() 再接手 ──
const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };
const streamEl = new Audio(api('song')); streamEl.preload = 'auto';   // 整首走流式 <audio>，不等分析
let app = null, booted = false, toastTimer = 0;
let toast = (msg, ms = 4000) => { $('say').textContent = msg; clearTimeout(toastTimer); toastTimer = setTimeout(() => { $('say').textContent = ''; }, ms); };

/** 还不能用的按钮：变灰，悬停和点击都说清为什么；why 给空就恢复 */
function gate(b, why) {
  if (why) { if (!b.dataset.why) b.dataset.title = b.title; b.dataset.why = b.title = why; b.setAttribute('aria-disabled', 'true'); }
  else if (b.dataset.why) { b.title = b.dataset.title; delete b.dataset.why; delete b.dataset.title; b.removeAttribute('aria-disabled'); }
}
document.addEventListener('click', e => {
  const b = e.target.closest?.('button[aria-disabled="true"]'); if (!b) return;
  e.preventDefault(); e.stopImmediatePropagation(); toast(b.dataset.why);
}, true);
for (const id of ['mark', 'tick', 'split', 'genTemplate']) gate($(id), '要等拍子和频谱算完才能用');

/** 播放键三种样子：off 可以播、wait 点了在等声音、on 真的出声了 */
function playLook(how) {
  const b = $('play');
  b.classList.toggle('loading', how === 'wait'); b.setAttribute('aria-busy', String(how === 'wait'));
  b.innerHTML = how === 'on' ? ICON.stop : ICON.play; b.ariaLabel = how === 'on' ? '停' : how === 'wait' ? '正在取声音，再按一下取消' : '播放';
}
playLook('off');
const noSound = e => { if (e?.name !== 'AbortError') toast(`放不出来：${streamEl.error ? '这首歌的声音解不出来' : e?.message || '浏览器没让播'}`, 6000); };
const bootPlay = () => {
  if (!streamEl.paused) { streamEl.pause(); playLook('off'); return; }
  playLook('wait');
  if (streamEl.error) streamEl.load();
  streamEl.play().catch(e => { playLook('off'); noSound(e); });
};
streamEl.onplaying = () => playLook('on');
streamEl.onwaiting = () => { if (!streamEl.paused) playLook('wait'); };
streamEl.onended = () => playLook('off');
streamEl.ontimeupdate = () => {
  const d = streamEl.duration; if (!Number.isFinite(d) || d <= 0) return;
  const p = `${(streamEl.currentTime / d * 100).toFixed(2)}%`;
  $('clock').textContent = `${clock(streamEl.currentTime)} / ${clock(d)}`; $('scrubFill').style.width = $('scrubKnob').style.left = p;
};
streamEl.onloadedmetadata = streamEl.ontimeupdate;
$('play').onclick = bootPlay;
$('scrubber').onpointerdown = e => {
  const go = ev => { const r = $('scrubTrack').getBoundingClientRect(); if (Number.isFinite(streamEl.duration)) { streamEl.currentTime = Math.max(0, Math.min(1, (ev.clientX - r.left) / r.width)) * streamEl.duration; streamEl.ontimeupdate?.(); } };
  const s = $('scrubber'); s.setPointerCapture(e.pointerId); go(e); s.onpointermove = go;
  s.onpointerup = s.onpointercancel = () => { s.onpointermove = s.onpointerup = s.onpointercancel = null; };
};
onkeydown = e => {
  if (e.target?.closest?.('button') && e.key === 'Enter') return;
  if (e.key === ' ') { e.preventDefault(); $('play').click(); } else if (e.code === 'KeyG' && !e.ctrlKey) $('mark').click();
};
$('play').focus();

// ── 走到哪一步：后台推什么就显示什么；知道第几步，不知道百分比，所以只画格子 ──
let walk = null, wasRunning = false, lost = false, fadeTimer = 0, ageTimer = 0;
function setStatus(is, text, since) {
  clearTimeout(fadeTimer); clearInterval(ageTimer);
  $('status').hidden = false; $('status').classList.remove('gone'); $('status').dataset.is = is;
  if ($('statusTxt').textContent !== text) $('statusTxt').textContent = text;
  const age = () => { const s = Math.floor((Date.now() - since) / 1000); $('statusAge').textContent = since && s >= 3 ? `${s} 秒` : ''; };
  age(); if (since) ageTimer = setInterval(age, 1000);
}
function showWalk() {
  if (!walk) return;
  const rows = walk.步, over = r => r.态 === '好' || r.态 === '跳过';
  const now = rows.find(r => r.态 === '正在') ?? rows.find(r => r.态 === '等'), bad = rows.filter(r => r.态 === '错'), dead = bad.find(r => r.底);
  const bar = $('steps');
  if (bar.children.length !== rows.length) bar.replaceChildren(...rows.map(() => el('i')));
  rows.forEach((r, i) => { const c = bar.children[i]; c.dataset.is = r.态; c.title = `${r.名}：${{ 等: '还没开始', 正在: '正在做', 好: '好了', 跳过: '跳过', 错: '没成' }[r.态]}${r.说 ? `（${r.说}）` : ''}`; });
  bar.setAttribute('aria-valuemax', rows.length); bar.setAttribute('aria-valuenow', rows.filter(over).length);
  bar.setAttribute('aria-valuetext', now && !dead ? `第 ${rows.indexOf(now) + 1} 步，共 ${rows.length} 步：${now.名}` : bad.length ? '有步骤没成' : '全部完成');
  bar.classList.remove('gone');
  $('retry').hidden = !bad.length || !!(now && !dead); $('status').title = bad.map(r => `${r.名}：${r.说 ?? ''}`).join('\n');
  $('partsHold').textContent = ['等', '正在'].includes(rows.find(r => r.名 === '认段落和风格')?.态) && !dead ? (now?.名 === '认段落和风格' ? '正在认段落…' : '段落：排在后面，还没开始') : '';
  if (dead) { setStatus('bad', `没成：${dead.名}`); showFail(`「${dead.名}」没成`, dead.说); return; }
  $('fail').hidden = true;
  if (now) { wasRunning = true; setStatus('run', `${rows.indexOf(now) + 1}/${rows.length} ${now.名}`, now.态 === '正在' ? now.起 : 0); return; }
  if (bad.length) { setStatus('bad', `没成：${bad.map(r => r.名).join('、')}`); return; }
  const skipped = rows.filter(r => r.态 === '跳过').map(r => r.名);
  setStatus('ok', `分析完成${skipped.length ? `（跳过：${skipped.join('、')}）` : ''}`);
  fadeTimer = setTimeout(() => {   // 停一会儿再淡出；已经淡出的步骤条不留空格子
    $('status').classList.add('gone'); bar.classList.add('gone');
    fadeTimer = setTimeout(() => { $('status').hidden = true; }, 320);
  }, 2600);
}
function showFail(title, why, again) {
  $('failTitle').textContent = title; $('failWhy').textContent = why || '后台没说原因';
  $('fail').hidden = false; $('failOther').hidden = !window.chrome?.webview; $('failRetry').onclick = again ?? retry;
}
async function retry() {
  if (lost) { location.reload(); return; }
  for (const b of [$('retry'), $('failRetry')]) b.disabled = true;
  setStatus('run', '正在重来');
  try { await (await post('retry')).json(); }
  catch (e) { setStatus('bad', '重试没发出去'); toast(`重试没发出去：${e?.message || '后台没回应'}`, 6000); }
  finally { for (const b of [$('retry'), $('failRetry')]) b.disabled = false; }
}
$('retry').onclick = retry; $('failOther').onclick = pickOther;
aliveEs.addEventListener('steps', e => {
  walk = JSON.parse(e.data);
  $('name').textContent = $('name').title = walk.歌; document.title = `听音 · ${walk.歌}`;
  if (!booted) $('facts').textContent = '可以先听，边听边分析';
  showWalk();
  if (!booted && walk.步.every(r => !r.底 || r.态 === '好')) { booted = true; void main().catch(cantShow); }
  else app?.steps();
});
let lostTimer = 0;
aliveEs.onopen = () => { clearTimeout(lostTimer); lostTimer = 0; if (lost) { lost = false; showWalk(); } };
aliveEs.onerror = () => { lostTimer ||= setTimeout(() => { lost = true; $('retry').hidden = false; setStatus('bad', '和后台断开了'); }, 4000); };
function cantShow(e) {
  console.error(e); app = null;
  document.body.classList.add('booting');
  setStatus('bad', '这首歌画不出来'); showFail('这首歌暂时画不出来', e?.message, () => location.reload());
}

async function main() {
  const [S, rawBuf] = await Promise.all([get('state').then(r => r.json()), get('data').then(r => r.arrayBuffer())]);
  const raw = new Uint8Array(rawBuf);
  const ctx = new AudioContext();
  let end = S.时长 || S.小节.at(-1)?.止 || 1;
  // 整首直接走流式 <audio>（零 46MB 二次下载、零 100MB PCM 解码卡顿）；只有真正点分轨时才按需解码该分轨
  const realEnd = () => { if (Number.isFinite(streamEl.duration) && streamEl.duration > 0) end = streamEl.duration; };
  realEnd(); streamEl.onloadedmetadata = realEnd;
  const [bands, cols] = S.图, bars = S.小节, meter = S.每小节拍, beats = bars.flatMap(b => b.拍.map((t, i) => ({ t, first: i === 0 })));
  if (!bars?.length) throw new Error('没有检测到稳定的小节与节拍，可能是纯人声、环境音效或无节奏片段。');
  const score = [0, 1].map(i => raw.subarray(bands * cols + i * S.分长, bands * cols + (i + 1) * S.分长));
  const sig = timeSig(meter, S);
  const doubtful = bars.filter(b => b.疑);
  const facts = (styles = []) => {
    $('facts').textContent = $('facts').title = S.提醒 || `${Math.round(S.速度)} BPM · ${sig} 拍 · ${bars.length} 小节${styles.length ? `，像${styles.join('、')}` : ''}`;
    $('facts').className = S.提醒 ? 'warn' : 'quiet';
  };
  facts();
  $('cap2').textContent = `灰峰普通拍 · 红峰重拍（${S.听到拍} 拍）`;
  $('cap3').textContent = `${bars.length} 小节 · ${sig} 网格`;
  $('dots').innerHTML = '<i></i>'.repeat(meter);
  const dotEls = [...$('dots').children];

  // 二分查找辅助：把每帧 O(N) 扫描降到 O(log N)
  function lowerBound(arr, val, get) {
    let lo = 0, hi = arr.length;
    while (lo < hi) { const mid = (lo + hi) >> 1; if (get(arr[mid]) < val) lo = mid + 1; else hi = mid; }
    return lo;
  }
  function barIndexAt(t) {
    let lo = 0, hi = bars.length - 1, ans = -1;
    while (lo <= hi) { const mid = (lo + hi) >> 1; if (bars[mid].起 <= t) { ans = mid; lo = mid + 1; } else hi = mid - 1; }
    return ans;
  }

  // ── 声音：整首零延迟流式播放；拆层后按需解码分轨并与节拍器同钟 ──
  let layers = [], on = new Set(), wish = new Set(); const sound = {};   // on：正在听哪几层，空的就是整首；sound：第几层 → 解好的声音，点到才解
  let hits = S.重点 ?? [], validHits = [], layerHitsMap = new Map(), hoverHit = null, mapHit = null;
  let tickOn = true;
  const MIN_HIT = 4.5;
  const hitColor = n => /鼓/.test(n) ? '#dc2626' : /贝斯/.test(n) ? '#2563eb' : /人声/.test(n) ? '#7c3aed' : /钢琴|马林巴|钟琴|木琴|竖琴|颤音琴/.test(n) ? '#d97706' : /合成|电子/.test(n) ? '#0d9488' : '#64748b';
  const elemMin = n => n === '人声' ? 5.2 : 3.8;
  const elemVal = (h, n) => n === '鼓' ? Math.max(h.各层?.鼓 ?? 0, h.各层?.底鼓 ?? 0) : (h.各层?.[n] ?? (h.谁 === n ? h.抢 : 0));
  const hitParts = h => {
    const e = Object.entries(h.各层 ?? {}).filter(([k, v]) => v >= elemMin(k));
    return (e.length ? e : (h.抢 >= elemMin(h.谁) ? [[h.谁, h.抢]] : [])).sort((a, b) => b[1] - a[1]);
  };
  function rebuildHitIndex(rawHits) {
    hits = Array.isArray(rawHits) ? rawHits : [];
    const list = [];
    for (const h of hits) {
      if (h.抢 < MIN_HIT) continue;
      const ps = hitParts(h);
      if (!ps.length) continue;
      const colors = ps.map(([k]) => hitColor(k));
      const labelTxt = `${h.位置} · 抢${h.抢} · ${ps.map(([k, v]) => `${k}${v}`).join(' + ')}`;
      const sayTxt = `卡点 ${h.位置}（抢 ${h.抢}，该多大 ${h.该多大}）：${ps.map(([k, v]) => `${k} ${v}`).join(' ＋ ')}`;
      list.push({ ...h, _ps: ps, _colors: colors, _txt: labelTxt, _say: sayTxt });
    }
    list.sort((a, b) => a.秒 - b.秒);
    validHits = list;
    layerHitsMap = new Map();
    for (const lx of layers) {
      const nm = lx.名, thr = elemMin(nm);
      layerHitsMap.set(nm, validHits.filter(h => elemVal(h, nm) >= thr));
    }
  }
  rebuildHitIndex(hits);
  const hitMatch = h => {
    if (!on.size) return true;
    for (const i of on) {
      const nm = layers[i]?.名;
      if (nm && elemVal(h, nm) >= elemMin(nm)) return true;
    }
    return false;
  };
  let at = streamEl.currentTime || (bars[0].起 > 3 ? bars[0].起 - 1 : 0), buffering = false, src = null, t0 = 0, from = 0, bus = null, upto = 0, streaming = false;
  const clicks = new Set();
  const now = () => (streaming ? Math.min(end, streamEl.currentTime || at) : src ? Math.max(from, Math.min(end, from + ctx.currentTime - (ctx.outputLatency || 0) - t0)) : at);
  const gain = ctx.createGain(); gain.gain.value = .8; gain.connect(ctx.destination);
  function clearClicks(reopen = false) {
    for (const o of clicks) {
      try { o.onended = null; o.stop(0); o.disconnect(); } catch { }
    }
    clicks.clear();
    if (bus) { try { bus.disconnect(); } catch { } bus = null; }
    if (reopen) { bus = ctx.createGain(); bus.connect(ctx.destination); }
  }
  function knock(when, first) {
    if (!bus) return;
    const o = ctx.createOscillator(), g = ctx.createGain();
    o.frequency.value = first ? 2000 : 1150; o.type = 'triangle';
    g.gain.setValueAtTime(first ? .9 : .55, when); g.gain.exponentialRampToValueAtTime(.001, when + .055);
    o.connect(g).connect(bus);
    clicks.add(o);
    o.onended = () => { clicks.delete(o); try { o.disconnect(); g.disconnect(); } catch { } };
    o.start(when); o.stop(when + .06);
  }
  function feed() {
    if (buffering) return;   // 声音还没真出来，节拍器先不敲
    const curT = now(), to = curT + .25;
    if (tickOn && bus) {
      for (let i = lowerBound(beats, upto, b => b.t); i < beats.length && beats[i].t < to; i++) {
        const b = beats[i];
        knock(Math.max(ctx.currentTime, ctx.currentTime + (b.t - curT)), b.first);
      }
    }
    upto = Math.max(upto, to);
  }
  // 放挑出来的几层分轨；换的时候新旧交叠 30 毫秒，不断
  function voices(when, offset, fade = 0) {
    const g = ctx.createGain(); g.connect(gain);
    if (fade) { g.gain.setValueAtTime(0, when); g.gain.linearRampToValueAtTime(1, when + fade); }
    const list = [...on].map(n => sound[n]).map(b => { const s = ctx.createBufferSource(); s.buffer = b; s.connect(g); s.start(when, offset); return s; });
    const me = { stop(t) { if (t) { g.gain.setValueAtTime(1, t); g.gain.linearRampToValueAtTime(0, t + .03); } for (const s of list) { s.onended = null; s.stop(t && t + .03); } if (!t) g.disconnect(); } };
    list[0].onended = () => { if (src === me) { stop(); at = end; draw(); } };
    return me;
  }
  streamEl.onended = () => { if (streaming) { stop(); at = end; draw(); } };
  streamEl.onplaying = () => { if (streaming) { buffering = false; playLook('on'); } };
  streamEl.onwaiting = () => { if (streaming) { buffering = true; playLook('wait'); } };
  streamEl.ontimeupdate = null;
  function play() {
    void ctx.resume();
    if (at >= end - .05) at = 0;
    clearClicks(true);
    from = upto = at;
    if (!on.size) {
      streaming = buffering = true; src = null; playLook('wait');
      if (streamEl.error) streamEl.load();
      streamEl.currentTime = at;
      streamEl.play().catch(e => { if (e?.name === 'AbortError') return; stop(); draw(); noSound(e); });
    } else {
      streaming = buffering = false;
      t0 = ctx.currentTime + .06; src = voices(t0, at); playLook('on');
    }
    loop();
  }
  function stop() {
    if (!src && !streaming) return;
    at = now();
    if (streaming) { streaming = buffering = false; streamEl.pause(); }
    if (src) { const s = src; src = null; s.stop(0); }
    clearClicks(false);
    playLook('off');
  }
  function seek(t) {
    const clamped = Math.max(0, Math.min(end - .01, t));
    if (streaming && !on.size) {
      clearClicks(true);
      at = from = upto = clamped;
      try { streamEl.currentTime = clamped; } catch { }
      draw();
      return;
    }
    const was = !!(src || streaming);
    stop(); at = clamped;
    if (was) play(); else draw();
  }
  function loop() { if (!src && !streaming) return; feed(); draw(); requestAnimationFrame(loop); }
  const feedTimer = setInterval(() => (src || streaming) && feed(), 100);
  onLeave(() => {
    clearInterval(feedTimer);
    stop();
    try { streamEl.pause(); streamEl.removeAttribute('src'); streamEl.load(); } catch { }
    try { ctx.close(); } catch { }
  });
  $('tick').onclick = () => {
    tickOn = !tickOn;
    $('tick').setAttribute('aria-checked', String(tickOn));
    if (src || streaming) {
      if (!tickOn) clearClicks(true);
      upto = now();
    }
  };
  $('play').onclick = () => { (src || streaming) ? (stop(), draw()) : play(); };

  // ── 高潮：开始按一下，结束再按一下，都对到最近的第 1 拍 ──
  const near = t => {
    const i = lowerBound(bars, t, b => b.起);
    if (i <= 0) return bars[0];
    if (i >= bars.length) return bars[bars.length - 1];
    return Math.abs(bars[i].起 - t) < Math.abs(bars[i - 1].起 - t) ? bars[i] : bars[i - 1];
  }, last = bars.at(-1);
  let tops = (S.高潮 ?? []).map(([a, z]) => [near(a).起, z === null ? null : z > last.止 - .5 * (last.止 - last.起) ? last.止 : near(z).起]), told = '', timer = 0;
  const say = (msg, ms = 5000) => { told = msg; clearTimeout(timer); timer = setTimeout(() => { told = ''; draw(); }, ms); draw(); };
  const here = () => { const t = now() - ((src || streaming) ? .2 : 0); return t > last.止 - .3 * (last.止 - last.起) ? { 起: last.止, 号: last.号 + 1 } : near(t); };   // 边听边按，手总会慢一点；歌放完了就是结尾
  const inTop = t => tops.find(([a, z]) => t >= a - .01 && (z === null ? t < a + .01 : t < z - .01));
  const endAt = t => tops.find(([, z]) => z !== null && Math.abs(z - t) < .01);   // 结尾上不能再开始一段：标错了，就在原地去掉重标
  const next = b => (inTop(b.起) ? '去掉这段高潮' : endAt(b.起) ? '去掉这个结尾' : tops.some(([a, z]) => z === null && a < b.起) ? '高潮到这里结束' : '高潮从这里开始');
  let saving = Promise.resolve(), saved = tops;   // 连着按也一次一次存，后按的不会被先按的盖掉
  async function mark() {
    const b = here(), what = next(b); let msg = '';
    const open = tops.find(x => x[1] === null);
    if (what === '去掉这段高潮') { const x = inTop(b.起); tops = tops.filter(y => y !== x); msg = '这段高潮去掉了，已存'; }
    else if (what === '去掉这个结尾') { const x = endAt(b.起); tops = [...tops.filter(y => y !== x && y !== open), [x[0], null]]; msg = `结尾去掉了，已存。这段从第 ${near(x[0]).号} 小节开始，到对的地方再按一下`; }
    else if (what === '高潮到这里结束') { tops = [...tops.filter(([a]) => a < open[0] || a >= b.起), [open[0], b.起]]; msg = `高潮：第 ${near(open[0]).号} 小节到第 ${b.号 - 1} 小节，已存`; }
    else { if (b.起 >= last.止) return; tops = [...tops.filter(x => x !== open), [b.起, null]]; msg = `高潮从第 ${b.号} 小节开始，已存。到结束的地方再按一下`; }
    resize(); say('正在存…', 60000);   // 图上先变，存好了才说“已存”
    const mine = tops;
    saving = saving.then(() => post('marks', JSON.stringify(mine), 'PUT')).then(() => { saved = mine; if (tops === mine) say(msg); }, () => {
      if (tops === mine) { tops = saved; resize(); say('没存上，图上已经退回去。再按一次试试', 7000); }
    });
    await saving;
  }
  $('mark').onclick = () => { $('mark').blur(); void mark(); };

  // ── 拆开的几层：点名字只听它，再点别的加进来，全点掉就是整首 ──
  async function showLayers(got) {
    layers = got; $('rows').hidden = false;
    $('rows').replaceChildren(...layers.map((x, i) => { const b = document.createElement('button'); b.textContent = x.名; if (x.属于) { b.className = 'sub'; b.title = '从“其他”里再分出来的。不带“像”的是两个模型都这么认；带“像”的只当线索'; } b.onclick = () => { b.blur(); void pick(i); }; return b; }));
    rebuildHitIndex(hits);
    tellLayers(); resize();
    get('hits').then(r => r.json()).then(gotHits => { if (Array.isArray(gotHits)) { rebuildHitIndex(gotHits); resize(); } }).catch(() => {});
    refreshArrangement();
  }
  function tellLayers() {
    const b = $('split'); b.disabled = !on.size && !!layers.length; b.title = '';
    b.textContent = on.size ? '听整首' : '点左边的名字只听那一层，再点别的加进来';
    [...$('rows').children].forEach((r, i) => r.classList.toggle('on', on.has(i)));
  }
  let asked = 0;
  const loadingSound = {};
  function loadLayerSound(n) {
    if (sound[n]) return Promise.resolve(sound[n]);
    if (loadingSound[n]) return loadingSound[n];
    const btn = $('rows').children[n];
    if (btn) {
      btn.classList.add('loading');
      btn.disabled = true;
      btn.setAttribute('aria-busy', 'true');
      btn.textContent = `${layers[n].名}（加载中…）`;
    }
    loadingSound[n] = (async () => {
      try {
        const ab = await (await get(`layer?n=${n}&`)).arrayBuffer();
        sound[n] = await ctx.decodeAudioData(ab);
        return sound[n];
      } finally {
        delete loadingSound[n];
        const b = $('rows').children[n];
        if (b && layers[n]) {
          b.classList.remove('loading');
          b.disabled = false;
          b.removeAttribute('aria-busy');
          b.textContent = layers[n].名;
        }
      }
    })();
    return loadingSound[n];
  }
  async function pick(i) {
    if (i >= 0 && loadingSound[i]) return;
    const want = new Set(wish); if (i < 0) want.clear(); else if (!want.delete(i)) want.add(i);
    wish = want; const me = ++asked;
    try { await Promise.all([...want].map(loadLayerSound)); }
    catch {
      if (me !== asked) return;
      wish = new Set(on); say('这一层没载进来，再点一下试试', 7000); return;
    }
    if (me !== asked) return;   // 等的时候又点了别的
    const wasPlaying = !!(src || streaming);
    const curT = now();
    on = want;
    if (wasPlaying) {
      if (!on.size || streaming) {
        stop(); at = curT; play();
      } else if (src) {
        const t = ctx.currentTime + .03, old = src;
        src = voices(t, from + t - t0, .03);
        old.stop(t);
      }
    }
    tellLayers(); resize();
    get('hits').then(r => r.json()).then(gotHits => { if (Array.isArray(gotHits)) { rebuildHitIndex(gotHits); resize(); } }).catch(() => {});
  }
  $('split').onclick = async () => {
    const b = $('split'); b.blur();
    if (layers.length) return pick(-1);
    const t0 = Date.now(), tick = () => { b.textContent = `正在拆 ${clock((Date.now() - t0) / 1000)}，可以先听着`; };
    b.disabled = true; b.classList.remove('bad'); b.title = '拆的时候不耽误听和看'; tick();
    const beat = setInterval(tick, 1000);
    busy(true);
    try { const got = await (await post('layers')).json(); if (!Array.isArray(got)) throw new Error(got?.错 ?? '没说原因'); await showLayers(got); }
    catch (e) { b.disabled = false; b.classList.add('bad'); b.textContent = '没拆成，再试一次'; b.title = e.message; say(`没拆成：${e.message}`, 7000); }
    finally { clearInterval(beat); busy(false); }
  };

  // ── 段落 / 风格 / 情绪 / 歌词 / 编曲表详情面板与模板生成 ──
  let parts = [];
  let sectionState = {
    风格: Array.isArray(S.风格) ? S.风格 : [],
    情绪: S.情绪 ?? null,
    跳过: !!S.商业安全,
    原因: S.段落模型跳过 || '',
    错: '',
    loading: !(Array.isArray(S.风格) || S.情绪 || S.商业安全),
  };
  let lyricsList = Array.isArray(S.歌词) ? S.歌词 : [];
  let lyricsErr = '', lyricsBad = false;
  let lyricsLoading = !Array.isArray(S.歌词);
  let arrData = S.编曲表 ?? null;
  let activeInsightTab = 'lyrics';
  let insightOpen = false;
  let lastLyricIdx = -1;
  let generatedTplPath = '';

  function setInsightOpen(open, tab) {
    if (tab) activeInsightTab = tab;
    insightOpen = !!open;
    $('insights').classList.toggle('open', insightOpen);
    $('insightBody').hidden = !insightOpen;
    $('insightToggle').textContent = insightOpen ? '收起' : '展开详情';
    for (const btn of document.querySelectorAll('.insight-tab')) {
      const onTab = insightOpen && btn.dataset.tab === activeInsightTab;
      btn.classList.toggle('on', onTab);
      btn.setAttribute('aria-selected', String(onTab));
    }
    for (const nm of ['lyrics', 'mood', 'arr']) {
      const pane = $(`panel-${nm}`);
      if (pane) pane.hidden = !(insightOpen && activeInsightTab === nm);
    }
    resize();
  }

  for (const btn of document.querySelectorAll('.insight-tab')) {
    btn.onclick = () => {
      const tab = btn.dataset.tab;
      if (insightOpen && activeInsightTab === tab) setInsightOpen(false);
      else setInsightOpen(true, tab);
    };
  }
  $('insightToggle').onclick = () => setInsightOpen(!insightOpen, activeInsightTab);

  const againBox = text => { const box = el('div', 'insight-empty'), b = el('button', 'secondary', '重试'); b.onclick = retry; box.append(el('span', '', text), b); return box; };
  function renderLyricsPanel() {
    const pane = $('panel-lyrics');
    if (!pane) return;
    $('lyricsCnt').textContent = lyricsList.length ? String(lyricsList.length) : '';
    if (lyricsLoading) {
      pane.replaceChildren(el('div', 'insight-empty', '正在识别歌词时间轴…'));
      return;
    }
    if (lyricsBad) { pane.replaceChildren(againBox(`歌词没认出来：${lyricsErr}`)); return; }
    if (!lyricsList.length) {
      pane.replaceChildren(el('div', 'insight-empty', lyricsErr || '未检测到人声歌词（纯音乐或暂无词）'));
      return;
    }
    const list = el('div', 'lyric-list');
    lyricsList.forEach((item, idx) => {
      const row = el('button', 'lyric-row');
      row.type = 'button';
      row.dataset.idx = String(idx);
      row.title = `跳到 ${item.秒.toFixed(2)} 秒（${item.位置}）`;
      row.append(
        el('span', 'lyric-pos', item.位置 || ''),
        el('span', 'lyric-sec', clock(item.秒 || 0)),
        el('span', 'lyric-txt', item.词 || '')
      );
      row.onclick = () => { row.blur(); seek(Number(item.秒) || 0); };
      list.append(row);
    });
    pane.replaceChildren(list);
    lastLyricIdx = -1;
  }

  function renderMoodPanel() {
    const pane = $('panel-mood');
    if (!pane) return;
    if (sectionState.loading) {
      pane.replaceChildren(el('div', 'insight-empty', '正在分析风格与情绪…'));
      return;
    }
    if (sectionState.跳过) {
      pane.replaceChildren(el('div', 'insight-empty', sectionState.原因 || '当前处于 commercial_safe 模式，已跳过非商用风格与情绪模型（SongFormer / MuQ-MuLan）。'));
      return;
    }
    if (sectionState.错 && !sectionState.风格.length && !sectionState.情绪) {
      pane.replaceChildren(againBox(`风格与情绪没认出来：${sectionState.错}`));
      return;
    }
    const styles = sectionState.风格 || [];
    const mood = sectionState.情绪 || null;
    if (!styles.length && !mood) {
      pane.replaceChildren(el('div', 'insight-empty', '暂无风格与情绪数据'));
      return;
    }
    const grid = el('div', 'mood-grid');
    const leftBox = el('div', 'mood-box');
    leftBox.append(el('h4', '', '风格与整首气质'));
    const tags = el('div', 'style-tags');
    if (styles.length) styles.forEach(s => tags.append(el('span', 'style-tag', s)));
    else tags.append(el('span', 'quiet', '风格特征不明显'));
    leftBox.append(tags);

    const whole = mood?.整首 ?? [];
    if (whole.length) {
      const top = whole.slice(0, 6);
      const maxV = Math.max(0.05, ...top.map(([, v]) => Math.abs(v)));
      for (const [nm, val] of top) {
        const row = el('div', 'mood-bar-row');
        const track = el('div', 'mood-bar-track');
        const fill = el('div', 'mood-bar-fill');
        fill.style.width = `${Math.max(8, Math.min(100, (Math.max(0, val) / maxV) * 100)).toFixed(0)}%`;
        track.append(fill);
        row.append(el('span', '', nm), track, el('span', 'quiet', val >= 0 ? `+${val.toFixed(2)}` : val.toFixed(2)));
        leftBox.append(row);
      }
    }

    const rightBox = el('div', 'mood-box');
    rightBox.append(el('h4', '', '段落情绪变化（点按跳转）'));
    const secMoods = mood?.段 ?? [];
    const secList = el('div', 'mood-sec-list');
    if (secMoods.length) {
      for (const s of secMoods) {
        const ups = Object.entries(s.比别段 || {}).filter(([, v]) => v >= 0.05).sort((a, b) => b[1] - a[1]).slice(0, 3);
        const btn = el('button', 'mood-sec-btn');
        btn.type = 'button';
        btn.append(
          el('span', '', `${clock(s.起)}–${clock(s.止)} · 【${s.名}】`),
          el('span', 'quiet', ups.length ? ups.map(([k, v]) => `${k}+${v.toFixed(2)}`).join(' / ') : '平稳')
        );
        btn.onclick = () => { btn.blur(); seek(Number(s.起) || 0); };
        secList.append(btn);
      }
    } else if (parts.length) {
      for (const p of parts) {
        const btn = el('button', 'mood-sec-btn');
        btn.type = 'button';
        btn.append(el('span', '', `【${p.名}】`), el('span', 'quiet', `${clock(p.起)}–${clock(p.止)}`));
        btn.onclick = () => { btn.blur(); seek(Number(p.起) || 0); };
        secList.append(btn);
      }
    } else {
      secList.append(el('div', 'quiet', '暂无分段情绪明细'));
    }
    rightBox.append(secList);
    grid.append(leftBox, rightBox);
    pane.replaceChildren(grid);
  }

  function renderArrangementPanel() {
    const pane = $('panel-arr');
    if (!pane) return;
    if (!arrData || !Array.isArray(arrData.行) || !arrData.每小节) {
      const empty = el('div', 'insight-empty');
      empty.append(el('span', '', '编曲表需要先拆开分轨（或打开带 编曲表 的 歌.谱.json）。'));
      if (!layers.length) {
        const btn = el('button', 'secondary', '立即拆开分轨');
        btn.onclick = () => $('split').click();
        empty.append(btn);
      }
      pane.replaceChildren(empty);
      return;
    }
    const { 行: rowNames, 每小节: table, 段: secList = [] } = arrData;
    const secStarts = new Set(secList.slice(1).map(s => (s.从 ?? 1) - 1));
    const wrap = el('div', 'arr-matrix-wrap');
    const tbl = el('table', 'arr-table');
    const thead = el('thead'), hr = el('tr');
    hr.append(el('th', 'row-name', '声部 \\ 小节'));
    for (let bi = 0; bi < bars.length; bi++) {
      const th = el('th', `bar-col${secStarts.has(bi) ? ' sec-start' : ''}`, String(bars[bi].号));
      th.title = `跳到第 ${bars[bi].号} 小节（${bars[bi].起.toFixed(2)}s）`;
      th.onclick = () => seek(bars[bi].起);
      hr.append(th);
    }
    thead.append(hr);
    tbl.append(thead);

    const tbody = el('tbody');
    for (const rName of rowNames) {
      const tr = el('tr');
      tr.append(el('th', 'row-name', rName));
      const vals = table[rName] || [];
      for (let bi = 0; bi < bars.length; bi++) {
        const v = vals[bi] || 0;
        const td = el('td', `cell v${v}${secStarts.has(bi) ? ' sec-start' : ''}`);
        td.title = `${rName} · 第 ${bars[bi].号} 小节：${v === 2 ? '满' : v === 1 ? '有' : '无'}`;
        td.onclick = () => seek(bars[bi].起);
        tr.append(td);
      }
      tbody.append(tr);
    }
    tbl.append(tbody);
    wrap.append(tbl);

    const secTags = el('div', 'arr-sec-tags');
    for (const s of secList) {
      const b0 = bars[(s.从 ?? 1) - 1];
      const more = s.多了?.length ? ` ＋${s.多了.join('、')}` : '';
      const less = s.少了?.length ? ` －${s.少了.join('、')}` : '';
      const pill = el('button', 'arr-sec-pill', `${s.从}–${s.到}${s.段 ? `【${s.段}】` : ''}：${(s.有 || []).join('、') || '空'}${more}${less}`);
      pill.onclick = () => { if (b0) seek(b0.起); };
      secTags.append(pill);
    }
    pane.replaceChildren(wrap, secTags);
  }

  function refreshArrangement() {
    get('arrangement').then(r => r.json()).then(d => {
      if (d?.编曲表) arrData = d.编曲表;
      renderArrangementPanel();
    }).catch(() => renderArrangementPanel());
  }

  renderLyricsPanel();
  renderMoodPanel();
  renderArrangementPanel();

  // 段落、歌词：后台说这一步好了才去拿；没成的重试成了会再来一遍
  const seen = {};
  async function gotParts(r) {
    let p = { 错: r.说 };
    if (r.态 !== '错') try { p = await (await get('sections')).json(); } catch (e) { p = { 错: e.message }; }
    Object.assign(sectionState, { loading: false, 跳过: r.态 === '跳过', 原因: r.说 || p.原因 || '', 错: r.态 === '跳过' ? '' : p.错 || '', 风格: p.风格 || sectionState.风格, 情绪: p.情绪 || sectionState.情绪 });
    parts = (p.段 || []).map(x => ({ ...x, 头: near(x.起) }));
    $('parts').textContent = $('parts').title = sectionState.跳过 ? `没有段落：${sectionState.原因}` : p.错 ? '' : '副歌比较可信，别的名字常认错。点哪里跳到哪里';
    gate($('genTemplate'), '');
    facts(sectionState.风格); renderMoodPanel(); resize();
    if (layers.length) refreshArrangement();
  }
  async function gotLyrics(r) {
    lyricsLoading = false; lyricsBad = r.态 === '错'; lyricsErr = r.说 || '';
    if (r.态 === '好') try { const d = await (await get('lyrics')).json(); lyricsList = Array.isArray(d?.歌词) ? d.歌词 : []; } catch (e) { lyricsBad = true; lyricsErr = e.message; }
    renderLyricsPanel();
  }
  function onSteps() {
    for (const r of walk.步) {
      if (r.底 || seen[r.名] === r.态) continue;
      const waiting = r.态 === '等' || r.态 === '正在', was = seen[r.名]; seen[r.名] = r.态;
      if (r.名 === '认段落和风格') {
        if (!waiting) void gotParts(r);
        else if (!was || was === '错') { gate($('genTemplate'), '要等段落认完：模板按段落排'); sectionState.loading = !sectionState.风格.length && !sectionState.情绪; renderMoodPanel(); }
      } else if (!waiting) void gotLyrics(r);
      else if (was === '错') { lyricsLoading = true; lyricsBad = false; renderLyricsPanel(); }
    }
  }
  if (!S.编曲表) refreshArrangement();

  async function openArrangementPath(targetPath) {
    if (!targetPath) return;
    if (window.chrome?.webview) {
      window.chrome.webview.postMessage({ 打开: targetPath, 类: '编曲' });
      return;
    }
    try {
      const r = await fetch(api('open_arrangement'), { method: 'POST', body: JSON.stringify({ 路径: targetPath }) });
      const res = await r.json();
      if (!res.好) say(res.说 || '请手动打开编曲工程', 8000);
    } catch (e) {
      say(e?.message || '打开编曲失败', 7000);
    }
  }
  $('openArr').onclick = () => { void openArrangementPath(generatedTplPath); };
  $('closeTplOffer').onclick = () => { $('tplOffer').hidden = true; };
  $('genTemplate').onclick = async () => {
    const btn = $('genTemplate');
    btn.blur();
    btn.disabled = true;
    const prevTxt = btn.textContent;
    btn.textContent = '生成中…';
    try {
      const r = await fetch(api('template'), { method: 'POST', body: '{}' });
      const res = await r.json();
      if (!r.ok || !res.好) throw new Error(res.说 || '生成失败');
      generatedTplPath = res.路径;
      $('tplMsg').textContent = `已生成模板：${res.目录}（${res.速度} BPM · ${res.小节数} 小节）`;
      $('tplOffer').hidden = false;
      say(`已生成编曲模板并加入「编曲」最近列表：${res.目录}/编曲.json`, 6000);
    } catch (e) {
      say(`生成模板失败：${e?.message || '未知错误'}`, 7000);
    } finally {
      btn.disabled = false;
      btn.textContent = prevTxt;
    }
  };

  // ── 画 ──
  const ALPHA = new Uint8Array(256);
  for (let i = 0; i < 256; i++) ALPHA[i] = Math.round(255 * (i / 255) ** 1.7);
  const paper = [];   // 声音的图先画好，一块 2048 列（查表替代 200 万次 Math.pow，提速 ~15 倍）
  for (let x = 0; x < cols; x += 2048) {
    const n = Math.min(2048, cols - x), c = new OffscreenCanvas(n, bands), g = c.getContext('2d'), im = g.createImageData(n, bands), d = im.data;
    for (let i = 0; i < n; i++) {
      const baseOff = (x + i) * bands;
      for (let b = 0; b < bands; b++) {
        const k = ((bands - 1 - b) * n + i) * 4;
        d[k] = 20; d[k + 1] = 30; d[k + 2] = 48; d[k + 3] = ALPHA[raw[baseOff + b]];
      }
    }
    g.putImageData(im, 0, 0); paper.push({ c, t: x / S.图每秒, len: n / S.图每秒 });
  }
  const map = $('map'), zoom = $('zoom');
  const DPR = Math.min(window.devicePixelRatio || 1, 1.5);
  let pps = 0, M = null, Z = null, base = null, trackY = [], mapDirty = true, lastMapPx = -999, lastMapWinA = -999;
  const uiCache = { bar: '', beat: -2, clock: '', mark: '', say: '', pct: '' };
  const barEl = $('bar'), clockEl = $('clock'), scrubFillEl = $('scrubFill'), scrubKnobEl = $('scrubKnob'), markEl = $('mark'), sayEl = $('say');
  const fit = c => { const r = c.getBoundingClientRect(); c.width = Math.max(1, Math.round(r.width * DPR)); c.height = Math.max(1, Math.round(r.height * DPR)); const g = c.getContext('2d'); g.setTransform(DPR, 0, 0, DPR, 0, 0); return { g, w: r.width, h: r.height }; };
  const rows = h => { const a = Math.round(h * .46), b = Math.round(h * .27); return [[0, a], [a, b], [a + b, h - a - b]]; };
  let sizing = 0;
  const resize = () => { sizing ||= requestAnimationFrame(() => { sizing = 0; size(); }); };   // 一帧里叫几次也只重画一次
  function size() {
    document.body.classList.toggle('has-layers', !!layers.length);
    const minTall = layers.map(x => (x.属于 ? 24 : 32)), minSum = minTall.reduce((a, b) => a + b, 0);
    if (minSum) document.body.style.setProperty('--whole', `${minSum + 24 + 18 + 48}px`);
    M = fit(map); Z = fit(zoom);
    pps = pps || Z.w / (4.6 * (bars[1].止 - bars[1].起));
    const ys = rows(Z.h);
    $('hitkey').hidden = validHits.length === 0;
    ys.forEach(([y, laneH], i) => {   // 保证左侧标签严格贴合各自轨道，在 1280×800 及更矮视口下也绝不底部裁切
      const d = document.querySelector(`#caps [data-lane="${i}"]`);
      if (!d) return;
      const topPad = Math.min(10, Math.max(4, Math.floor(laneH * 0.12)));
      d.style.top = `${y + topPad}px`;
      d.style.maxHeight = `${Math.max(20, laneH - topPad - 6)}px`;
      const hints = [...d.querySelectorAll('.lane-hint')];
      for (const p of hints) p.hidden = false;
      while (hints.length && d.scrollHeight > Math.max(20, laneH - topPad - 6)) {
        hints.pop().hidden = true;
      }
    });
    const { w, h } = M, x = t => t / end * w, H = h - 18, Y = 24;   // 最上面 Y 高是段落，中间是响度，最下面写小节号
    const weights = layers.map(l => (l.属于 ? 1 : 1.35)), wSum = weights.reduce((a, b) => a + b, 0) || 1;
    const tall = layers.map((_, i) => Math.max(minTall[i], (H - Y) * weights[i] / wSum));
    base = new OffscreenCanvas(map.width, map.height);
    const g = base.getContext('2d'); g.scale(DPR, DPR);
    for (const b of bars) if (b.疑) { g.fillStyle = 'rgba(245, 158, 11, 0.18)'; g.fillRect(x(b.起), Y, x(b.止) - x(b.起), H - Y); }
    for (const [a, z] of tops) if (z !== null) { g.fillStyle = 'rgba(124, 58, 237, 0.12)'; g.fillRect(x(a), Y, x(z) - x(a), H - Y); }
    let y0 = Y; trackY = [];
    layers.forEach((lx, n) => {
      const hh = tall[n], y = y0 + hh, r = $('rows').children[n]; trackY.push([y0, y, lx.名]); y0 = y; Object.assign(r.style, { top: `${y - hh + 1}px`, height: `${hh - 2}px`, lineHeight: `${hh - 2}px` });
      g.fillStyle = on.size && !on.has(n) ? '#d3d9dc' : lx.属于 ? '#b3bcc1' : '#8a959b'; g.beginPath(); g.moveTo(0, y);
      for (let i = 0; i < w; i++) { let m = 0; for (let k = Math.floor(i / w * end * 20); k <= (i + 1) / w * end * 20; k++) m = Math.max(m, lx.响[k] ?? 0); g.lineTo(i, y - Math.sqrt(m) * (hh - 3)); }   // 开根号：小声的层也看得见谁进谁出
      g.lineTo(w, y); g.fill();
      // 在该元素自己的轨道上标出可卡点位置
      let prevT = -9;
      g.save(); g.globalAlpha = on.size && !on.has(n) ? .22 : .92;
      g.fillStyle = hitColor(lx.名);
      const lh = layerHitsMap.get(lx.名) ?? [];
      for (const h of lh) {
        if (h.秒 - prevT < .35) continue;
        prevT = h.秒;
        const px = x(h.秒);
        g.fillRect(px - .75, y - hh + 3, 1.5, hh - 4);
        g.beginPath(); g.arc(px, y - hh + 4, 2.3, 0, 7); g.fill();
      }
      g.restore();
    });
    g.fillStyle = '#9aa5ab'; g.beginPath(); g.moveTo(0, H);
    if (!layers.length) for (let i = 0; i < w; i++) { let m = 0; for (let k = Math.floor(i / w * end * S.响每秒); k <= (i + 1) / w * end * S.响每秒; k++) m = Math.max(m, S.响[k] ?? 0); g.lineTo(i, H - m * (H - Y - 4)); }
    g.lineTo(w, H); g.fill();
    g.font = '600 12px "Segoe UI", sans-serif';
    let last = -99;
    for (const b of bars) if (b.变 >= 3) { g.fillStyle = BLUE; g.fillRect(x(b.起) - 1, Y, 2, H - Y + 3); const tx = Math.min(x(b.起), w - 70); if (tx - last > 64) { g.fillText(`第 ${b.号} 小节`, Math.max(0, tx - 2), h - 3); last = tx; } }
    for (const [a, z] of tops) { const X = x(a), W = z === null ? 92 : 38; g.fillStyle = TOP; g.fillRect(X - 1, Y, 2, H - Y); if (z !== null) g.fillRect(x(z) - 1, Y, 2, H - Y); const L = Math.min(X, w - W); g.beginPath(); g.roundRect(L, Y, W, 19, 3); g.fill(); g.fillStyle = '#fff'; g.fillText(z === null ? '高潮，没标结束' : '高潮', L + 7, Y + 14, W - 12); }
    for (const p of parts) { const X = x(p.起) + 1, W = x(p.止) - x(p.起) - 2, hot = p.名 === '副歌'; if (W < 2) continue; g.fillStyle = hot ? INK : '#e6eaec'; g.beginPath(); g.roundRect(X, 0, W, Y - 4, 4); g.fill(); g.fillStyle = hot ? '#fff' : '#58636a'; if (g.measureText(p.名).width < W - 8) g.fillText(p.名, X + 7, 14.500); }
    mapDirty = true;
    draw();
  }
  function draw() {
    const t = now(), { g, w, h } = Z, x0 = w * .38, X = s => x0 + (s - t) * pps, a = t - x0 / pps, z = t + (w - x0) / pps, [A, B, C] = rows(h);
    g.clearRect(0, 0, w, h);
    const bi0 = Math.max(0, barIndexAt(a)), bi1 = Math.min(bars.length - 1, lowerBound(bars, z, b => b.起));
    for (let bi = bi0; bi <= bi1; bi++) {
      const b = bars[bi];
      if (b.止 <= a || b.起 >= z) continue;
      if (b.疑) { g.fillStyle = 'rgba(245, 158, 11, 0.14)'; g.fillRect(X(b.起), 0, (b.止 - b.起) * pps, h); }
    }
    g.imageSmoothingEnabled = false;
    for (const p of paper) if (p.t + p.len > a && p.t < z) g.drawImage(p.c, X(p.t), A[0] + 8, p.len * pps, A[1] - 16);
    // 拍子线从图一直拉到小节
    for (let bi = bi0; bi <= bi1; bi++) {
      const b = bars[bi];
      if (b.止 <= a || b.起 >= z) continue;
      b.拍.forEach((s, i) => { g.fillStyle = i ? 'rgba(15, 23, 42, 0.14)' : 'rgba(220, 38, 38, 0.62)'; g.fillRect(X(s) - (i ? .5 : 1), 0, i ? 1 : 2, C[0] + 10); });
    }
    for (const [i, color] of [[0, '#94a3b8'], [1, RED]]) {
      const y = B[0] + B[1] - 10, H = B[1] - 26;
      const n0 = Math.max(0, Math.floor(a * 50)), n1 = Math.min(S.分长 - 1, Math.ceil(z * 50));
      const step = Math.max(1, Math.floor((n1 - n0) / Math.max(1, w * 1.2)));
      g.fillStyle = color; g.globalAlpha = i ? .82 : .65; g.beginPath(); g.moveTo(X(n0 / 50), y);
      for (let n = n0; n <= n1; n += step) g.lineTo(X(n / 50), y - score[i][n] / 255 * H);
      g.lineTo(X(n1 / 50), y); g.fill(); g.globalAlpha = 1;
    }
    g.fillStyle = '#e5e8ec'; g.fillRect(0, B[0], w, 1); g.fillRect(0, C[0], w, 1);
    const curIdx = barIndexAt(t + .001), cur = curIdx >= 0 ? bars[curIdx] : null, inside = cur && t < cur.止, beat = inside ? cur.拍.findLastIndex(s => s <= t + .001) : -1;
    for (let bi = bi0; bi <= bi1; bi++) {
      const b = bars[bi];
      if (b.止 <= a || b.起 >= z) continue;
      const x = X(b.起), W = (b.止 - b.起) * pps, y = C[0] + 12, H = C[1] - 24, onBar = inside && b === cur;
      g.fillStyle = onBar ? INK : b.疑 ? '#fef3c7' : '#f1f5f9'; g.beginPath(); g.roundRect(x + 2, y, W - 4, H, 8); g.fill();
      g.fillStyle = onBar ? '#fff' : INK; g.font = `600 ${Math.min(26, H * .4)}px "Segoe UI", sans-serif`; g.textAlign = 'left'; g.textBaseline = 'middle'; g.fillText(b.号, x + 14, y + H * .36);
      const top = inTop(b.起) ?? tops.find(([ta, tz]) => tz === b.起), note = [parts.find(p => p.头 === b)?.名, top && top[0] === b.起 && '高潮开始', top && top[1] === b.起 && '高潮结束', b.变 >= 3 && '音乐变了', b.疑 && '不放心', !b.疑 && b.拍均分 && '拍是均分的'].filter(Boolean).join('，');
      if (note && W > 124) {
        const tw = g.measureText(b.号).width; g.font = '13px "Microsoft YaHei UI", sans-serif'; g.fillStyle = onBar ? '#ffffffb0' : '#6f7a80';
        if (!onBar && (top && top.includes(b.起) || b.变 >= 3)) g.fillStyle = top && top.includes(b.起) ? TOP : BLUE;
        g.fillText(note, x + 24 + tw, y + H * .36 + 1);
      }
      b.拍.forEach((s, i) => { g.beginPath(); g.arc(X(s) + 14, y + H * .76, onBar && i === beat ? 6.500 : 4, 0, 7); g.fillStyle = onBar && i === beat ? (i ? '#fff' : '#ff6b57') : onBar ? '#ffffff55' : i ? '#b3bcc0' : '#e5a79e'; g.fill(); });
    }
    for (const r of S.重音) if (r.秒 > a && r.秒 < z) { const x = X(r.秒); g.fillStyle = INK; g.beginPath(); g.moveTo(x - 7, 2); g.lineTo(x + 7, 2); g.lineTo(x, 13); g.fill(); g.font = '12px "Microsoft YaHei UI"'; g.textAlign = 'left'; g.textBaseline = 'top'; g.fillText('只响一次的重音', x + 10, 2); }
    // 多元素同框卡点：二分只扫当前视野 [a, z]，零临时数组分配
    let activeHit = hoverHit;
    const hStart = lowerBound(validHits, a, h => h.秒);
    const yBase = A[0] + A[1] - 8;
    for (let hi = hStart; hi < validHits.length; hi++) {
      const h = validHits[hi];
      if (h.秒 >= z) break;
      const x = X(h.秒), ps = h._ps, colors = h._colors, match = hitMatch(h);
      if (!activeHit && Math.abs(h.秒 - t) < .09 && match) activeHit = h;
      g.globalAlpha = match ? (h.抢 >= 4.5 ? .95 : .78) : .18;
      g.fillStyle = '#1b222655'; g.fillRect(x - .5, yBase - ps.length * 9 - 2, 1, ps.length * 9 + 4);
      for (let idx = 0; idx < ps.length; idx++) {
        const cy = yBase - idx * 9, rad = idx === 0 ? 4 : 3.2;
        g.beginPath(); g.arc(x, cy, rad, 0, 7); g.fillStyle = colors[idx]; g.fill();
        if (ps.length > 1 || idx === 0) { g.lineWidth = 1; g.strokeStyle = '#fff'; g.stroke(); }
      }
    }
    g.globalAlpha = 1;
    const tipHit = hoverHit && hoverHit.秒 > a && hoverHit.秒 < z ? hoverHit : (activeHit && activeHit.秒 > a && activeHit.秒 < z ? activeHit : null);
    if (tipHit) {
      const txt = tipHit._txt;
      g.font = '600 12px "Microsoft YaHei UI", sans-serif';
      const tw = g.measureText(txt).width + 14, px = Math.max(6, Math.min(w - tw - 6, X(tipHit.秒) - tw / 2)), py = Math.max(4, yBase - tipHit._ps.length * 9 - 20);
      g.fillStyle = '#1b2226e6'; g.beginPath(); g.roundRect(px, py, tw, 20, 4); g.fill();
      g.fillStyle = '#fff'; g.textAlign = 'left'; g.textBaseline = 'middle'; g.fillText(txt, px + 7, py + 10);
    }
    g.fillStyle = RED; g.fillRect(x0 - 1, 0, 2, h); g.beginPath(); g.moveTo(x0 - 7, 0); g.lineTo(x0 + 7, 0); g.lineTo(x0, 9); g.fill();
    if (!layers.length) {
      const curMapPx = t / end * M.w, curWinA = a / end * M.w;
      if (mapDirty || Math.abs(curMapPx - lastMapPx) >= 0.5 || Math.abs(curWinA - lastMapWinA) >= 0.5) {
        mapDirty = false; lastMapPx = curMapPx; lastMapWinA = curWinA;
        M.g.clearRect(0, 0, M.w, M.h); M.g.drawImage(base, 0, 0, M.w, M.h);
        M.g.fillStyle = '#1b22261c'; M.g.fillRect(curWinA, 0, (z - a) / end * M.w, M.h - 18);
        M.g.fillStyle = RED; M.g.fillRect(curMapPx - 1, 0, 2, M.h - 18);
      }
    } else {
      const mg = M.g, mw = M.w, mh = M.h, mx0 = mw * .38, mX = s => mx0 + (s - t) * pps, ma = t - mx0 / pps, mz = t + (mw - mx0) / pps, mH = mh - 18, mY = 24;
      mg.clearRect(0, 0, mw, mh);
      const mbi0 = Math.max(0, barIndexAt(ma)), mbi1 = Math.min(bars.length - 1, lowerBound(bars, mz, b => b.起));
      for (let bi = mbi0; bi <= mbi1; bi++) {
        const b = bars[bi];
        if (b.止 <= ma || b.起 >= mz) continue;
        if (b.疑) { mg.fillStyle = '#f5b83b66'; mg.fillRect(mX(b.起), mY, (b.止 - b.起) * pps, mH - mY); }
      }
      for (const [ta, tz] of tops) if (tz !== null && tz > ma && ta < mz) { mg.fillStyle = '#8b2fb82e'; mg.fillRect(mX(ta), mY, (tz - ta) * pps, mH - mY); }
      for (let bi = mbi0; bi <= mbi1; bi++) {
        const b = bars[bi];
        if (b.止 <= ma || b.起 >= mz) continue;
        b.拍.forEach((s, i) => { mg.fillStyle = i ? '#1b222618' : '#c8321f55'; mg.fillRect(mX(s) - (i ? .5 : 1), mY, i ? 1 : 2, mH - mY); });
      }
      layers.forEach((lx, n) => {
        const [y0, y, name] = trackY[n], hh = y - y0;
        mg.fillStyle = '#e8ecee'; mg.fillRect(0, y, mw, 1);
        mg.fillStyle = on.size && !on.has(n) ? '#d3d9dc' : lx.属于 ? '#b3bcc1' : '#8a959b';
        mg.beginPath(); mg.moveTo(mX(Math.max(0, Math.floor(ma * 20) / 20)), y);
        const k0 = Math.max(0, Math.floor(ma * 20)), k1 = Math.min(lx.响.length - 1, Math.ceil(mz * 20));
        for (let k = k0; k <= k1; k++) mg.lineTo(mX(k / 20), y - Math.sqrt(lx.响[k] ?? 0) * (hh - 3));
        mg.lineTo(mX(k1 / 20), y); mg.fill();
        const lh = layerHitsMap.get(name) ?? [];
        const lStart = lowerBound(lh, ma, h => h.秒);
        mg.globalAlpha = on.size && !on.has(n) ? .2 : .95;
        mg.fillStyle = hitColor(name);
        for (let hi = lStart; hi < lh.length; hi++) {
          const h = lh[hi];
          if (h.秒 >= mz) break;
          const hx = mX(h.秒);
          mg.fillRect(hx - 1, y0 + 3, 2, hh - 4);
          mg.beginPath(); mg.arc(hx, y0 + 4.5, 3, 0, 7); mg.fill();
        }
        mg.globalAlpha = 1;
      });
      mg.font = '600 12px "Segoe UI", sans-serif';
      for (let bi = mbi0; bi <= mbi1; bi++) {
        const b = bars[bi];
        if (b.止 <= ma || b.起 >= mz) continue;
        const bx = mX(b.起);
        if (b.变 >= 3) { mg.fillStyle = BLUE; mg.fillRect(bx - 1, mY, 2, mH - mY + 3); }
        mg.fillStyle = b.变 >= 3 ? BLUE : '#6f7a80'; mg.textAlign = 'left'; mg.textBaseline = 'bottom';
        mg.fillText(`第 ${b.号} 小节`, bx + 4, mh - 2);
      }
      for (const p of parts) {
        if (p.止 <= ma || p.起 >= mz) continue;
        const px = Math.max(0, mX(p.起) + 1), px2 = Math.min(mw, mX(p.止) - 1), pw = px2 - px, hot = p.名 === '副歌';
        if (pw < 4) continue;
        mg.fillStyle = hot ? INK : '#e6eaec'; mg.beginPath(); mg.roundRect(px, 0, pw, mY - 4, 4); mg.fill();
        mg.fillStyle = hot ? '#fff' : '#58636a'; mg.textAlign = 'left'; mg.textBaseline = 'middle';
        if (mg.measureText(p.名).width < pw - 8) mg.fillText(p.名, px + 7, (mY - 4) / 2);
      }
      mg.fillStyle = RED; mg.fillRect(mx0 - 1, 0, 2, mH);
      if (mapHit && mapHit.h.秒 > ma && mapHit.h.秒 < mz) {
        const mx = mX(mapHit.h.秒), txt = `${mapHit.层} · ${mapHit.h.位置} · ${elemVal(mapHit.h, mapHit.层)}`;
        mg.font = '600 12px "Microsoft YaHei UI", sans-serif';
        const tw = mg.measureText(txt).width + 12, px = Math.max(4, Math.min(mw - tw - 4, mx - tw / 2)), py = Math.max(2, mapHit.y0 - 20);
        mg.fillStyle = '#1b2226e6'; mg.beginPath(); mg.roundRect(px, py, tw, 18, 4); mg.fill();
        mg.fillStyle = '#fff'; mg.textAlign = 'left'; mg.textBaseline = 'middle'; mg.fillText(txt, px + 6, py + 9);
      }
    }
    // DOM 脏值缓存：只有文字或位置真的变化才写 DOM，并彻底移除 60Hz 的 document.body.dataset 写入
    const nextBar = inside ? String(cur.号) : '–';
    if (uiCache.bar !== nextBar) { uiCache.bar = nextBar; barEl.textContent = nextBar; }
    if (uiCache.beat !== beat) {
      uiCache.beat = beat;
      for (let i = 0; i < dotEls.length; i++) dotEls[i].classList.toggle('on', i === beat);
    }
    const nextClock = `${clock(t)} / ${clock(end)}`;
    if (uiCache.clock !== nextClock) { uiCache.clock = nextClock; clockEl.textContent = nextClock; }
    const pct = end > 0 ? Math.max(0, Math.min(100, (t / end) * 100)).toFixed(2) + '%' : '0%';
    if (uiCache.pct !== pct) {
      uiCache.pct = pct;
      if (scrubFillEl) scrubFillEl.style.width = pct;
      if (scrubKnobEl) scrubKnobEl.style.left = pct;
    }
    const markLabel = next(here());
    if (uiCache.mark !== markLabel) {
      uiCache.mark = markLabel;
      markEl.textContent = markLabel;
      markEl.classList.toggle('marking', markLabel === '高潮到这里结束');
    }
    const showH = hoverHit ?? mapHit?.h;
    const nextSay = told ? told : showH ? showH._say : !inside ? '' : cur.疑 ? `第 ${cur.号} 小节不确定：${cur.疑}` : '';
    if (uiCache.say !== nextSay) { uiCache.say = nextSay; sayEl.textContent = nextSay; }
    if (insightOpen && activeInsightTab === 'lyrics' && lyricsList.length) {
      let li = -1;
      for (let i = 0; i < lyricsList.length; i++) {
        if (lyricsList[i].秒 <= t + 0.15) li = i;
        else break;
      }
      if (li !== lastLyricIdx) {
        const rowsEl = $('panel-lyrics')?.querySelectorAll('.lyric-row');
        if (rowsEl) {
          if (lastLyricIdx >= 0 && rowsEl[lastLyricIdx]) rowsEl[lastLyricIdx].classList.remove('now');
          if (li >= 0 && rowsEl[li]) {
            rowsEl[li].classList.add('now');
            if (src || streaming) rowsEl[li].scrollIntoView({ block: 'nearest' });
          }
        }
        lastLyricIdx = li;
      }
    }
  }
  const drag = (c, f) => { c.onpointerdown = e => { c.setPointerCapture(e.pointerId); const was = !!(src || streaming); if (was) stop(); const move = f(e); c.onpointermove = move; c.onpointerup = c.onpointercancel = () => { c.onpointermove = c.onpointerup = c.onpointercancel = null; if (was) play(); }; }; };
  // Header master progress bar: effortless click or drag to jump ANYWHERE in the song!
  const scrubEl = $('scrubber');
  if (scrubEl) {
    drag(scrubEl, e => {
      const tr = $('scrubTrack');
      const go = ev => {
        const r = tr.getBoundingClientRect();
        const frac = Math.max(0, Math.min(1, (ev.clientX - r.left) / Math.max(1, r.width)));
        seek(frac * end);
      };
      go(e);
      return go;
    });
  }
  drag(map, e => {
    if (!layers.length) { const go = ev => seek((ev.clientX - map.getBoundingClientRect().left) / M.w * end); go(e); return go; }
    const x = e.clientX, t = at; return ev => seek(t - (ev.clientX - x) / pps);
  });
  const wheelDelta = e => (Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY);
  map.onwheel = e => {
    if (e.shiftKey) {
      e.preventDefault();
      const spanScale = layers.length ? pps : Math.max(1, M.w / end);
      seek(now() + wheelDelta(e) / spanScale);
      return;
    }
    if (!layers.length && !e.ctrlKey) return;
    e.preventDefault();
    pps = Math.max(20, Math.min(900, pps * Math.exp(-e.deltaY / 600)));
    draw();
  };
  map.onpointermove = e => {
    if (e.buttons || !trackY.length || !validHits.length) return;
    const r = map.getBoundingClientRect(), my = e.clientY - r.top, mx = e.clientX - r.left;
    const tr = trackY.find(([y0, y1]) => my >= y0 && my <= y1);
    let best = null, bd = 12 / pps;
    if (tr) {
      const t = now(), x0 = r.width * .38, s = t + (mx - x0) / pps, name = tr[2];
      const lh = layerHitsMap.get(name) ?? [];
      for (let hi = lowerBound(lh, s - bd, h => h.秒); hi < lh.length && lh[hi].秒 <= s + bd; hi++) {
        const h = lh[hi], d = Math.abs(h.秒 - s);
        if (d < bd) { bd = d; best = { h, 层: name, y0: tr[0] }; }
      }
    }
    if (best?.h !== mapHit?.h || best?.层 !== mapHit?.层) { mapHit = best; if (!src && !streaming) draw(); }
  };
  map.onpointerleave = () => { if (mapHit) { mapHit = null; if (!src && !streaming) draw(); } };
  drag(zoom, e => { const x = e.clientX, t = at; return ev => seek(t - (ev.clientX - x) / pps); });
  zoom.onpointermove = e => {
    if (e.buttons || !validHits.length) return;
    const r = zoom.getBoundingClientRect(), t = now(), x0 = r.width * .38, s = t + (e.clientX - r.left - x0) / pps;
    let best = null, bd = 12 / pps;
    for (let hi = lowerBound(validHits, s - bd, h => h.秒); hi < validHits.length && validHits[hi].秒 <= s + bd; hi++) {
      const h = validHits[hi], d = Math.abs(h.秒 - s);
      if (d < bd) { bd = d; best = h; }
    }
    if (best !== hoverHit) { hoverHit = best; if (!src && !streaming) draw(); }
  };
  zoom.onpointerleave = () => { if (hoverHit) { hoverHit = null; if (!src && !streaming) draw(); } };
  zoom.onwheel = e => {
    e.preventDefault();
    if (e.shiftKey) {
      seek(now() + wheelDelta(e) / pps);
      return;
    }
    pps = Math.max(30, Math.min(900, pps * Math.exp(-e.deltaY / 600)));
    draw();
  };
  onkeydown = e => {
    const tag = e.target?.tagName;
    if (/SELECT|TEXTAREA/.test(tag) || (tag === 'INPUT' && e.target.type !== 'range')) return;
    if (e.key === ' ') { e.preventDefault(); $('play').click(); return; }
    if (tag === 'INPUT') return;
    if (e.code === 'KeyN' && !e.ctrlKey) { nextDoubt(); return; }
    if (e.code === 'KeyG' && !e.repeat && !e.ctrlKey) { e.preventDefault(); void mark(); return; }
    const d = { ArrowLeft: -1, ArrowRight: 1 }[e.key]; if (!d) return;
    e.preventDefault(); const t = now(), i = bars.findLastIndex(b => b.起 <= t + .02); const k = d > 0 ? i + 1 : t - (bars[i]?.起 ?? 0) > .4 ? i : i - 1; if (bars[k]) seek(bars[k].起);
  };
  new ResizeObserver(resize).observe(zoom); onresize = resize;
  keysHelp([
    ['播放', [['播放 / 暂停', '空格'], ['上一小节 / 下一小节', '← / →'], ['标记高潮开始、结束', 'G'], ['跳到下一处待确认', 'N']]],
    ['看图', [['放大 / 缩小细节', '滚轮'], ['前后挪动', 'Shift+滚轮'], ['拖动定位', '按住拖']]],
    ['文件', [['打开别的歌', 'Ctrl+O'], ['查看快捷键', '?']]],
  ], $('side'));
  // 待确认的小节：点徽章一处一处跳过去，提示条会说为什么不放心
  const badge = $('doubts');
  function nextDoubt() {
    if (!doubtful.length) return;
    const t = now(), i = Math.max(0, doubtful.findIndex(b => b.起 > t + .02));   // 后面没有了就回到第一处
    seek(doubtful[i].起); badge.textContent = `待确认 ${i + 1}/${doubtful.length}`;
  }
  if (doubtful.length) {
    badge.hidden = false; badge.textContent = `${doubtful.length} 处待确认`;
    badge.title = `这几小节的重拍没把握：第 ${doubtful.map(b => b.号).join('、')} 小节。点一下跳到下一处（快捷键 N）`;
    badge.onclick = () => { badge.blur(); nextDoubt(); };
  }

  toast = say;
  for (const id of ['mark', 'tick', 'split', 'genTemplate']) gate($(id), '');
  document.body.classList.remove('booting');
  size();
  app = { steps: onSteps }; onSteps();
  if (!streamEl.paused) {   // 分析时就在听：接着放，不断；节拍器先关着，免得突然响起来
    tickOn = false; $('tick').setAttribute('aria-checked', 'false');
    void ctx.resume(); clearClicks(true); from = upto = at; streaming = true; loop();
  }
  const pic = document.createElement('canvas'), k = base.height / M.h; pic.width = 900; pic.height = 112;   // 列表里的封面：整首歌那条图
  pic.getContext('2d').drawImage(base, 0, 0, base.width, (M.h - 18) * k, 0, 0, 900, 112);
  get('layers').then(r => r.json()).then(got => got && showLayers(got)).catch(() => {});   // 以前拆过的，直接有
  card(`${clock(end)}，每分钟 ${Math.round(S.速度)} 拍，${bars.length} 小节`, pic, S.认);
}
