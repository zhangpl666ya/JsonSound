// 页面在 JsonSound.exe 里时才有的：回到列表、打开别的文件（Ctrl+O、拖进来）、导出时别让窗口关掉、交一张封面给列表、统一错误恢复出口
const host = window.chrome?.webview;
const leaveHooks = [];
export const onLeave = fn => { if (typeof fn === 'function') leaveHooks.push(fn); };
const runLeave = () => { for (const fn of leaveHooks) { try { fn(); } catch { } } };
export const goHome = () => {
  runLeave();
  if (host) host.postMessage('home');
  else if (history.length > 1) history.back();
  else location.href = '/';
};
export const pickOther = () => {
  if (host) host.postMessage('open');
  else location.reload();
};
export const busy = on => host?.postMessage(on ? 'busy' : 'idle');
/** 拍号格式：优先读谱里的 拍号 / 拍号分母 / 分母，否则 6/9/12 拍按 /8、其余按 /4 */
export function timeSig(meter, meta) {
  if (typeof meta?.拍号 === 'string' && meta.拍号.includes('/')) return meta.拍号;
  const num = Number(meter) || 4;
  const rawDen = Number(meta?.拍号分母 ?? meta?.分母 ?? meta?.denominator);
  const den = Number.isFinite(rawDen) && rawDen > 0 ? rawDen : ([6, 9, 12].includes(num) ? 8 : 4);
  return `${num}/${den}`;
}
/** 列表里这个文件显示什么：一句话，和画好封面的 canvas（不给就留着原来的）。认：内容的记号，同一首歌换了地方，列表里还是一行 */
export const card = (说, pic, 认) => host?.postMessage({ 说, ...(认 && { 认 }), ...(pic && { 图: pic.toDataURL('image/png') }) });

/** 统一错误态卡片：提供清晰说明与明确出口按钮（返回列表 / 换一首 / 重试），绝不让用户卡在死胡同 */
export function showError(title, detail, kind = '听音') {
  const wait = document.getElementById('wait');
  if (!wait) return;
  wait.className = 'bad';
  wait.hidden = false;
  const cardEl = document.createElement('div');
  cardEl.className = 'wait-card';
  cardEl.setAttribute('role', 'alert');

  const icon = document.createElement('div');
  icon.className = 'wait-icon';
  icon.innerHTML = '<svg viewBox="0 0 24 24"><circle cx="12" cy="12" r="9"/><line x1="12" y1="8" x2="12" y2="12"/><circle cx="12" cy="16" r="0.6" fill="currentColor"/></svg>';

  const heading = document.createElement('h2');
  heading.className = 'wait-title';
  heading.textContent = title || '暂时无法打开';

  const msg = document.createElement('div');
  msg.className = 'wait-detail';
  msg.textContent = detail || '请检查文件格式或重新选择一首音频。';

  const acts = document.createElement('div');
  acts.className = 'wait-actions';

  const btnHome = document.createElement('button');
  btnHome.className = 'main';
  btnHome.textContent = '返回列表';
  btnHome.onclick = goHome;

  const btnOther = document.createElement('button');
  btnOther.className = 'secondary';
  btnOther.textContent = kind === '编曲' ? '打开其他工程' : '换一首';
  btnOther.onclick = pickOther;

  const btnRetry = document.createElement('button');
  btnRetry.className = 'secondary';
  btnRetry.textContent = '重试';
  btnRetry.onclick = () => location.reload();

  acts.append(btnHome, btnOther, btnRetry);
  cardEl.append(icon, heading, msg, acts);
  wait.replaceChildren(cardEl);
}

if (host) {
  for (const b of document.querySelectorAll('.home')) { b.hidden = false; b.onclick = goHome; }
  addEventListener('keydown', e => { if (e.ctrlKey && e.key.toLowerCase() === 'o') { e.preventDefault(); pickOther(); } });
  addEventListener('dragover', e => e.preventDefault());
  addEventListener('drop', e => { e.preventDefault(); if (e.dataTransfer.files.length) { runLeave(); host.postMessageWithAdditionalObjects('drop', e.dataTransfer.files); } });
}

/** 快捷键面板：按 ? 打开、Esc 或点空白关掉。groups: [[分组名, [[说明, '键+键'], …]], …] */
export function keysHelp(groups, anchor) {
  const open = () => {
    if (document.getElementById('keysHelp')) return;
    const back = document.createElement('div');
    back.id = 'keysHelp';
    back.setAttribute('role', 'dialog');
    back.setAttribute('aria-modal', 'true');
    back.setAttribute('aria-label', '快捷键');
    const box = document.createElement('div');
    box.className = 'keys-card';
    const head = document.createElement('div');
    head.className = 'keys-head';
    const t = document.createElement('b'); t.textContent = '快捷键';
    const x = document.createElement('button'); x.textContent = '×'; x.setAttribute('aria-label', '关闭快捷键面板');
    head.append(t, x);
    box.append(head);
    for (const [name, rows] of groups) {
      const h = document.createElement('h3'); h.textContent = name; box.append(h);
      for (const [what, keys] of rows) {
        const row = document.createElement('div'); row.className = 'keys-row';
        const a = document.createElement('span'); a.textContent = what;
        const b = document.createElement('span');
        for (const k of keys.split(' / ')) {
          if (b.childNodes.length) b.append(document.createTextNode(' / '));
          k.split('+').forEach((part, i) => {
            if (i) b.append(document.createTextNode('+'));
            const kb = document.createElement('kbd'); kb.textContent = part; b.append(kb);
          });
        }
        row.append(a, b); box.append(row);
      }
    }
    const foot = document.createElement('div'); foot.className = 'keys-foot'; foot.textContent = '随时按 ? 再看一次';
    box.append(foot);
    back.append(box);
    const prev = document.activeElement;
    const close = () => { back.remove(); removeEventListener('keydown', onKey, true); prev?.focus?.(); };
    // 面板开着时，键盘只管关面板，不让空格等漏到底下去播放
    const onKey = e => {
      if (e.key === 'Tab') return;
      e.stopPropagation();
      if (['Escape', '?', ' ', 'Enter'].includes(e.key)) { e.preventDefault(); close(); }
    };
    back.onpointerdown = e => { if (e.target === back) close(); };
    x.onclick = close;
    addEventListener('keydown', onKey, true);
    document.body.append(back);
    x.focus();
  };
  addEventListener('keydown', e => {
    const tag = e.target?.tagName;
    if (/INPUT|SELECT|TEXTAREA/.test(tag) || e.target?.isContentEditable) return;
    if (e.key === '?' && !e.ctrlKey && !e.metaKey) { e.preventDefault(); open(); }
  });
  if (anchor) {
    const btn = document.createElement('button');
    btn.type = 'button';
    btn.className = 'keys-btn';
    btn.textContent = '?';
    btn.title = '快捷键（?）';
    btn.setAttribute('aria-label', '查看快捷键');
    btn.onclick = open;
    anchor.append(btn);
  }
  return open;
}
