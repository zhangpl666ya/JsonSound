# -*- coding: utf-8 -*-
"""AI 用的命令行：查谱和引擎说的对不对得上、退出码、--json、留言、缺音色、两个进程抢着出声。不放声。
    python -m unittest 自测/test_agent_cli.py -v
"""
import copy, importlib.util, json, os, subprocess, sys, tempfile, unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / '编曲'))
import numpy as np, soundfile as sf
import 查谱, 命令, 编曲 as B, 音色 as Y

CLI = [sys.executable, '-X', 'utf8', str(ROOT / '编曲/编曲.py')]
SCORE = json.loads((ROOT / '自测/编曲.json').read_text(encoding='utf-8'))
SAMPLE = json.loads((ROOT / '示例/编曲.json').read_text(encoding='utf-8'))


def cli(*args, env=None):
    r = subprocess.run([*CLI, *map(str, args)], capture_output=True, encoding='utf-8', env={**os.environ, **(env or {})}, timeout=300)
    return r.returncode, r.stdout, r.stderr


def shut(s):
    """关窗口的服务。它可能正叫着一个"做"：Windows 上要连子进程一起关，不然占着临时文件夹"""
    if os.name == 'nt': subprocess.run(['taskkill', '/T', '/F', '/PID', str(s.pid)], capture_output=True)
    s.kill(); s.wait(); s.stdout.close()


def broken():
    """(说明, 改坏的谱)。每一份都只坏一处"""
    def m(say, f):
        d = copy.deepcopy(SCORE); f(d); return say, d
    L = lambda d, i: d['层'][i]
    yield m('没速度', lambda d: d.pop('速度'))
    yield m('速度是字', lambda d: d.update(速度='快'))
    yield m('速度是 0', lambda d: d.update(速度=0))
    yield m('没有层', lambda d: d.pop('层'))
    yield m('层没名字', lambda d: L(d, 1).pop('名'))
    yield m('音色写错', lambda d: L(d, 2).update(乐器='橡皮底音'))
    yield m('鼓道音色写错', lambda d: L(d, 0)['乐器'].update(拍手='拍掌'))
    yield m('鼓直接写名字', lambda d: L(d, 0).update(乐器='底鼓'))
    yield m('鼓少一格', lambda d: L(d, 0)['型']['A'].update(底鼓='x... ..x. x... ...'))
    yield m('鼓道没音色', lambda d: L(d, 0)['型']['A'].update(铃鼓='x... x... x... x...'))
    yield m('音多一格', lambda d: L(d, 3)['音'].update(A=L(d, 3)['音']['A'] + ' .'))
    yield m('音名认不出', lambda d: L(d, 3)['音'].update(A=L(d, 3)['音']['A'].replace('G5', 'H5')))
    yield m('没写八度', lambda d: L(d, 3)['音'].update(A=L(d, 3)['音']['A'].replace('G5', 'G')))
    yield m('和弦认不出', lambda d: L(d, 1)['和弦'].update(A='Am | F | Cfoo | G'))
    yield m('和弦节奏少一格', lambda d: L(d, 1)['型'].update(A='x..x ..x. ..x. x..'))
    yield m('段落用了没有的层', lambda d: d['段落'][1]['用'].update(吉他='A'))
    yield m('段落用了没有的型', lambda d: d['段落'][1]['用'].update(鼓='B'))
    yield m('段落没小节', lambda d: d['段落'][0].pop('小节'))
    yield m('循环没了', lambda d: d.pop('循环'))
    yield m('没段落', lambda d: d.pop('段落'))
    yield m('点缀不是鼓', lambda d: d['点缀'][0].update(乐器='钢琴'))
    yield m('点缀位置认不出', lambda d: d['点缀'][0].update(在='第七小节'))
    yield m('点缀没位置', lambda d: d['点缀'][0].pop('在'))
    yield m('停没写到', lambda d: d.update(停=[{'从': '2.1'}]))
    yield m('对点没位置', lambda d: d['对点'][0].pop('在'))
    yield m('混音不是数', lambda d: d.update(混音={'鼓': '大声点'}))
    yield m('力不是数', lambda d: L(d, 2).update(力='强'))


