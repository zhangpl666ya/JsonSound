# -*- coding: utf-8 -*-
"""听音窗口的后台：步骤推送、失败、重试。用 假听音.py，不用装模型、不放声音；要 numpy 和 ffmpeg。"""
import json, os, re, subprocess, sys, threading, time, unittest, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
NAMES = ['读取声音', '认拍子和重拍', '算频谱和响度', '认段落和风格', '认歌词']


class Window:
    def __init__(self, *args):
        self.p = subprocess.Popen([sys.executable, '-X', 'utf8', str(HERE / '假听音.py'), '--等', '0.3', *args], stdout=subprocess.PIPE, encoding='utf-8',
                                  env={**os.environ, 'PYTHONUNBUFFERED': '1'})
        self.base, self.key = re.match(r'(http://127\.0\.0\.1:\d+)/.*\?k=(.+)$', self.p.stdout.readline().strip()).groups()
        threading.Thread(target=self.p.stdout.read, daemon=True).start()
        self.seen = []
        self.alive = urllib.request.urlopen(f'{self.base}/alive?k={self.key}', timeout=30)
        threading.Thread(target=self._read, daemon=True).start()

    def _read(self):
        try:
            for line in self.alive:
                if line.startswith(b'data: '):
                    self.seen.append(json.loads(line[6:]))
        except (OSError, ValueError, AttributeError):
            pass

    def ask(self, way, path):
        with urllib.request.urlopen(urllib.request.Request(f'{self.base}{path}?k={self.key}', method=way, data=b'{}' if way == 'POST' else None), timeout=30) as r:
            return json.loads(r.read())

    def until(self, ok, sec=25):
        end = time.monotonic() + sec
        while time.monotonic() < end:
            if self.seen:
                how = {r['名']: r['态'] for r in self.seen[-1]['步']}
                if ok(how):
                    return how
            time.sleep(.05)
        raise AssertionError(f'没等到，最后是 {self.seen[-1:]}')

    def close(self):
        self.p.kill(); self.p.wait(); self.p.stdout.close()


class TestSteps(unittest.TestCase):
    def open(self, *args):
        w = Window(*args); self.addCleanup(w.close); return w

    def test_steps_run_in_order(self):
        w = self.open()
        w.until(lambda h: set(h.values()) == {'好'})
        order = []
        for s in w.seen:
            now = [r for r in s['步'] if r['态'] == '正在']
            self.assertLessEqual(len(now), 1, '同一时刻只说在做一件事')
            if now and now[0]['名'] not in order:
                order.append(now[0]['名'])
                self.assertGreater(now[0]['起'], 0)
        self.assertEqual(order, [n for n in NAMES if n in order])
        self.assertIn('认拍子和重拍', order)
        self.assertGreater(len(w.ask('GET', '/state')['小节']), 80)

    def test_beat_failure_then_retry(self):
        w = self.open('--坏', '拍子')
        h = w.until(lambda h: '错' in h.values())
        self.assertEqual(h, dict(zip(NAMES, ['好', '错', '等', '等', '等'])))
        self.assertIn('故意', next(r['说'] for r in w.seen[-1]['步'] if r['态'] == '错'))
        self.assertEqual(w.ask('POST', '/retry'), {'重来': ['认拍子和重拍']})
        w.until(lambda h: set(h.values()) == {'好'})

    def test_optional_failure_keeps_base_and_retries(self):
        w = self.open('--坏', '段落', '--坏', '歌词')
        w.until(lambda h: h['认段落和风格'] == h['认歌词'] == '错')
        self.assertGreater(len(w.ask('GET', '/state')['小节']), 80)
        w.ask('POST', '/retry'); w.until(lambda h: set(h.values()) == {'好'})
        self.assertEqual(len(w.ask('GET', '/sections')['段']), 6)
        self.assertGreater(len(w.ask('GET', '/lyrics')['歌词']), 10)

    def test_failed_split_is_not_remembered(self):
        w = self.open('--坏', '拆层')
        self.assertIn('错', w.ask('POST', '/layers'))
        self.assertEqual([x['名'] for x in w.ask('POST', '/layers')], ['鼓', '贝斯', '其他', '人声'])


if __name__ == '__main__':
    unittest.main()
