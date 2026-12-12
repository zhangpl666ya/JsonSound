# -*- coding: utf-8 -*-
"""编曲：照音乐人写歌的先后，一步一步把曲子堆起来。给 AI 用（AI 写谱，主人一层一层听）。
    ../环境/配乐/.venv/Scripts/python.exe 编曲.py 做 编曲.json [--到 1|2|3|4|5]
    …编曲.py 音色                         列出能用的音色
先后（为什么这样排：../资料/编曲_写歌的先后和编曲表.md）：
  1 循环    最满的那几小节（多半是副歌），照"层"写的顺序一层一层加，每加一层出一个文件
  2 旋律    主旋律＋和弦铺满整首，听旋律站不站得住
  3 排段落  照"段落"把每段用哪几层开起来（减法：从满的关掉）
  4 点缀    加镲、过门、上扬、拍手、喊、停一口
  5 成品    混音、响度到 -14 LUFS，有画面就封进去
谱的写法见同文件夹 说明.md。
"""
import json, os, re, subprocess, sys, time
from pathlib import Path
import numpy as np
import soundfile as sf

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import 音色 as Y
from 音色 import SR, db, hp, lp, peq, sat, fade

FF = HERE.parent / '环境/ffmpeg/ffmpeg.exe'
STEP_MARK = {'X': 1.0, 'x': .8, 'o': .45}


def die(msg):
    print('错：' + msg, file=sys.stderr); sys.exit(2)


# ───────────────────────── 读谱 ─────────────────────────
class Score:
    def __init__(self, path):
        self.path = Path(path).resolve()
        d = json.loads(self.path.read_text(encoding='utf-8'))
        self.d = d
        self.bpm = float(d.get('速度') or die('谱里缺"速度"'))
        self.beats = int(d.get('每小节拍', 4))
        self.grid = int(d.get('每拍格', 4))
        self.beat = 60 / self.bpm
        self.bar = self.beat * self.beats
        self.step = self.beat / self.grid
        self.per_bar = self.beats * self.grid
        self.t0 = float(d.get('开头空', 0))
        self.swing = float(d.get('摇摆', 0))
        self.layers = d.get('层') or die('谱里缺"层"')
        for L in self.layers:
            if 'kind' in L: continue
            ins = L.get('乐器')
            if isinstance(ins, dict):
                L['kind'] = '鼓'
                for lane, n in ins.items():
                    if n not in Y.INST: die(f'层"{L["名"]}"的"{lane}"用了没有的音色"{n}"（看 编曲.py 音色）')
            else:
                if ins not in Y.INST: die(f'层"{L["名"]}"用了没有的音色"{ins}"（看 编曲.py 音色）')
                L['kind'] = Y.INST[ins][0]
                if L['kind'] == '鼓': die(f'层"{L["名"]}"：鼓类音色要写成 {{"底鼓": "底鼓", …}} 这样一组')
        self.names = [L['名'] for L in self.layers]
        self.sections = d.get('段落') or []
        self.total_bars = sum(int(s['小节']) for s in self.sections)

    def at(self, pos):
        """"小节.拍" "小节.拍+0.5" 或秒数 → 秒。和听音同一种写法"""
        if isinstance(pos, (int, float)): return float(pos)
        if isinstance(pos, dict) and '秒' in pos: return float(pos['秒'])
        m = re.fullmatch(r'\s*(\d+)(?:\.(\d+))?(?:\+([\d.]+))?\s*', str(pos))
        if not m: die(f'认不出位置"{pos}"（写成 9.2 或 9.2+0.5）')
        bar, beat, frac = int(m.group(1)), int(m.group(2) or 1), float(m.group(3) or 0)
        return self.t0 + (bar - 1) * self.bar + (beat - 1 + frac) * self.beat

    def step_time(self, bar0, k):
        """第 bar0 小节（从 0 数）里第 k 格的秒数；摇摆把每拍里偶数位后的那格往后挪"""
        t = self.t0 + bar0 * self.bar + k * self.step
        if self.swing and self.grid == 4 and k % 2 == 1: t += self.swing * self.step
        return t


def cells(s):
    """一串格子：去掉空格和竖线"""
    return [c for c in str(s) if c not in ' |\n']


def tokens(s):
    """音的写法：一格一个，空格隔开；竖线只为好读"""
    return [t for t in re.split(r'[\s|]+', str(s)) if t]