def fine():
    """看着怪但引擎做得出来的，不许报错"""
    def m(say, f):
        d = copy.deepcopy(SCORE); f(d); return say, d
    yield m('原样', lambda d: None)
    yield m('没人用的型写坏了', lambda d: d['层'][0]['型'].update(B={'底鼓': 'x'}))
    yield m('多一个不认识的字段', lambda d: d.update(备忘='随便'))
    yield m('A@2', lambda d: d['段落'][1]['用'].update(和弦='A@2'))
    yield m('显式关掉一层', lambda d: d['段落'][1]['用'].update(鼓=None))
    yield m('数字写成字', lambda d: d.update(速度='120'))
    yield m('循环里有不存在的层', lambda d: d['循环']['用'].update(吉他='A'))
    yield m('混音里有不存在的层', lambda d: d.update(混音={'吉他': 'x'}))
    yield m('大写重音、和弦低音', lambda d: d['层'][1]['和弦'].update(A='Am/E | F | C | G7'))


class 查谱和引擎(unittest.TestCase):
    """真拿引擎做一遍：引擎停的查谱要报错，引擎做得出的查谱不许报错"""
    @classmethod
    def setUpClass(cls):                                               # 共用一个"出"：没改的层走缓存，快得多
        t = tempfile.TemporaryDirectory(); cls.addClassCleanup(t.cleanup); cls.dir = Path(t.name)

    def engine(self, d):
        p = self.dir / '编曲.json'; p.write_text(json.dumps(d, ensure_ascii=False), encoding='utf-8')
        old, out = B.die, sys.stdout
        def die(msg): raise ValueError(msg)
        B.die = die
        with open(os.devnull, 'w', encoding='utf-8') as sys.stdout:
            try:
                B.do(type('A', (), {'谱': str(p), '到': 5})); return None
            except Exception as e:
                return e
            finally:
                B.die, sys.stdout = old, out

    def test_坏的(self):
        for say, d in broken():
            with self.subTest(say):
                bad = [x for x in 查谱.check(d, Y.INST, B.Q) if x['级'] == '错']
                self.assertIsNotNone(self.engine(d), '引擎其实做得出来，查谱不该拦')
                self.assertTrue(bad, '引擎停了，查谱没说')
                for x in bad:
                    self.assertTrue(x['在'] and x['错'] and x['改'], x)

    def test_好的(self):
        for say, d in fine():
            with self.subTest(say):
                self.assertEqual([x for x in 查谱.check(d, Y.INST, B.Q) if x['级'] == '错'], [])
                self.assertIsNone(self.engine(d))


