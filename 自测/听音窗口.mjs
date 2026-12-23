// 在静音的无头浏览器里把听音窗口走一遍：分析中、完成、失败、重试，加上播放、标记、拆层、徽章。
//   node 自测/听音窗口.mjs [截图放哪]      要有 playwright；Python 用 JSONSOUND_TEST_PYTHON 指定（要有 numpy、ffmpeg）
import { spawn } from 'node:child_process';
import { createRequire } from 'node:module';
import { fileURLToPath } from 'node:url';
import { mkdirSync } from 'node:fs';
import path from 'node:path';
import assert from 'node:assert/strict';

const here = path.dirname(fileURLToPath(import.meta.url)), shots = process.argv[2];
let pw; for (const at of [import.meta.url, '/opt/node22/lib/node_modules/']) { try { pw ??= createRequire(at)('playwright'); } catch { } }
if (!pw) { console.error('缺 playwright：npm i -D playwright && npx playwright install chromium'); process.exit(2); }
if (shots) mkdirSync(shots, { recursive: true });

async function serve(...args) {
  const p = spawn(process.env.JSONSOUND_TEST_PYTHON || 'python', ['-X', 'utf8', path.join(here, '假听音.py'), ...args]);
  let err = ''; p.stderr.on('data', d => { err += d; });
  const url = await new Promise((ok, no) => { p.stdout.on('data', d => { const m = String(d).match(/http:\S+/); if (m) ok(m[0]); }); p.on('exit', c => no(new Error(`服务退出 ${c}\n${err}`))); });
  return { url, stop: () => p.kill() };
}
const browser = await pw.chromium.launch({ args: ['--mute-audio'] });
async function scene(name, args, f) {
  const s = await serve(...args), page = await browser.newPage({ viewport: { width: 1440, height: 900 }, deviceScaleFactor: 2 }), bad = [];
  page.on('pageerror', e => bad.push(e.message));
  const is = (how, text) => page.waitForFunction(([h, t]) => { const x = document.getElementById('status'); return x.dataset.is === h && x.textContent.includes(t); }, [how, text], { timeout: 30000 });
  const shot = async n => { if (shots) { await page.waitForTimeout(250); await page.screenshot({ path: path.join(shots, `${n}.png`) }); } };
  try { await page.goto(s.url); await f({ page, is, shot, $: id => page.locator(id) }); assert.deepEqual(bad, [], '页面报错'); console.log(`过  ${name}`); }
  catch (e) { process.exitCode = 1; console.log(`没过  ${name}\n${e.stack}`); await shot(`没过_${name}`); }
  finally { await page.close(); s.stop(); }
}

await Promise.all([
  scene('分析中 → 完成', ['--等', '2.5'], async ({ page, is, shot, $ }) => {
    await is('run', '2/5 认拍子和重拍');
    assert.equal(await $('#name').textContent(), '假数据示例歌', '分析时就看得到歌名');
    assert.ok(await $('#laneHold').isVisible(), '轨道有占位');
    for (const id of ['#mark', '#tick', '#split', '#genTemplate']) assert.equal(await $(id).getAttribute('aria-disabled'), 'true', id);
    await $('#split').click({ force: true });
    assert.match(await $('#say').textContent(), /算完才能用/, '点灰按钮会说为什么');
    await $('#play').click();
    await page.waitForFunction(() => document.getElementById('play').ariaLabel === '停');
    await shot('1_分析中');
    await page.waitForFunction(() => !document.body.classList.contains('booting')); await is('run', '4/5 认段落和风格');
    assert.equal(await $('#play').getAttribute('aria-label'), '停', '分析完接手时播放不断');
    assert.equal(await $('#split').getAttribute('aria-disabled'), null);
    assert.equal(await $('#genTemplate').getAttribute('aria-disabled'), 'true', '模板要等段落');
    await is('ok', '分析完成'); await shot('2_完成');
    await page.waitForFunction(() => document.getElementById('status').hidden, null, { timeout: 5000 });
    assert.equal(await $('#genTemplate').getAttribute('aria-disabled'), null);
    await $('#play').click();
    // 徽章：一处一处跳，跳完回到头
    assert.equal(await $('#doubts').textContent(), '5 处待确认');
    const bars = []; for (let i = 0; i < 6; i++) { await $('#doubts').click(); await page.waitForTimeout(60); bars.push(+(await $('#bar').textContent())); }
    assert.equal(new Set(bars).size, 5); assert.equal(bars[0], bars[5]);
    assert.match(await $('#say').textContent(), /不确定/);
    // 标记：先说在存，存好才说已存；存不上要退回去
    await $('#mark').click(); await page.waitForFunction(() => /已存/.test(document.getElementById('say').textContent));
    await page.route('**/marks*', r => r.abort()); await $('#mark').click();
    await page.waitForFunction(() => /没存上/.test(document.getElementById('say').textContent));
  }),
  scene('认拍子失败 → 重试 → 完成', ['--等', '1', '--坏', '拍子'], async ({ is, shot, $ }) => {
    await is('bad', '没成：认拍子和重拍');
    assert.match(await $('#failWhy').textContent(), /故意让「拍子」失败/);
    await shot('3_失败');
    await $('#failRetry').click(); await is('run', '认拍子和重拍'); await shot('4_重试中');
    await is('ok', '分析完成'); assert.ok(!(await $('#fail').isVisible()));
  }),
  scene('段落、歌词失败不挡别的，重试能好', ['--等', '1', '--坏', '段落', '--坏', '歌词'], async ({ page, is, shot, $ }) => {
    await is('bad', '认段落和风格、认歌词'); await shot('5_只有段落歌词没成');
    assert.ok(!(await $('#laneHold').isVisible()), '图照样能看');
    await $('.insight-tab[data-tab=lyrics]').click(); assert.match(await $('#panel-lyrics').textContent(), /没认出来/);
    await $('#retry').click(); await is('ok', '分析完成');
    await page.waitForFunction(() => document.querySelectorAll('.lyric-row').length > 10);
  }),
  scene('拆层失败 → 再点一次能成', ['--等', '1', '--坏', '拆层'], async ({ page, is, $ }) => {
    await is('ok', '分析完成'); await $('#split').click();
    assert.match(await $('#split').textContent(), /正在拆 0:0/);
    await page.waitForFunction(() => /没拆成，再试一次/.test(document.getElementById('split').textContent));
    await $('#split').click(); await page.waitForFunction(() => document.querySelectorAll('#rows button').length === 4, null, { timeout: 20000 });
  }),
]);
await browser.close();
