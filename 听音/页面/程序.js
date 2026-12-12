// 页面在 听音.exe、改片.exe 里时才有的：回到列表、打开别的文件（Ctrl+O、拖进来）、导出时别让窗口关掉、交一张封面给列表
const host = window.chrome?.webview, open = () => host.postMessage('open');
const leaveHooks = [];
export const onLeave = fn => { if (typeof fn === 'function') leaveHooks.push(fn); };
const runLeave = () => { for (const fn of leaveHooks) { try { fn(); } catch { } } };
export const busy = on => host?.postMessage(on ? 'busy' : 'idle');
/** 列表里这个文件显示什么：一句话，和画好封面的 canvas（不给就留着原来的）。认：内容的记号，同一首歌换了地方，列表里还是一行 */
export const card = (说, pic, 认) => host?.postMessage({ 说, ...(认 && { 认 }), ...(pic && { 图: pic.toDataURL('image/png') }) });

if (host) {
  const home = () => { runLeave(); host.postMessage('home'); };
  for (const b of document.querySelectorAll('.home')) { b.hidden = false; b.onclick = home; }
  addEventListener('keydown', e => { if (e.ctrlKey && e.key.toLowerCase() === 'o') { e.preventDefault(); open(); } });
  addEventListener('dragover', e => e.preventDefault());
  addEventListener('drop', e => { e.preventDefault(); if (e.dataTransfer.files.length) { runLeave(); host.postMessageWithAdditionalObjects('drop', e.dataTransfer.files); } });
  const wait = document.getElementById('wait');   // 打不开时给个出路
  new MutationObserver(() => { if (wait.className === 'bad' && !wait.querySelector('button')) { const b = document.createElement('button'); b.className = 'main'; b.textContent = '回到列表'; b.onclick = home; wait.append(b); } }).observe(wait, { childList: true });
}