class 命令行(unittest.TestCase):
    def setUp(self):
        t = tempfile.TemporaryDirectory(ignore_cleanup_errors=True); self.addCleanup(t.cleanup)
        self.dir = Path(t.name); self.p = self.dir / '编曲.json'

    def put(self, d, enc='utf-8'):
        self.p.write_text(json.dumps(d, ensure_ascii=False), encoding=enc)

    def test_新谱能直接出声(self):
        self.assertEqual(cli('新', self.p)[0], 0)
        self.assertEqual(cli('新', self.p)[0], 2)                      # 不覆盖
        self.assertEqual(查谱.check(SAMPLE, Y.INST, B.Q), [])           # 示例一条毛病也没有
        code, out, err = cli('做', self.p, '--json')
        got = json.loads(out)                                          # 标准输出只有一个 JSON
        self.assertEqual((code, got['好'], got['静音']), (0, True, False), err)
        y, sr = sf.read(got['成品'])
        self.assertGreater(float(np.sqrt((y ** 2).mean())), .01)
        self.assertAlmostEqual(len(y) / sr, got['时长'], delta=.01)

    def test_一次说全而且不碰旧成品(self):
        d = copy.deepcopy(SCORE); d['层'][2]['乐器'] = '橡皮底音'; d['段落'][1]['用']['鼓'] = 'B'
        self.put(d); (self.dir / '出').mkdir(); (self.dir / '出/结果.json').write_text('{"旧":1}', encoding='utf-8')
        code, out, err = cli('做', self.p, '--json')
        got = json.loads(out)
        self.assertEqual(code, 2)
        self.assertEqual({x['在'] for x in got['错']}, {'层[2].乐器', '段落[1].用.鼓'})
        self.assertIn('橡皮低音', next(x['改'] for x in got['错'] if x['在'] == '层[2].乐器'))
        self.assertIn('层[2].乐器', err.strip().splitlines()[-1])       # 窗口拿最后一行给人看
        self.assertEqual((self.dir / '出/结果.json').read_text(encoding='utf-8'), '{"旧":1}')

    def test_写坏的JSON说行列(self):
        self.p.write_text('{"速度": 120,\n "层": [}', encoding='utf-8')
        code, out, _ = cli('查', self.p, '--json')
        self.assertEqual(code, 2); self.assertIn('第 2 行', json.loads(out)['错'][0]['在'])
        self.assertEqual(cli('查', self.dir / '没有.json')[0], 2)
        self.assertEqual(cli('做歌', self.p)[0], 2)

    def test_记事本存的BOM(self):
        self.put(SCORE, 'utf-8-sig'); self.assertEqual(cli('做', self.p, '--到', '1')[0], 0)

    def test_缺音色(self):
        env = {'JSONSOUND_SOUND_LIB': str(self.dir / '空的')}
        self.put(SCORE)
        code, out, _ = cli('做', self.p, '--json', env=env)
        got = json.loads(out)
        self.assertEqual(code, 3); self.assertIn('马林巴', got['缺']); self.assertIn('装音色', got['装'])
        self.assertEqual(cli('音色', env=env)[0], 0)                    # 一个录音没有也列得出名单
        d = copy.deepcopy(SCORE)                                       # 全用合成的，没有录音也做得出
        d['层'][0] = {'名': '鼓', '乐器': {'底鼓': '底鼓'}, '型': {'A': {'底鼓': 'x... x... x... x...'}}}
        d['层'][3]['乐器'] = '圆低音'; d['点缀'] = [{'在': '7.1', '乐器': '上扬'}]
        self.put(d); self.assertEqual(cli('做', self.p, env=env)[0], 0)

    def test_留言(self):
        a, b = {'在': '3.1', '层': '鼓', '话': '太吵'}, {'在': '5.1', '话': '这里空一口'}
        self.put({**SCORE, '留言': [a, b]})
        got = json.loads(cli('留言', self.p, '--json')[1])['留言']
        self.assertEqual([x['话'] for x in got], ['太吵', '这里空一口'])
        self.assertEqual(cli('留言', self.p, '--删', 'ffffff')[0], 2)
        self.put({**SCORE, '留言': [{'在': '1.1', '话': '人刚加的'}, a, b]})   # 看完之后人又留了一条：按号删不会删错
        self.assertEqual(cli('留言', self.p, '--删', got[0]['号'])[0], 0)
        d = json.loads(self.p.read_text(encoding='utf-8'))
        self.assertEqual([x['话'] for x in d['留言']], ['人刚加的', '这里空一口'])
        self.assertEqual({k: v for k, v in d.items() if k != '留言'}, SCORE)

    def test_两个一起出声(self):
        self.put(SCORE)
        ps = [subprocess.Popen([*CLI, '做', str(self.p), '--json'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL) for _ in range(3)]
        outs = [p.communicate(timeout=300)[0] for p in ps]
        self.assertEqual([p.returncode for p in ps], [0, 0, 0])
        self.assertTrue(all(json.loads(o)['好'] for o in outs))
        self.assertEqual([f.name for f in (self.dir / '出').rglob('*.tmp*')], [])

    def test_窗口正在读旧成品(self):
        """Windows 上文件被人读着时换不掉：要等，不能整个失败"""
        self.put(SCORE); (self.dir / '出').mkdir(); f = self.dir / '出/成品.wav'; f.write_bytes(b'old')
        import threading, time
        held = open(f, 'rb')
        if os.name == 'nt':
            (self.dir / 'x').write_bytes(b'')
            with self.assertRaises(PermissionError): os.replace(self.dir / 'x', f)
        p = subprocess.Popen([*CLI, '做', str(self.p), '--json'], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
        end = time.time() + 120
        while p.poll() is None and not list((self.dir / '出').glob('成品.*.tmp.wav')) and time.time() < end: time.sleep(.05)
        time.sleep(1); held.close()
        out = p.communicate(timeout=120)[0]
        self.assertEqual(p.returncode, 0, out); self.assertFalse(json.loads(out)['静音'])

    def test_撤销一次退一步(self):
        """人改、AI 改、人撤销：只退 AI 那一步，再撤一次才退人那一步"""
        import time, urllib.request
        self.put(SCORE)
        s = subprocess.Popen([sys.executable, '-X', 'utf8', str(ROOT / '编曲/界面.py'), str(self.p)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding='utf-8')
        try:
            base, key = s.stdout.readline().strip().split('/编曲.html?k=')
            web = urllib.request.build_opener(urllib.request.ProxyHandler({}))
            call = lambda m, path, x: web.open(urllib.request.Request(f'{base}/{path}?k={key}', json.dumps(x).encode(), {'Origin': base}, method=m)).read()
            now = lambda: json.loads(self.p.read_text(encoding='utf-8'))
            call('PUT', 'mix', {'层': '鼓', '响': -3})
            self.put({**now(), '速度': 90})                               # AI 改
            call('POST', 'undo', {}); d = now()
            self.assertEqual((d['速度'], d['混音']), (120, {'鼓': -3.0}))
            call('POST', 'undo', {}); self.assertEqual(now(), SCORE)
        finally:
            shut(s)

    def window(self):
        """开着的窗口：返回 (发请求, 关掉)"""
        import urllib.request
        s = subprocess.Popen([sys.executable, '-X', 'utf8', str(ROOT / '编曲/界面.py'), str(self.p)], stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, encoding='utf-8')
        self.addCleanup(shut, s)
        base, key = s.stdout.readline().strip().split('/编曲.html?k=')
        web = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        return lambda m, path, x=None: json.loads(web.open(urllib.request.Request(f'{base}/{path}?k={key}', None if x is None else json.dumps(x).encode(), {'Origin': base}, method=m)).read())

    def words(self):
        return [n['话'] for n in json.loads(self.p.read_text(encoding='utf-8')).get('留言', [])]

    def wait_words(self, want):
        import time
        end = time.time() + 15
        while self.words() != want and time.time() < end: time.sleep(.2)
        self.assertEqual(self.words(), want)

    def test_AI整份重写不丢人的话_开着窗口(self):
        self.put(SCORE); call = self.window()
        stale = json.loads(self.p.read_text(encoding='utf-8'))          # AI 先读了一份
        call('POST', 'note', {'在': '3.1', '话': '贝斯太闷'}); call('POST', 'note', {'在': '5.1', '话': '这里空一口'})
        self.put({**stale, '速度': 100})                                 # 拿旧的那份整份写回
        self.wait_words(['贝斯太闷', '这里空一口'])
        self.assertEqual(json.loads(self.p.read_text(encoding='utf-8'))['速度'], 100)   # AI 改的也留着
        h = json.loads(cli('留言', self.p, '--json')[1])['留言'][0]['号']
        self.assertEqual(cli('留言', self.p, '--删', h)[0], 0)          # 说明白了要删，就真的没了
        self.put({**json.loads(self.p.read_text(encoding='utf-8')), '速度': 90})
        import time; time.sleep(3); self.wait_words(['这里空一口'])
        call('PUT', 'unnote', {'第': 0, '在': '5.1', '话': '这里空一口'})   # 人自己在窗口里删，也不会回来
        time.sleep(3); self.assertEqual(self.words(), [])
        self.assertEqual(cli('做', self.p, '--到', '1')[0], 0); self.assertEqual(self.words(), [])

    def test_AI整份重写不丢人的话_窗口关了(self):
        note = {'在': '3.1', '话': '贝斯太闷'}
        self.put({**SCORE, '留言': [note]}); cli('留言', self.p)          # AI 看过
        self.put(SCORE)                                                  # 又拿没有留言的旧谱盖掉
        code, out, err = cli('做', self.p, '--到', '1', '--json')
        self.assertEqual(code, 0); self.assertEqual(self.words(), ['贝斯太闷']); self.assertIn('放回', err)
        self.assertEqual(json.loads(out)['留言'], 1)

    def test_只做一步不丢成品(self):
        self.put(SCORE); self.assertEqual(cli('做', self.p)[0], 0)
        f = self.dir / '出/结果.json'; full = json.loads(f.read_text(encoding='utf-8'))
        got = json.loads(cli('做', self.p, '--到', '1', '--json')[1])
        now = json.loads(f.read_text(encoding='utf-8'))
        self.assertEqual((got['到'], list(got['步'])), (1, ['1']))         # 告诉 AI 的只有这次真做的
        for k in ('听', '声部', '事件', '时长', '每段响', '对点'): self.assertEqual(now[k], full[k], k)
        self.assertEqual(sorted(now['步']), list('12345')); self.assertFalse(now['旧'])     # 谱没变，成品还是新的
        self.put({**SCORE, '速度': 100}); cli('做', self.p, '--到', '1')
        self.assertTrue(json.loads(f.read_text(encoding='utf-8'))['旧'])    # 谱变了：成品留着，标明是上一版
        cli('做', self.p); self.assertFalse(json.loads(f.read_text(encoding='utf-8'))['旧'])

    def test_登记(self):
        self.put(SCORE)
        code, out, err = cli('登记', self.p, '--json', env={'JSONSOUND_DATA_DIR': str(self.dir / '数据'), 'LOCALAPPDATA': str(self.dir / '数据'), 'XDG_DATA_HOME': str(self.dir / '数据')})
        self.assertEqual(code, 0, err)
        top = json.loads(Path(json.loads(out)['登记']).read_text(encoding='utf-8'))[0]
        self.assertEqual((Path(top['路径']), top['说']), (self.p.resolve(), '4 层 · 10 小节'))


if __name__ == '__main__':
    unittest.main()
