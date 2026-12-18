import { busy, card, keysHelp, onLeave, showError, timeSig } from './程序.js';
const $ = id => document.getElementById(id), key = new URLSearchParams(location.search).get('k'), api = p => `/${p}${p.includes('?') ? '' : '?'}k=${key}`;
const INK = '#111827', RED = '#dc2626', BLUE = '#2563eb', TOP = '#7c3aed', ICON = { play: '<svg viewBox="0 0 24 24"><path d="M7 4.500v15l13-7.500z"/></svg>', stop: '<svg viewBox="0 0 24 24"><path d="M6 5h4.500v14H6zM13.500 5H18v14h-4.500z"/></svg>' };
const aliveEs = new EventSource(api('alive'));
onLeave(() => { try { aliveEs.close(); } catch { } });
const get = async p => { const r = await fetch(api(p)); if (!r.ok) throw new Error(await r.text()); return r; };
const clock = t => `${Math.floor(t / 60)}:${String(Math.floor(t % 60)).padStart(2, '0')}`;

try { await main(); } catch (e) { showError('这首歌暂时无法解析', e?.message || '音频可能没有稳定节拍或格式不受支持。', '听音'); throw e; }

async function main() {
  const [S, rawBuf] = await Promise.all([get('state').then(r => r.json()), get('data').then(r => r.arrayBuffer())]);
  const raw = new Uint8Array(rawBuf);
  const ctx = new AudioContext();
  let end = S.时长 || S.小节.at(-1)?.止 || 1;
  // 整首直接走流式 <audio>（零 46MB 二次下载、零 100MB PCM 解码卡顿）；只有真正点分轨时才按需解码该分轨
  const streamEl = new Audio(api('song')); streamEl.preload = 'auto';
  streamEl.addEventListener('loadedmetadata', () => {
    if (Number.isFinite(streamEl.duration) && streamEl.duration > 0) end = streamEl.duration;
  }, { once: true });
  const [bands, cols] = S.图, bars = S.小节, meter = S.每小节拍, beats = bars.flatMap(b => b.拍.map((t, i) => ({ t, first: i === 0 })));
  if (!bars?.length) throw new Error('没有检测到稳定的小节与节拍，可能是纯人声、环境音效或无节奏片段。');
  const score = [0, 1].map(i => raw.subarray(bands * cols + i * S.分长, bands * cols + (i + 1) * S.分长));
  const sig = timeSig(meter, S);
  const doubt = bars.filter(b => b.疑).length;
  document.title = `听音 · ${S.名}`;
  $('name').textContent = $('name').title = S.名;
  $('facts').textContent = `${Math.round(S.速度)} BPM · ${sig} 拍 · ${bars.length} 小节`;
  if (S.提醒) { $('facts').textContent = S.提醒; $('facts').className = 'warn'; }
  $('cap2').textContent = `灰峰普通拍 · 红峰重拍（${S.听到拍} 拍）`;
  $('cap3').textContent = doubt ? `${bars.length} 小节（${doubt} 处标记待确认）` : `${bars.length} 小节 · ${sig} 网格`;
  $('dots').innerHTML = '<i></i>'.repeat(meter);
  const dotEls = [...$('dots').children];
  $('play').innerHTML = ICON.play;
  $('wait').hidden = true;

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
  let at = bars[0].起 > 3 ? bars[0].起 - 1 : 0, src = null, t0 = 0, from = 0, bus = null, upto = 0, streaming = false;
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
  function play() {
    void ctx.resume();
    if (at >= end - .05) at = 0;
    clearClicks(true);
    from = upto = at;
    if (!on.size) {
      streaming = true; src = null;
      streamEl.currentTime = at;
      void streamEl.play().catch(() => {});
    } else {
      streaming = false;
      t0 = ctx.currentTime + .06; src = voices(t0, at);
    }
    $('play').innerHTML = ICON.stop; $('play').ariaLabel = '停'; loop();
  }
  function stop() {
    if (!src && !streaming) return;
    at = now();
    if (streaming) { streaming = false; streamEl.pause(); }
    if (src) { const s = src; src = null; s.stop(0); }
    clearClicks(false);
    $('play').innerHTML = ICON.play; $('play').ariaLabel = '播放';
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
  const here = () => { const t = now() - ((src || streaming) ? .2 : 0); return t > last.止 - .3 * (last.止 - last.起) ? { 起: last.止, 号: last.号 + 1 } : near(t); };   // 边听边按，手总会慢一点；歌放完了就是结尾
  const inTop = t => tops.find(([a, z]) => t >= a - .01 && (z === null ? t < a + .01 : t < z - .01));
  const endAt = t => tops.find(([, z]) => z !== null && Math.abs(z - t) < .01);   // 结尾上不能再开始一段：标错了，就在原地去掉重标
  const next = b => (inTop(b.起) ? '去掉这段高潮' : endAt(b.起) ? '去掉这个结尾' : tops.some(([a, z]) => z === null && a < b.起) ? '高潮到这里结束' : '高潮从这里开始');
  async function mark() {
    const b = here(), was = tops, what = next(b), open = tops.find(x => x[1] === null);
    if (what === '去掉这段高潮') { const x = inTop(b.起); tops = tops.filter(y => y !== x); told = '这段高潮去掉了，已存'; }
    else if (what === '去掉这个结尾') { const x = endAt(b.起); tops = [...tops.filter(y => y !== x && y !== open), [x[0], null]]; told = `结尾去掉了，已存。这段从第 ${near(x[0]).号} 小节开始，到对的地方再按一下`; }
    else if (what === '高潮到这里结束') { tops = [...tops.filter(([a]) => a < open[0] || a >= b.起), [open[0], b.起]]; told = `高潮：第 ${near(open[0]).号} 小节到第 ${b.号 - 1} 小节，已存`; }
    else { if (b.起 >= last.止) return; tops = [...tops.filter(x => x !== open), [b.起, null]]; told = `高潮从第 ${b.号} 小节开始，已存。到结束的地方再按一下`; }
    size();
    try { const r = await fetch(api('marks'), { method: 'PUT', body: JSON.stringify(tops) }); if (!r.ok) throw 0; }
    catch { tops = was; told = '没存上。回到列表，再打开这首歌试试'; size(); }
    clearTimeout(timer); timer = setTimeout(() => { told = ''; draw(); }, 5000); draw();
  }
  $('mark').onclick = () => { $('mark').blur(); void mark(); };

  // ── 拆开的几层：点名字只听它，再点别的加进来，全点掉就是整首 ──
  async function showLayers(got) {
    layers = got; $('split').textContent = ''; $('rows').hidden = false;
    $('rows').replaceChildren(...layers.map((x, i) => { const b = document.createElement('button'); b.textContent = x.名; if (x.属于) { b.className = 'sub'; b.title = '从“其他”里再分出来的。不带“像”的是两个模型都这么认；带“像”的只当线索'; } b.onclick = () => { b.blur(); void pick(i); }; return b; }));
    rebuildHitIndex(hits);
    tellLayers(); size();
    get('hits').then(r => r.json()).then(gotHits => { if (Array.isArray(gotHits)) { rebuildHitIndex(gotHits); size(); } }).catch(() => {});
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
      wish = new Set(on); told = '这一层打不开。回到列表，再打开这首歌试试'; draw(); return;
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
    tellLayers(); size();
    get('hits').then(r => r.json()).then(gotHits => { if (Array.isArray(gotHits)) { rebuildHitIndex(gotHits); size(); } }).catch(() => {});
  }
  $('split').onclick = async () => {
    const b = $('split'); b.blur();
    if (layers.length) return pick(-1);
    b.disabled = true; b.textContent = '正在拆，一分半左右，可以先听着';
    busy(true);
    try { const r = await fetch(api('layers'), { method: 'POST' }), got = await r.json(); if (!r.ok || !Array.isArray(got)) throw new Error(got.错 ?? '没说原因'); await showLayers(got); }
    catch (e) { b.textContent = '这次没拆成'; b.title = e.message; }
    finally { busy(false); }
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
  let lyricsErr = '';
  let lyricsLoading = !Array.isArray(S.歌词);
  let arrData = S.编曲表 ?? null;
  let activeInsightTab = 'lyrics';
  let insightOpen = false;
  let lastLyricIdx = -1;
  let generatedTplPath = '';

  const el = (tag, cls, text) => { const n = document.createElement(tag); if (cls) n.className = cls; if (text !== undefined) n.textContent = text; return n; };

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
    size();
  }

  for (const btn of document.querySelectorAll('.insight-tab')) {
    btn.onclick = () => {
      const tab = btn.dataset.tab;
      if (insightOpen && activeInsightTab === tab) setInsightOpen(false);
      else setInsightOpen(true, tab);
    };
  }
  $('insightToggle').onclick = () => setInsightOpen(!insightOpen, activeInsightTab);

  function renderLyricsPanel() {
    const pane = $('panel-lyrics');
    if (!pane) return;
    $('lyricsCnt').textContent = lyricsList.length ? String(lyricsList.length) : '';
    if (lyricsLoading) {
      pane.replaceChildren(el('div', 'insight-empty', '正在识别歌词时间轴…'));
      return;
    }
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
      pane.replaceChildren(el('div', 'insight-empty', `风格与情绪暂不可用：${sectionState.错}`));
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

  get('sections').then(r => r.json()).then(p => {
    sectionState.loading = false;
    if (p.跳过) {
      sectionState.跳过 = true;
      sectionState.原因 = p.原因 || '';
      $('parts').textContent = '商业安全模式：已跳过非商用段落与风格模型';
      $('parts').title = p.原因 || '';
      renderMoodPanel();
      return;
    }
    if (p.错) {
      sectionState.错 = p.错;
      $('parts').textContent = '这次没认出主歌和副歌';
      $('parts').title = p.错;
      renderMoodPanel();
      return;
    }
    parts = (p.段 || []).map(x => ({ ...x, 头: near(x.起) }));
    sectionState.风格 = p.风格 || [];
    sectionState.情绪 = p.情绪 || null;
    $('parts').textContent = '副歌比较可信，别的名字常认错。点哪里跳到哪里';
    if (sectionState.风格.length && !S.提醒) $('facts').textContent += `，像${sectionState.风格.join('、')}`;
    renderMoodPanel();
    size();
  }).catch(() => {
    sectionState.loading = false;
    $('parts').textContent = '这次没认出主歌和副歌';
    renderMoodPanel();
  });

  if (!S.歌词) {
    get('lyrics').then(r => r.json()).then(d => {
      lyricsLoading = false;
      lyricsList = Array.isArray(d?.歌词) ? d.歌词 : [];
      lyricsErr = d?.错 || '';
      renderLyricsPanel();
    }).catch(() => {
      lyricsLoading = false;
      lyricsErr = '歌词识别暂不可用';
      renderLyricsPanel();
    });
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
      if (!res.好) { told = res.说 || '请手动打开编曲工程'; draw(); }
    } catch (e) {
      told = e?.message || '打开编曲失败'; draw();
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
      told = `已生成编曲模板并加入「编曲」最近列表：${res.目录}/编曲.json`;
      clearTimeout(timer); timer = setTimeout(() => { told = ''; draw(); }, 6000);
      draw();
    } catch (e) {
      told = `生成模板失败：${e?.message || '未知错误'}`;
      draw();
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
    if (e.code === 'KeyG' && !e.repeat && !e.ctrlKey) { e.preventDefault(); void mark(); return; }
    const d = { ArrowLeft: -1, ArrowRight: 1 }[e.key]; if (!d) return;
    e.preventDefault(); const t = now(), i = bars.findLastIndex(b => b.起 <= t + .02); const k = d > 0 ? i + 1 : t - (bars[i]?.起 ?? 0) > .4 ? i : i - 1; if (bars[k]) seek(bars[k].起);
  };
  new ResizeObserver(size).observe(zoom); onresize = size;
  keysHelp([
    ['播放', [['播放 / 暂停', '空格'], ['上一小节 / 下一小节', '← / →'], ['标记高潮开始、结束', 'G']]],
    ['看图', [['放大 / 缩小细节', '滚轮'], ['前后挪动', 'Shift+滚轮'], ['拖动定位', '按住拖']]],
    ['文件', [['打开别的歌', 'Ctrl+O'], ['查看快捷键', '?']]],
  ], $('side'));
  size(); $('play').focus();
  const pic = document.createElement('canvas'), k = base.height / M.h; pic.width = 900; pic.height = 112;   // 列表里的封面：整首歌那条图
  pic.getContext('2d').drawImage(base, 0, 0, base.width, (M.h - 18) * k, 0, 0, 900, 112);
  get('layers').then(r => r.json()).then(got => got && showLayers(got)).catch(() => {});   // 以前拆过的，直接有
  card(`${clock(end)}，每分钟 ${Math.round(S.速度)} 拍，${bars.length} 小节`, pic, S.认);
}
