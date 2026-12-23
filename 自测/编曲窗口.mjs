// 静音的无头浏览器开着编曲窗口，AI 在旁边用命令行和改文件干活：窗口要自己跟上。
//   node 自测/编曲窗口.mjs [截图放哪]      要有 playwright，和装好的编曲环境（python 装.py）
import { spawn, spawnSync } from 'node:child_process';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import { mkdtempSync, mkdirSync, readFileSync, writeFileSync } from 'node:fs';
import os from 'node:os';
import path from 'node:path';
import assert from 'node:assert/strict';

const root = path.dirname(path.dirname(fileURLToPath(import.meta.url))), shots = process.argv[2];
let pw; for (const at of [import.meta.url, '/opt/node22/lib/node_modules/']) { try { pw ??= createRequire(at)('playwright'); } catch { } }
if (!pw) { console.error('缺 playwright：npm i -D playwright && npx playwright install chromium'); process.exit(2); }
if (shots) mkdirSync(shots, { recursive: true });
const PY = process.env.JSONSOUND_TEST_PYTHON || 'python', score = path.join(mkdtempSync(path.join(os.tmpdir(), '编曲窗口-')), '编曲.json');
const cli = (...a) => { const r = spawnSync(PY, [path.join(root, '编曲/编曲.py'), ...a, '--json'], { encoding: 'utf8' }); return { code: r.status, ...JSON.parse(r.stdout) }; };
const edit = f => { const d = JSON.parse(readFileSync(score, 'utf8')); f(d); writeFileSync(score, JSON.stringify(d)); };

assert.equal(cli('新', score).code, 0);
const srv = spawn(PY, ['-X', 'utf8', path.join(root, '编曲/界面.py'), score]); let err = ''; srv.stderr.on('data', d => { err += d; });
const url = await new Promise((ok, no) => { srv.stdout.on('data', d => { const m = String(d).match(/http:\S+/); if (m) ok(m[0]); }); srv.on('exit', c => no(new Error(`服务退出 ${c}\n${err}`))); });
const browser = await pw.chromium.launch({ args: ['--mute-audio'] });
const page = await browser.newPage({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 }), bad = [];
page.on('pageerror', e => bad.push(e.message));
const state = (re, ms = 40000) => page.waitForFunction(s => new RegExp(s).test(document.getElementById('state').textContent), re, { timeout: ms });
const trouble = re => page.waitForFunction(s => { const e = document.getElementById('trouble'); return !e.hidden && new RegExp(s).test(e.textContent); }, re, { timeout: 40000 });
const shot = async n => { if (shots) { await page.waitForTimeout(250); await page.screenshot({ path: path.join(shots, `${n}.png`) }); } };
try {
  await page.goto(url); await state('已出声'); console.log('过  开窗自动出声');
  await page.fill('#words', '主旋律太吵'); await page.click('#send');
  await page.waitForFunction(() => document.getElementById('list').textContent.includes('主旋律太吵')); await shot('1_人留言');
  const note = cli('留言', score).留言[0]; assert.equal(note.话, '主旋律太吵'); console.log('过  AI 读到留言');

  const t0 = Date.now(); edit(d => { d.混音.主旋律 = -6; d.速度 = 100; });
  await page.waitForFunction(() => document.getElementById('bpmInput').value === '100'); const seen = Date.now() - t0;
  await state('重渲中|重出中'); await state('已出声'); console.log(`过  AI 改谱，窗口 ${seen} 毫秒看到，${Date.now() - t0} 毫秒换上新声音`);
  assert.equal(cli('留言', score, '--删', note.号).code, 0);
  await page.waitForFunction(() => !document.getElementById('list').textContent.includes('主旋律太吵')); console.log('过  AI 删掉留言，窗口跟着没了');

  const good = readFileSync(score, 'utf8');
  writeFileSync(score, good.replace('圆低音', '圆底音')); await trouble('谱有错 层\\[2\\].乐器.*圆低音');
  assert.ok(await page.locator('#wait').isHidden(), '上一版的画面还在');
  for (const width of [1440, 1000]) {      // 错误要看得全，不靠悬停
    await page.setViewportSize({ width, height: 900 });
    const t = await page.evaluate(() => { const e = document.getElementById('trouble'); return e && !e.hidden ? { 字: e.textContent, 全: e.scrollWidth <= e.clientWidth + 1 && e.scrollHeight <= e.clientHeight + 1 } : null; });
    assert.ok(t?.全 && /层\[2\]\.乐器.*没有音色.*是不是想写"圆低音"/.test(t.字), `${width} 宽时看不全错误：${JSON.stringify(t)}`);
  }
  await page.setViewportSize({ width: 1440, height: 900 }); await shot('2_谱改错了');
  writeFileSync(score, good.slice(0, -3)); await trouble('谱有错 第 \\d+ 行'); assert.ok(await page.locator('#wait').isHidden());
  writeFileSync(score, good); await state('已出声'); assert.ok(await page.locator('#trouble').isHidden()); console.log('过  谱写坏：留着上一版，说清哪个字段；改回来就好');

  edit(d => { d.混音.主旋律 = -3; }); assert.equal(cli('做', score).code, 0); await state('已出声');
  console.log('过  AI 和窗口同时出声，两边都成');
  assert.deepEqual(bad, [], '页面报错');
} catch (e) { process.exitCode = 1; console.log(`没过\n${e.stack}\n${err}\n状态：${await page.locator('#state').textContent()}`); await shot('没过'); }
finally { await browser.close(); srv.kill(); }