Q = {'': (0, 4, 7), 'm': (0, 3, 7), '7': (0, 4, 7, 10), 'm7': (0, 3, 7, 10), 'maj7': (0, 4, 7, 11), 'M7': (0, 4, 7, 11),
     '6': (0, 4, 7, 9), 'm6': (0, 3, 7, 9), '9': (0, 4, 7, 10, 14), 'm9': (0, 3, 7, 10, 14), 'maj9': (0, 4, 7, 11, 14),
     'add9': (0, 4, 7, 14), 'madd9': (0, 3, 7, 14), 'sus2': (0, 2, 7), 'sus4': (0, 5, 7), '7sus4': (0, 5, 7, 10),
     'dim': (0, 3, 6), 'dim7': (0, 3, 6, 9), 'm7b5': (0, 3, 6, 10), 'aug': (0, 4, 8), '6/9': (0, 4, 7, 9, 14), 'm6/9': (0, 3, 7, 9, 14),
     '7#9': (0, 4, 7, 10, 15), '7b9': (0, 4, 7, 10, 13), '5': (0, 7)}


def chord_notes(sym, center, prev):
    """和弦名 → 一组音：离上一个和弦最近的排法（声部少动），整体落在 center 附近。/X 只改低音（贝斯那层自己弹）"""
    m = re.fullmatch(r'([A-G][#b]?)(.*?)(?:/([A-G][#b]?))?', sym)
    if not m or m.group(2) not in Q: die(f'认不出和弦"{sym}"（能写：{" ".join("C" + q for q in Q)}）')
    root = Y.midi(m.group(1) + '4') % 12
    pcs = [(root + i) % 12 for i in Q[m.group(2)]]
    best, cost = None, 1e9
    for base in range(center - 12, center + 1):                         # 最低音从 center-12 到 center 挑
        notes, lo = [], base
        for pc in sorted(pcs, key=lambda p: (p - base) % 12):
            n = lo + (pc - lo) % 12; notes.append(n)
        notes.sort()
        c = abs(np.mean(notes) - center) * .6 + (sum(min(abs(a - b) for b in prev) for a in notes) if prev else 0)
        if c < cost: best, cost = notes, c
    return best


