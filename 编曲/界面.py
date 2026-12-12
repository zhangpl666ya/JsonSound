# -*- coding: utf-8 -*-
"""编曲的窗口：看每层怎么叠、单听一层、点格子开关某段的某层、调每层多响、留言给 AI。
    ../环境/配乐/.venv/Scripts/python.exe 界面.py 编曲.json     打印网址；平时由 ../程序/编曲.exe 开
谱（编曲.json）一变——不管是窗口里点的，还是 AI 在对话里改的——就自动重新出声，窗口跟着刷新。
窗口里每改一次，改之前的谱存进 出/改动/，“撤销”拿回上一份。
"""
import json, os, subprocess, sys, threading, time
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import importlib.util
_spec = importlib.util.spec_from_file_location('听音界面', HERE.parent / '听音/界面.py')
J = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(J)      # 听音的小服务：serve、KEY、stay_open，两个窗口一套
import 编曲 as B
import 音色 as Y


def _die(msg):
    raise SystemExit(msg)
B.die = _die          # 在窗口里谱写错了，别退出，把哪里错告诉页面

PY = HERE.parent / '环境/配乐/.venv/Scripts/python.exe'


class Work:
    """谱一变就重新出声。正在出声时又变了，出完再出一遍"""
    def __init__(self, score):
        self.score, self.out = score, score.parent / json.loads(score.read_text(encoding='utf-8')).get('出', '出')
        self.lock, self.busy, self.again, self.err, self.log, self.seen = threading.Lock(), False, False, '', '', 0

    def poke(self):
        with self.lock:
            if self.busy:
                self.again = True
                return
            self.busy = True
        threading.Thread(target=self.run, daemon=True).start()

    def run(self):
        while True:
            d = json.loads(self.score.read_text(encoding='utf-8'))
            upto = 5 if d.get('段落') else 1
            r = subprocess.run([str(PY), str(HERE / '编曲.py'), '做', str(self.score), '--到', str(upto)], capture_output=True, encoding='utf-8', errors='replace',
                               env={**os.environ, 'PYTHONUTF8': '1'}, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
            self.log = r.stdout[-4000:]
            self.err = (r.stderr.strip().splitlines() or ['没说原因'])[-1][:300] if r.returncode else ''
            with self.lock:
                if not self.again:
                    self.busy = False
                    return
                self.again = False

    def sound(self):
        """谱里和声音有关的部分（留言不算：只留言不用重新出声）"""
        try:
            d = json.loads(self.score.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            return None
        d.pop('留言', None)
        return json.dumps(d, sort_keys=True, ensure_ascii=False)

    def watch(self):
        """谱改了（窗口点的、AI 改的都算）：停 1 秒，没再变就出声"""
        last, was = None, self.sound()
        while True:
            try:
                m = self.score.stat().st_mtime_ns
            except OSError:
                m = last
            if m != last:
                if last is not None:
                    time.sleep(1)
                    try:
                        if self.score.stat().st_mtime_ns != m:
                            continue
                    except OSError:
                        continue
                    now = self.sound()
                    if now is not None and now != was:
                        self.poke()
                    was = now if now is not None else was
                last = m
            time.sleep(.5)


def view(score):
    """谱读成窗口好画的样子"""
    d = json.loads(score.read_text(encoding='utf-8'))
    sc = B.Score(score)
    mix = d.get('混音', {})
    layers = []
    for L in sc.layers:
        ins = L['乐器']
        layers.append({'名': L['名'], '类': L['kind'], '乐器': ins if isinstance(ins, str) else '、'.join(dict.fromkeys(ins.values())),
                       '说': Y.INST[ins][2] if isinstance(ins, str) else '鼓：' + '、'.join(f'{k}用{v}' for k, v in ins.items()),
                       '道': list(ins) if isinstance(ins, dict) else None, '主旋律': bool(L.get('主旋律')), '贝斯': bool(L.get('贝斯')),
                       '响': float(mix.get(L['名'], B.DEFAULT_DB[L['kind']])), '默认响': B.DEFAULT_DB[L['kind']]})
    secs, b, chords = [], 0, []
    chord_layers = [L for L in sc.layers if L['kind'] == '和弦']
    def bar_chords(use_map, nbars, start_b):
        for L in chord_layers:
            raw_pid = use_map.get(L['名'])
            if raw_pid is None:
                continue
            pid_s = str(raw_pid)
            pid, off = (pid_s.split('@', 1)[0], int(pid_s.split('@', 1)[1]) - 1) if '@' in pid_s else (pid_s, 0)
            prog = (L.get('和弦') or {}).get(pid)
            if not prog:
                continue
            bars_ = [x.split() for x in str(prog).split('|') if x.strip()]
            if not bars_:
                continue
            for bi in range(nbars):
                syms = bars_[(off + bi) % len(bars_)]
                chords.append({'小节': start_b + bi, '和弦': ' '.join(syms)})
            return
    for i, s in enumerate(sc.sections):
        n = int(s['小节'])
        use_map = {k: v for k, v in s.get('用', {}).items() if v is not None}
        secs.append({'名': s.get('名', ''), '从': b, '小节': n, '用': use_map, '响': float(s.get('响', 0))})
        bar_chords(use_map, n, b)
        b += n
    loop = d.get('循环') or {}
    if not secs and loop.get('小节'):
        bar_chords({k: v for k, v in loop.get('用', {}).items() if v is not None}, int(loop['小节']), 0)
    pts = d.get('对点')
    if isinstance(pts, str):
        try:
            pts = json.loads((score.parent / pts).read_text(encoding='utf-8'))
        except (OSError, ValueError):
            pts = []
    marks = [{'秒': float(p['秒']) if '秒' in p else sc.at(p['在']), '轻重': p.get('轻重', ''), '动作': p.get('动作', '')} for p in pts or []]
    notes = [{**n, '秒': sc.at(n['在']), **({'止秒': sc.at(n['到'])} if n.get('到') else {})} for n in d.get('留言', []) if '在' in n]
    raw_title = next((str(d[k]).strip() for k in ('名', '曲名', '标题') if isinstance(d.get(k), str) and str(d[k]).strip()), '')
    if not raw_title:
        raw_title = '未命名编曲'
    return {'名': raw_title, '目录名': score.parent.name, '速度': sc.bpm, '每小节拍': sc.beats, '每拍格': sc.per_bar // sc.beats, '小节秒': sc.bar, '开头空': sc.t0, '层': layers, '段': secs, '和弦条': chords,
            '循环': {'小节': int(loop.get('小节', 0)), '用': {k: v for k, v in loop.get('用', {}).items() if v is not None}},
            '对点': marks, '留言': notes, '画面': d.get('画面'),
            '点缀': {'下': len(d.get('点缀', [])), '乐器': list(dict.fromkeys(a.get('乐器') for a in d.get('点缀', []))),
                   '响': float(mix.get('点缀', B.DEFAULT_DB['鼓'])), '默认响': B.DEFAULT_DB['鼓']}}


def main():
    score = J.given('编曲谱（编曲.json）')
    work = Work(score)
    hist = work.out / '改动'

    def load():
        return json.loads(score.read_text(encoding='utf-8'))

    def save(d):
        """先把改之前的那份存起来，好撤销"""
        hist.mkdir(parents=True, exist_ok=True)
        (hist / f'{time.strftime("%m%d-%H%M%S")}-{time.time_ns() % 10 ** 6:06d}.json').write_bytes(score.read_bytes())
        for old in sorted(hist.glob('*.json'))[:-50]:
            old.unlink(missing_ok=True)
        tmp = score.with_suffix(f'.{os.getpid()}')
        tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding='utf-8'); os.replace(tmp, score)

    def state(body, q):
        try:
            v, bad_ = view(score), ''
        except SystemExit as e:
            v, bad_ = None, f'谱有错：{e.code}'
        except Exception as e:
            v, bad_ = None, f'谱读不了：{e}'
        got = work.out / '结果.json'
        res = json.loads(got.read_text(encoding='utf-8')) if got.exists() else None
        if res is not None:
            raw_ting = res.get('听') or {}
            live_ting = {k: v for k, v in raw_ting.items() if (work.out / v).is_file()}
            res['听'] = live_ting
            if live_ting and not res.get('声部'):
                res['声部'] = [{'名': k, '层': k.split('·', 1)[0], '乐器': k.split('·', 1)[1] if '·' in k else None, '送': 0.0, '有': True} for k in live_ting]
            elif res.get('声部'):
                res['声部'] = [p for p in res['声部'] if p['名'] in live_ting]
            res['缺分轨'] = not bool(live_ting)
            steps = res.get('步') or {}
            master_rel = next((steps.get(k) for k in ('5', '4', '3', '2') if isinstance(steps.get(k), str)), None)
            if master_rel and (work.out / master_rel).is_file():
                try:
                    import soundfile as _sf
                    res['成品秒'] = round(float(_sf.info(str(work.out / master_rel)).duration), 2)
                except Exception:
                    pass
        return {'谱': v, '结果': res, **status(body, q), **({'错': bad_} if bad_ else {})}

    def status(body, q):
        stamp = lambda p: p.stat().st_mtime_ns if p.exists() else 0
        return {'谱版': stamp(score), '出版': stamp(work.out / '结果.json'), '正在': work.busy, '错': work.err, '记录': work.log}

    def toggle(body, q):
        """点一格：这段开着这层就关掉；关着就开，用这层离得最近的那段用的型（都没用过就用循环里的）"""
        x = json.loads(body); d = load(); k = x['层']
        if x.get('段') is None:                                      # 还没排段落：开关的是循环
            use = d.setdefault('循环', {}).setdefault('用', {})
            if use.get(k) is not None:
                use.pop(k)
            else:
                use[k] = first_pattern(d, k)
        else:
            secs = d['段落']; i = int(x['段']); use = secs[i].setdefault('用', {})
            if use.get(k) is not None:
                use.pop(k)
            else:
                near = sorted((abs(j - i), s['用'][k]) for j, s in enumerate(secs) if s.get('用', {}).get(k) is not None)
                pid = near[0][1] if near else d.get('循环', {}).get('用', {}).get(k) or first_pattern(d, k)
                use[k] = str(pid).split('@')[0]                       # 别段的"从第几小节接着铺"搬到这段不对，从头铺
        save(d)
        return {'好': True}

    def first_pattern(d, k):
        L = next(L for L in d['层'] if L['名'] == k)
        for key in ('型', '音', '和弦'):
            if L.get(key):
                return next(iter(L[key]))
        raise SystemExit(f'层"{k}"一个型也没写')

    def mix(body, q):
        x = json.loads(body); d = load()
        m = d.setdefault('混音', {})
        if isinstance(x.get('混音'), dict):
            for k, v in x['混音'].items():
                m[k] = round(float(v), 1)
        else:
            m[x['层']] = round(float(x['响']), 1)
        save(d)
        return {'好': True}

    def note(body, q):
        """留言给 AI：在哪（小节.拍）、可选到哪（区间留言）、哪层（可不写）、说什么。AI 改完会删掉"""
        x = json.loads(body); d = load()
        words = str(x.get('话', '')).strip()[:500]
        if not words:
            raise SystemExit('留言是空的')
        item = {'在': x['在'], **({'到': x['到']} if x.get('到') else {}), **({'层': x['层']} if x.get('层') else {}), '话': words, '时': time.strftime('%m-%d %H:%M')}
        d.setdefault('留言', []).append(item)
        save(d)
        return {'好': True}

    def unnote(body, q):
        x = json.loads(body); d = load()
        notes = d.get('留言', []); i = int(x['第'])
        if 0 <= i < len(notes):
            notes.pop(i)
        if not notes:
            d.pop('留言', None)
        save(d)
        return {'好': True}

    def undo(body, q):
        old = sorted(hist.glob('*.json')) if hist.exists() else []
        if not old:
            return {'好': False, '说': '没有可以撤销的'}
        score.write_bytes(old[-1].read_bytes()); old[-1].unlink()
        return {'好': True}

    def listen(body, q):
        """单听：挑几个（层或层里的乐器）加起来，带混响，峰值拉到 0.9。同一组挑法、同一次出声只算一次"""
        import hashlib
        import numpy as np, soundfile as sf
        pick = list(dict.fromkeys(json.loads(body)['选']))
        res = json.loads((work.out / '结果.json').read_text(encoding='utf-8'))
        meta = {p['名']: p for p in res.get('声部', [])}
        pick = [k for k in pick if k in meta]
        if not pick:
            raise SystemExit('没挑要听的')
        d = work.out / '听' / '挑'; d.mkdir(parents=True, exist_ok=True)
        f = d / (hashlib.sha1(('|'.join(sorted(pick)) + str(res['做于'])).encode()).hexdigest()[:16] + '.wav')
        if not f.exists():
            dry = send = None
            for k in pick:
                x, _ = sf.read(work.out / res['听'][k], dtype='float32')
                dry = x.copy() if dry is None else dry + x
                send = x * meta[k]['送'] if send is None else send + x * meta[k]['送']
            sc = B.Score(score)
            y = dry + B.hall(sc, send.astype(np.float64))
            pk = float(np.abs(y).max())
            tmp = f.with_suffix('.tmp')
            sf.write(tmp, (y / pk * .9 if pk > 0 else y).astype(np.float32), Y.SR, subtype='PCM_16', format='WAV'); os.replace(tmp, f)
            for old in sorted(d.glob('*.wav'), key=lambda p: p.stat().st_mtime)[:-12]:
                old.unlink(missing_ok=True)
        return {'路径': f'听/挑/{f.name}'}

    def again(body, q):
        work.poke()
        return {'好': True}

    res = work.out / '结果.json'
    if not res.exists() or res.stat().st_mtime_ns < score.stat().st_mtime_ns:
        work.poke()
    threading.Thread(target=work.watch, daemon=True).start()
    work.out.mkdir(exist_ok=True)
    base, st = J.serve({'GET /state': state, 'GET /status': status, 'PUT /toggle': toggle, 'PUT /mix': mix, 'POST /note': note,
                        'PUT /unnote': unnote, 'POST /undo': undo, 'POST /again': again, 'POST /listen': listen},
                       {'/出/': work.out.resolve(), '/画/': score.parent.resolve(), '/共用/': (HERE.parent / '听音/页面').resolve(), '/': (HERE / '页面').resolve()})
    J.stay_open(f'{base}/编曲.html?k={J.KEY}', st)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