# ───────────────────────── 排出音符 ─────────────────────────
def events(sc, L, pid, bar0, nbars):
    """一层用型 pid 铺 nbars 小节，从 bar0 起。返回 [(秒, 什么, 长秒, 力, 鼓道或 None)]。
    pid 写成 "A@3" 就从型 A 的第 3 小节接着铺（段落从循环中间开一层时用，不用另抄一份）"""
    m = re.fullmatch(r'(.+?)@(\d+)', pid)
    skip = int(m.group(2)) - 1 if m else 0
    if m: pid = m.group(1)
    if skip:                                                  # 从型的前面 skip 小节铺起，再把这段之前的扔掉
        t0 = sc.t0 + bar0 * sc.bar - 1e-9
        return [e for e in events(sc, L, pid, bar0 - skip, nbars + skip) if e[0] >= t0]
    out, kind = [], L['kind']
    vel0 = float(L.get('力', 1.0))
    if kind == '鼓':
        pat = (L.get('型') or {}).get(pid) or die(f'层"{L["名"]}"没有型"{pid}"')
        for lane, s in pat.items():
            if lane not in L['乐器']: die(f'层"{L["名"]}"的型"{pid}"里有"{lane}"，乐器里没写它用什么音色')
            c = cells(s)
            if len(c) % sc.per_bar: die(f'层"{L["名"]}"型"{pid}"的"{lane}"有 {len(c)} 格，不是一小节 {sc.per_bar} 格的整数倍')
            for b in range(nbars):
                for k in range(sc.per_bar):
                    ch = c[(b * sc.per_bar + k) % len(c)]
                    if ch in STEP_MARK:
                        out.append((sc.step_time(bar0 + b, k), lane, sc.step, STEP_MARK[ch] * vel0 * db(float(L.get('道响', {}).get(lane, 0))), lane))
    elif kind == '音':
        s = (L.get('音') or {}).get(pid) or die(f'层"{L["名"]}"没有音"{pid}"')
        tk = tokens(s)
        if len(tk) % sc.per_bar: die(f'层"{L["名"]}"音"{pid}"有 {len(tk)} 格，不是一小节 {sc.per_bar} 格的整数倍（一格一个：音名、- 延长、. 休止）')
        shift = 12 * int(L.get('八度', 0))
        n = nbars * sc.per_bar
        i = 0
        while i < n:
            t = tk[i % len(tk)]
            if t in '.-': i += 1; continue
            v = 1.0 if t.endswith('!') else .55 if t.endswith('_') else .8
            ms = [Y.midi(x) + shift for x in t.rstrip('!_').split('+')]          # E4+G4 同时两个音
            j = i + 1
            while j < n and tk[j % len(tk)] == '-': j += 1
            b, k = divmod(i, sc.per_bar)
            start = sc.step_time(bar0 + b, k)
            for m in ms:
                out.append((start, m, (j - i) * sc.step, v * vel0, None))
            i = j
    else:  # 和弦
        prog = (L.get('和弦') or {}).get(pid) or die(f'层"{L["名"]}"没有和弦"{pid}"')
        bars_ = [b.split() for b in str(prog).split('|') if b.strip()]
        rhythm = cells((L.get('型') or {}).get(pid, 'x' + '-' * (sc.per_bar - 1)))
        if len(rhythm) % sc.per_bar: die(f'层"{L["名"]}"型"{pid}"有 {len(rhythm)} 格，不是一小节 {sc.per_bar} 格的整数倍')
        center = int(L.get('音区', 64)); prev = None
        n = nbars * sc.per_bar
        for i in range(n):
            ch = rhythm[i % len(rhythm)]
            if ch not in STEP_MARK: continue
            j = i + 1
            while j < n and rhythm[j % len(rhythm)] == '-': j += 1
            b, k = divmod(i, sc.per_bar)
            syms = bars_[b % len(bars_)]
            sym = syms[min(len(syms) - 1, k * len(syms) // sc.per_bar)]
            if sym in ('.', '-'): continue
            notes = chord_notes(sym, center, prev); prev = notes
            out.append((sc.step_time(bar0 + b, k), tuple(notes), (j - i) * sc.step, STEP_MARK[ch] * vel0, None))
    return out


PAN = {'踩镲': .25, '开镲': .25, '沙锤': -.35, '铃鼓': .35, '木块': -.3}


def render(sc, L, evs, n):
    buf = np.zeros((n, 2))
    pan = float(L.get('声像', 0))
    for i, (t, what, dur, vel, lane) in enumerate(evs):
        if L['kind'] == '鼓':
            name = L['乐器'][lane]; x = Y.INST[name][1](vel, i)
            p = PAN.get(name, 0) + pan
        else:
            R = float(L.get('收', 0))                       # 收尾秒：音停时用这么长慢慢收掉（长音、片子配乐用）
            x = Y.INST[L['乐器']][1](what if L['kind'] == '音' else list(what), dur + R, vel); p = pan
            if R:
                i, k = int(dur * SR), int(R * SR)
                x = x[:i + k].copy(); w = np.cos(np.linspace(0, np.pi / 2, len(x) - min(i, len(x)))) ** 2
                x[min(i, len(x)):] *= w[:, None] if x.ndim == 2 else w
        put(buf, x, t, p)
    return buf


def put(buf, x, t, pan=0.0, g=1.0):
    i = int(round(t * SR))
    if pan:
        x = x * np.array([min(1, 1 - pan), min(1, 1 + pan)])
    if i < 0: x, i = x[-i:], 0
    k = min(len(x), len(buf) - i)
    if k > 0: buf[i:i + k] += x[:k] * g


# ───────────────────────── 混音 ─────────────────────────
def make_ir(rt, pre, seed, bright=1.0, dens=0.02):
    g = np.random.default_rng(seed); L = int(rt * 1.4 * SR); t = np.arange(L) / SR
    nz = g.normal(0, 1, (L, 2)); out = np.zeros((L, 2))
    for (a, b, k) in ((180, 600, 1.05), (600, 2200, 1.0), (2200, 6000, 0.72 * bright), (6000, 14000, 0.42 * bright)):
        out += Y.bp(nz, a, b, 2) * np.exp(-6.9 * t / (rt * k))[:, None]
    out *= (1 - np.exp(-t / dens))[:, None]
    out = np.concatenate([np.zeros((int(pre * SR), 2)), out])
    return out / np.sqrt((out ** 2).sum(0).mean())


def duck(times, depth, n, hold=.02, rel=.06):
    L = int((hold + rel) * SR); t = np.arange(L) / SR
    sh = 1 - depth * (1 - np.sin(np.pi / 2 * np.clip((t - hold) / rel, 0, 1)) ** 1.6)
    g = np.ones(n)
    for x in times:
        i = int(x * SR)
        if 0 <= i < n: k = min(L, n - i); g[i:i + k] = np.minimum(g[i:i + k], sh[:k])
    return g[:, None]


def comp(x, thr, ratio, atk, rel, knee=6.0):
    H = 48; n = len(x) // H
    p = (x[:n * H] ** 2).mean(1).reshape(n, H).mean(1); o = 10 * np.log10(p + 1e-10) - thr
    gr = np.where(o < -knee / 2, 0, np.where(o > knee / 2, o, (o + knee / 2) ** 2 / (2 * knee))) * (1 - 1 / ratio)
    a, r = np.exp(-1 / (atk * 1000)), np.exp(-1 / (rel * 1000)); y = np.zeros(n); s = 0.
    for i in range(n):
        c = a if gr[i] > s else r; s = c * s + (1 - c) * gr[i]; y[i] = s
    return x * db(-np.interp(np.arange(len(x)), np.arange(n) * H + H / 2, y))[:, None]


def limiter(x, ceil_db):
    from scipy.ndimage import minimum_filter1d, maximum_filter1d
    from scipy.signal import resample_poly, oaconvolve
    c = db(ceil_db)
    def peaks(x):
        """每个采样点的真峰值（4 倍过采样）。只在接近上限的地方过采样，其他地方真峰值不可能碰到上限，用采样值就够"""
        pk = np.abs(x).max(1)
        B = 4800; near = np.unique(np.flatnonzero(pk > c * .5) // B)
        if len(near) * B > len(x) * .3:                          # 到处都接近上限（流行歌）：整首一起算更快
            u = np.abs(resample_poly(x, 4, 1, axis=0)).max(1); return u[:len(x) * 4].reshape(-1, 4).max(1)
        for k in near:
            a, z = max(0, k * B - 64), min(len(x), (k + 1) * B + 64)
            u = np.abs(resample_poly(x[a:z], 4, 1, axis=0)).max(1)[:(z - a) * 4].reshape(-1, 4).max(1)
            i0 = k * B - a; pk[k * B:min(len(x), (k + 1) * B)] = u[i0:i0 + min(B, len(x) - k * B)]
        return pk
    for over, win in ((1.12, 0.030), (1.0, 0.003), (1.0, 0.002)):
        pk = peaks(x)
        g = np.minimum(1, c * over / np.maximum(maximum_filter1d(pk, 5), 1e-9))
        W = int(win * SR) | 1; g = minimum_filter1d(g, W)
        w = np.hanning(W + 2)[1:-1]; w /= w.sum()
        x = x * oaconvolve(np.pad(g, W // 2, mode='edge'), w, 'valid')[:, None]           # 和 np.convolve 一样，长曲子快几十倍
    return x


def master(x, lufs=-14., light=False, quick=False):
    """light（谱里 "母带": "轻"）：不压缩不加饱和，只拉响度、削尖峰。给片子配乐用，轻和响的落差留着。
    quick：只测一次响度、削一次峰（第 1–4 步用，只为互相比着听，差零点几分贝不要紧；长曲子快很多）"""
    import pyloudnorm as pyln
    x = hp(x, 28)
    lo = lp(x, 120, 2); x = x - (lo - lo.mean(1, keepdims=True))                  # 120 Hz 以下收成单声道
    if np.abs(x).max() < 1e-6: return x
    if light:
        x = x / np.abs(x).max()
    else:
        x = comp(x / np.sqrt((x ** 2).mean() + 1e-12) * .1, -22, 1.8, .025, .12)
        x = sat(x / np.abs(x).max(), 1.25)
    met = pyln.Meter(SR); y = x
    g = lufs - met.integrated_loudness(x)                                  # 先按没削峰的算一个起点，通常一两次就对上
    g = 0. if not np.isfinite(g) else g
    if quick: return fade(limiter(x * db(g), -1.5), .001, .05)
    for _ in range(8):
        y = limiter(x * db(g), -1.5); L = met.integrated_loudness(y)
        if not np.isfinite(L): break
        g += lufs - L
        if abs(L - lufs) < .1: break
    return fade(y, .001, .05)


DEFAULT_DB = {'鼓': -1.0, '音': -3.0, '和弦': -4.0}


def mixdown(sc, bufs, kicks, room=True):
    """各层按"混音"里的分贝加起来；贝斯和和弦给底鼓让一点；小房间混响（不拖尾）"""
    n = len(next(iter(bufs.values())))
    out = np.zeros((n, 2)); send = np.zeros((n, 2))
    for k in [L['名'] for L in sc.layers] + ['点缀']:          # 点缀不是谱里的层，排最后（12-07 前漏了，点缀从没进过成品）
        if k not in bufs: continue
        x, s = level(sc, k, bufs[k], kicks)
        out += x; send += x * s
    if room: out += hall(sc, send)
    return out


def level(sc, k, x, kicks):
    """一层（或一层里的一个乐器）放进混音时的样子：乘上"混音"里的分贝、给底鼓让开。返回 (声音, 送混响多少)"""
    gains = sc.d.get('混音', {})
    if k == '点缀':
        return x * db(float(gains.get('点缀', DEFAULT_DB['鼓']))), float(sc.d.get('点缀混响', .12))
    L = sc.layers[sc.names.index(k)]
    x = x * db(float(gains.get(k, DEFAULT_DB[L['kind']])))
    dep = float(L.get('让底鼓', .35 if L['kind'] == '和弦' or L.get('贝斯') else 0))
    if dep and len(kicks): x = x * duck(kicks, dep, len(x))
    return x, float(L.get('混响', 0 if L.get('贝斯') or L['kind'] == '鼓' else .12))


def hall(sc, send):
    """混响的回声（"混响秒"多长），加到干声上"""
    if not np.abs(send).max() > 0: return 0
    from scipy.signal import fftconvolve
    n = len(send); ir = make_ir(float(sc.d.get('混响秒', .3)), .006, 13, 1.1, .003)
    return np.stack([fftconvolve(hp(send[:, c], 300), ir[:, c])[:n] for c in (0, 1)], 1)


# ───────────────────────── 做 ─────────────────────────
def song_events(sc):
    """整首：每段用哪层的哪个型。返回 {层: [事件]}, 每小节开着哪些层"""
    ev = {k: [] for k in sc.names}
    on = []
    b0 = 0
    for s in sc.sections:
        nb = int(s['小节']); use = s.get('用', {})
        for k, pid in use.items():
            if k not in ev: die(f'段落"{s.get("名", "")}"用了没有的层"{k}"')
            if pid is None: continue
            L = sc.layers[sc.names.index(k)]
            g = db(float(s.get('响', 0)))
            ev[k] += [(t, w, d, v * g, ln) for t, w, d, v, ln in events(sc, L, str(pid), b0, nb)]
        on += [[k for k, pid in use.items() if pid is not None]] * nb
        b0 += nb
    return ev, on


def adorn(sc, n):
    """点缀：[{在, 乐器, 力, 声像}]；停：[{从, 到, 留: [层]}]"""
    buf = np.zeros((n, 2)); hits = []; each = {}
    for i, a in enumerate(sc.d.get('点缀', [])):
        name = a.get('乐器')
        if name not in Y.INST or Y.INST[name][0] != '鼓': die(f'点缀"{name}"不是鼓类音色（看 编曲.py 音色 里"鼓"那一类）')
        t = sc.at(a['在']); x = Y.INST[name][1](float(a.get('力', .8)), i)
        start = t - len(x) / SR if name in Y.ENDS_AT else t - Y.LAND[name](x) if name in Y.LAND else t
        put(buf, x, start, float(a.get('声像', 0)))
        put(each.setdefault(name, np.zeros((n, 2))), x, start, float(a.get('声像', 0)))
        hits.append((t, name))
    return buf, hits, each


def gate(sc, bufs, n, layer=lambda k: k):
    for s in sc.d.get('停', []):
        a, b = sc.at(s['从']), sc.at(s['到']); keep = set(s.get('留', []))
        i, j, r = int(a * SR), int(b * SR), int(.012 * SR)
        g = np.ones(n); g[i:i + r] = np.linspace(1, 0, r); g[i + r:j] = 0
        for k in bufs:
            if layer(k) not in keep: bufs[k] = bufs[k] * g[:, None]


def parts(sc, L, lanes, buf, n):
    """窗口里单听用：一层拆成一个个乐器（鼓层按道，lanes＝每道出好的声音）。只有一个乐器的层就是它自己。返回 {名: 声音}"""
    k = L['名']
    if not lanes or len(lanes) < 2: return {k: buf}
    out = {f'{k}·{ln}': x for ln, x in lanes.items()}
    gate(sc, out, n, layer=lambda _: k)
    return out


def write(path, x):
    sf.write(path, np.clip(x, -1, 1), SR, subtype='PCM_24')


def do(a):
    """做，并把窗口要看的写进 出/结果.json（做到哪步、每步的文件、每层的音在哪、对点结果）"""
    sc = Score(a.谱)
    out = sc.path.parent / sc.d.get('出', '出')
    out.mkdir(exist_ok=True)
    R = {'做于': time.time(), '到': 0, '步': {}, '事件': {}, '点缀': [], '停': [], '对点': [], '每段响': [], '提醒': []}
    try:
        _do(a, sc, out, R)
    finally:
        tmp = out / f'结果.json.{os.getpid()}'
        tmp.write_text(json.dumps(R, ensure_ascii=False), encoding='utf-8'); os.replace(tmp, out / '结果.json')


def lanes_of(L, evs):
    """画图用：每个音 [秒, 高低, 长, 力]。音和和弦的高低是音高（MIDI），鼓是第几道（乐器里写的顺序）"""
    lane = list(L['乐器']) if L['kind'] == '鼓' else None
    out = []
    for t, w, d, v, ln in evs:
        for m in ([lane.index(ln)] if lane else list(w) if isinstance(w, tuple) else [w]):
            out.append([round(t, 4), int(m), round(d, 4), round(float(v), 2)])
    return out


def _do(a, sc, out, R):
    upto = a.到
    M = lambda x, l: master(x, l, sc.d.get('母带') == '轻', quick=l == -16)
    loop = sc.d.get('循环') or die('谱里缺"循环"（第 1 步：最满的那几小节）')
    print(f'{sc.path.name}：{sc.bpm:g} 拍/分，{sc.beats} 拍一小节（{sc.bar:.3f} 秒），一格 {sc.step * 1000:.0f} 毫秒；{len(sc.sections)} 段 {sc.total_bars} 小节，{sc.total_bars * sc.bar + sc.t0:.1f} 秒')

    # 1 循环：照层的顺序一层一层加，循环放两遍
    nb = int(loop['小节']); reps = 2
    n = int((sc.t0 + nb * reps * sc.bar + 2.5) * SR)
    acc, step = {}, 0
    d1 = out / '1_循环'; d1.mkdir(exist_ok=True)
    for f in d1.glob('*.wav'): f.unlink()
    for L in sc.layers:
        pid = loop['用'].get(L['名'])
        if pid is None: continue
        acc[L['名']] = render(sc, L, events(sc, L, str(pid), 0, nb * reps), n)
        step += 1
        if L['kind'] == '鼓':
            loop_kicks = sorted(set(locals().get('loop_kicks', [])) | {t for t, w, d, v, ln in events(sc, L, str(pid), 0, nb * reps) if L['乐器'].get(ln) == '底鼓'})
        kicks = locals().get('loop_kicks', [])
        write(d1 / f'{step}_{"+".join(acc)}.wav', M(mixdown(sc, acc, kicks)[:int((sc.t0 + nb * reps * sc.bar + 1.5) * SR)], -16))
        R['步'].setdefault('1', []).append([L['名'], f'1_循环/{step}_{"+".join(acc)}.wav'])
    R['到'] = 1
    print(f'1 循环：{nb} 小节放两遍，一层一层加，{step} 个文件在 {d1}')
    if upto < 2: return

    if not sc.sections: die('谱里缺"段落"')
    N = int((sc.t0 + sc.total_bars * sc.bar + 3) * SR)
    ev, on = song_events(sc)
    kicks = sorted(t for L in sc.layers if L['kind'] == '鼓' for t, w, d, v, ln in ev[L['名']] if L['乐器'].get(ln) == '底鼓')
    lane_bufs = {L['名']: {ln: render(sc, L, [e for e in ev[L['名']] if e[4] == ln], N) for ln in L['乐器'] if any(e[4] == ln for e in ev[L['名']])}
                 for L in sc.layers if L['kind'] == '鼓' and ev[L['名']]}       # 鼓按道分开出，窗口里能单听一道，加起来就是这层
    bufs = {L['名']: sum(lane_bufs[L['名']].values()) if L['名'] in lane_bufs else render(sc, L, ev[L['名']], N) for L in sc.layers if ev[L['名']]}
    R['事件'] = {L['名']: lanes_of(L, ev[L['名']]) for L in sc.layers}

    # 2 旋律：主旋律＋和弦
    mel = [L['名'] for L in sc.layers if L.get('主旋律')]
    harm = [L['名'] for L in sc.layers if L['kind'] == '和弦']
    if mel or harm:
        write(out / '2_旋律.wav', M(mixdown(sc, {k: bufs[k] for k in mel + harm if k in bufs}, []), -16))
        print(f'2 旋律：{"、".join(mel) or "（没标主旋律）"} ＋ {"、".join(harm) or "（没有和弦层）"}，整首 → {out / "2_旋律.wav"}')
        R['步']['2'] = '2_旋律.wav'
    R['到'] = 2
    if upto < 3: return

    # 3 排段落
    write(out / '3_排段落.wav', M(mixdown(sc, bufs, kicks), -16))
    print(f'3 排段落：→ {out / "3_排段落.wav"}')
    R['步']['3'] = '3_排段落.wav'; R['到'] = 3
    table(sc, on)
    if upto < 4: return

    # 4 点缀、停
    fx, hits, fx_each = adorn(sc, N)
    if hits: bufs['点缀'] = fx
    gate(sc, bufs, N)
    full = mixdown(sc, bufs, kicks) + 0
    write(out / '4_点缀.wav', M(full, -16))
    print(f'4 点缀：{len(hits)} 下，{len(sc.d.get("停", []))} 处停 → {out / "4_点缀.wav"}')
    R['步']['4'] = '4_点缀.wav'; R['到'] = 4
    R['点缀'] = [[round(t, 4), nm] for t, nm in hits]
    R['停'] = [[sc.at(x['从']), sc.at(x['到']), x.get('留', [])] for x in sc.d.get('停', [])]
    if upto < 5: return

    # 5 成品
    end = int((sc.t0 + sc.total_bars * sc.bar + float(sc.d.get('尾巴秒', 1.5))) * SR)
    y = M(full[:end], float(sc.d.get('响度', -14)))
    write(out / '成品.wav', y)
    st = out / '分轨'; st.mkdir(exist_ok=True)
    for k, x in bufs.items():
        sf.write(st / f'{k}.wav', x[:end].astype(np.float32), SR, subtype='FLOAT')
    # 窗口里单听：每层、层里每个乐器各一个文件，都是放进混音时的音量（同一个缩放），窗口挑几个就加几个，再加混响
    lis = out / '听'; lis.mkdir(exist_ok=True)
    for f in lis.glob('*.wav'): f.unlink()
    each = {}                                            # 名 → (层, 声音)
    for L in sc.layers:
        if L['名'] in bufs:
            for nm, x in parts(sc, L, lane_bufs.get(L['名']), bufs[L['名']], N).items(): each[nm] = (L['名'], x)
    if '点缀' in bufs:
        sub = {f'点缀·{k}': x for k, x in fx_each.items()}
        gate(sc, sub, N, layer=lambda _: '点缀')
        for nm, x in (sub.items() if len(sub) > 1 else [('点缀', bufs['点缀'])]): each[nm] = ('点缀', x)
    lv = {nm: level(sc, k, x[:end], kicks) for nm, (k, x) in each.items()}
    pk = max(float(np.abs(x).max()) for x, s in lv.values()) or 1
    R['听'] = {}; R['声部'] = []
    for i, (nm, (x, s)) in enumerate(lv.items()):
        sf.write(lis / f'{i:02d}.wav', x / pk * .9, SR, subtype='PCM_16')
        R['听'][nm] = f'听/{i:02d}.wav'
        R['声部'].append({'名': nm, '层': each[nm][0], '乐器': nm.split('·', 1)[1] if '·' in nm else None, '送': round(s, 3), '有': bool(np.abs(x).max() > 0)})
    R['混响秒'] = float(sc.d.get('混响秒', .3))
    print(f'5 成品：{out / "成品.wav"}（分轨在 {st}）')
    R['步']['5'] = '成品.wav'; R['到'] = 5; R['时长'] = round(end / SR, 3)
    R['对点'] = sync_check(sc, y, ev, hits) or []
    R['每段响'] = shape(sc, y)
    if sc.d.get('画面'):
        v = (sc.path.parent / sc.d['画面']).resolve()
        vlen = float(re.search(r'Duration: (\d+):(\d+):([\d.]+)', subprocess.run([str(FF), '-i', str(v)], capture_output=True, text=True, errors='replace').stderr).group(3)) if FF.exists() else None
        if vlen:
            e = env_db(y); k = int(vlen / .005)
            tail = e[max(0, k - 20):k].max() - e.max() if k < len(e) else -99
            if tail > -40:
                print(f'!! 画面 {vlen:.2f} 秒在这里切掉，切的时候曲子还有声（比最响处只小 {-tail:.0f} dB），会听到硬切。把最后一个音提前，或加"尾巴秒"并让它在画面结束前收住')
                R['提醒'].append(f'画面在 {vlen:.1f} 秒结束，那时曲子还在响，会硬切')
        mp4 = out / f'{v.stem}_配乐.mp4'
        subprocess.run([str(FF), '-v', 'error', '-y', '-i', str(v), '-i', str(out / '成品.wav'), '-map', '0:v:0', '-map', '1:a:0',
                        '-c:v', 'copy', '-c:a', 'aac', '-b:a', '320k', '-shortest', '-movflags', '+faststart', str(mp4)], check=True)
        print(f'封进画面：{mp4}')
        R['画面'] = mp4.name
    if sc.d.get('出完跑'):                                    # 比如片子配乐：出完声再和对白一起混、封进原片
        hook = (sc.path.parent / sc.d['出完跑']).resolve()
        print(f'出完跑：{hook.name}')
        subprocess.run([sys.executable, '-X', 'utf8', str(hook)], cwd=hook.parent, check=True)


def table(sc, on):
    """打出编曲表（打算的），和听音的编曲表同一种样子，好对照"""
    print('编曲表（打算的，一格一小节：█ 有  · 没有）')
    starts, b = [], 0
    for s in sc.sections: starts.append(b); b += int(s['小节'])
    head = [' '] * sc.total_bars
    for s, a in zip(sc.sections, starts):
        tag = f"{a + 1}{s.get('名', '')}"
        if len(str(a + 1)) >= int(s['小节']): tag = s.get('名', '') or tag              # 太窄放不下号码，就只印名字
        for j, ch in enumerate(tag[:int(s['小节'])]): head[a + j] = ch
    line = lambda c: ''.join(('|' if i in starts[1:] else '') + x for i, x in enumerate(c))
    w = max(len(k) for k in sc.names) + 2
    print(f"{'':{w}s}  " + line(head))
    for k in sc.names:
        print(f'{k:{w}s}  ' + line(['█' if k in on[i] else '·' for i in range(sc.total_bars)]))
    before = None
    for s, a in zip(sc.sections, starts):
        has = [k for k in sc.names if s.get('用', {}).get(k) is not None]
        more = [k for k in has if before is not None and k not in before]; less = [k for k in before or [] if k not in has]
        print(f"  {a + 1:>3}–{a + int(s['小节']):<3}【{s.get('名', '')}】 有 {'、'.join(has) or '（没有）'}" + (f"；多了 {'、'.join(more)}" if more else '') + (f"；少了 {'、'.join(less)}" if less else ''))
        before = has


def env_db(y, hop=.005):
    h = int(hop * SR); m = (y ** 2).mean(1); n = len(m) // h
    return 10 * np.log10(m[:n * h].reshape(n, h).mean(1) + 1e-12)


def sync_check(sc, y, ev, hits):
    """对点：画面上每个"重""中"的动作，那一刻曲子里有没有一下、变响了多少"""
    spec = sc.d.get('对点')
    if not spec: return
    pts = json.loads((sc.path.parent / spec).read_text(encoding='utf-8')) if isinstance(spec, str) else spec
    e = env_db(y); hop = .005
    e = np.maximum(e, e.max() - 50)                       # 前面完全没声时只算到 50 dB，不然变响会是一百多
    onsets = sorted([(t, k) for k, xs in ev.items() for t, *_ in xs] + [(t, '点缀:' + nm) for t, nm in hits])
    ts = np.array([t for t, _ in onsets])
    rows, miss, weak = [], [], []
    for p in pts:
        w = p.get('轻重', '')
        if w not in ('重', '中'): continue
        t = float(p['秒']) if '秒' in p else sc.at(p['在'])
        i = int(t / hop)
        rise = e[i:i + 8].max() - e[max(0, i - 16):max(1, i - 2)].mean()
        after = 10 * np.log10(np.mean(10 ** (e[i:i + 60] / 10)) + 1e-12) - 10 * np.log10(np.mean(10 ** (e / 10)) + 1e-12)   # 之后 0.3 秒比整首平均响多少
        near = [k for tt_, k in onsets if abs(tt_ - t) < .015] if len(ts) else []
        rows.append((t, w, rise, near, p.get('动作', ''), after))
        if not near: miss.append(t)
        elif rise < (8 if w == '重' else 4): weak.append(t)
    print(f'对点：{len(rows)} 个"重""中"动作。变响＝那一刻后 40 毫秒最响处比前 80 毫秒平均多几分贝（重的要 8 以上，中的 4 以上）；之后＝那一刻起 0.3 秒比整首平均响几分贝（前面声音不断时看它判断砸不砸得住）')
    for t, w, rise, near, act, after in rows:
        flag = '  ←没有一下' if not near else '  ←太弱' if rise < (8 if w == '重' else 4) else ''
        print(f'  {t:6.2f} 秒 {w}  变响 {rise:5.1f} dB  之后 {after:+5.1f} dB  {"、".join(sorted(set(near)))[:36]:36s} {act}{flag}')
    print(f'  没有一下 {len(miss)} 个，太弱 {len(weak)} 个；变响中位 {np.median([r[2] for r in rows]):.1f} dB' if rows else '')
    return [{'秒': round(t, 3), '轻重': w, '变响': round(float(rise), 1), '之后': round(float(after), 1), '有': sorted(set(near)), '动作': act,
             '结果': '没有一下' if not near else '太弱' if rise < (8 if w == '重' else 4) else '好'} for t, w, rise, near, act, after in rows]


def shape(sc, y):
    """每段多响（LUFS），看起伏"""
    import pyloudnorm as pyln
    met = pyln.Meter(SR, block_size=.4); b = 0; got = []
    print('每段多响（LUFS，整首 -14）：')
    for s in sc.sections:
        a, z = int(sc.at(f'{b + 1}.1') * SR), int(sc.at(f'{b + int(s["小节"]) + 1}.1') * SR); b += int(s['小节'])
        seg = y[a:z]
        L = met.integrated_loudness(seg) if len(seg) > .5 * SR else float('nan')
        print(f"  {s.get('名', ''):6s} {L:6.1f}  {'▇' * max(0, int((L + 40) / 2)) if np.isfinite(L) else ''}")
        got.append([s.get('名', ''), round(float(L), 1) if np.isfinite(L) else None])
    return got


def voices(a):
    for kind in ('音', '和弦', '鼓'):
        print(f'【{kind}】')
        for k, (kd, f, d) in Y.INST.items():
            if kd == kind: print(f'  {k:8s} {d}')


if __name__ == '__main__':
    import argparse
    sys.stdout.reconfigure(encoding='utf-8')
    ap = argparse.ArgumentParser(); sub = ap.add_subparsers(required=True)
    p = sub.add_parser('做'); p.add_argument('谱'); p.add_argument('--到', type=int, default=5, help='做到第几步（1 循环 2 旋律 3 排段落 4 点缀 5 成品）'); p.set_defaults(run=do)
    p = sub.add_parser('音色'); p.set_defaults(run=voices)
    a = ap.parse_args(); a.run(a)
