# -*- coding: utf-8 -*-
"""编曲：照音乐人写歌的先后，一步一步把曲子堆起来。给 AI 用（AI 写谱，主人一层一层听）。
    python 编曲/编曲.py 做 编曲.json [--到 1|2|3|4|5] [--json]
    其他命令（新、查、留言、音色、装音色、登记）和退出码见 命令.py，或 python 编曲/编曲.py --help
先后（为什么这样排：../资料/编曲_写歌的先后和编曲表.md）：
  1 循环    最满的那几小节（多半是副歌），照"层"写的顺序一层一层加，每加一层出一个文件
  2 旋律    主旋律＋和弦铺满整首，听旋律站不站得住
  3 排段落  照"段落"把每段用哪几层开起来（减法：从满的关掉）
  4 点缀    加镲、过门、上扬、拍手、喊、停一口
  5 成品    混音、响度到 -14 LUFS，有画面就封进去
谱的写法见同文件夹 说明.md。
"""
import sys
if __name__ == '__main__':          # 命令行先走这里：还没装依赖时也能说清楚缺什么
    import 命令
    sys.exit(命令.main(__file__))
import hashlib, json, math, os, re, shutil, subprocess, time
from pathlib import Path
import numpy as np
import soundfile as sf

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import 音色 as Y
from 命令 import swap, drop, locked
from 音色 import SR, db, hp, lp, peq, sat, fade


def _env_dir():
    override = os.environ.get('JSONSOUND_ENV_DIR')
    if override:
        return Path(override).resolve()
    root = os.environ.get('JSONSOUND_ROOT')
    return (Path(root).resolve() if root else HERE.parent) / '环境'


def _resolve_ffmpeg():
    for key in ('JSONSOUND_FFMPEG', 'FFMPEG_PATH'):
        val = os.environ.get(key)
        if val:
            return Path(val).resolve()
    bundled = _env_dir() / 'ffmpeg/ffmpeg.exe'
    if bundled.is_file():
        return bundled
    found = shutil.which('ffmpeg')
    return Path(found) if found else bundled


FF = _resolve_ffmpeg()
STEP_MARK = {'X': 1.0, 'x': .8, 'o': .45}
CACHE_VER = 1
CACHE_MAX_ENTRIES = 96


def emit_progress(step, total=5, label=''):
    print('@@PROGRESS ' + json.dumps({'step': int(step), 'total': int(total), 'label': str(label)}, ensure_ascii=False), flush=True)


def die(msg):
    print('错：' + msg, file=sys.stderr); sys.exit(2)


# ───────────────────────── 读谱 ─────────────────────────
class Score:
    def __init__(self, path):
        self.path = Path(path).resolve()
        d = json.loads(self.path.read_text(encoding='utf-8-sig'))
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
    for idx, (t, what, dur, vel, lane) in enumerate(evs):
        if L['kind'] == '鼓':
            name = L['乐器'][lane]; x = Y.INST[name][1](vel, idx)
            p = PAN.get(name, 0) + pan
        else:
            R = float(L.get('收', 0))                       # 收尾秒：音停时用这么长慢慢收掉（长音、片子配乐用）
            x = Y.INST[L['乐器']][1](what if L['kind'] == '音' else list(what), dur + R, vel); p = pan
            if R:
                ci, ck = int(dur * SR), int(R * SR)
                x = x[:ci + ck].copy(); w = np.cos(np.linspace(0, np.pi / 2, len(x) - min(ci, len(x)))) ** 2
                x[min(ci, len(x)):] *= w[:, None] if x.ndim == 2 else w
        put(buf, x, t, p)
    return buf


class _RelScore:
    """相对时间（t0=0, bar0=0）的轻量 Score 视图，用于干声 cell/loop 缓存。"""
    def __init__(self, sc):
        self.bpm = sc.bpm
        self.beats = sc.beats
        self.grid = sc.grid
        self.beat = sc.beat
        self.bar = sc.bar
        self.step = sc.step
        self.per_bar = sc.per_bar
        self.t0 = 0.0
        self.swing = sc.swing
        self.layers = sc.layers
        self.names = sc.names

    def step_time(self, bar0, k):
        t = bar0 * self.bar + k * self.step
        if self.swing and self.grid == 4 and k % 2 == 1:
            t += self.swing * self.step
        return t


def _cache_hash(obj):
    raw = json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(',', ':'))
    return hashlib.sha256(raw.encode('utf-8')).hexdigest()[:24]


def _timing_payload(sc):
    return {'速度': sc.bpm, '每小节拍': sc.beats, '每拍格': sc.grid, '摇摆': sc.swing}


def _layer_synth_payload(L):
    return {
        '名': L['名'],
        'kind': L['kind'],
        '乐器': L.get('乐器'),
        '型': L.get('型'),
        '音': L.get('音'),
        '和弦': L.get('和弦'),
        '力': float(L.get('力', 1.0)),
        '八度': int(L.get('八度', 0)),
        '音区': int(L.get('音区', 64)),
        '声像': float(L.get('声像', 0)),
        '收': float(L.get('收', 0)),
        '道响': L.get('道响', {}),
    }


def _render_padded_cell(L, evs, min_dur_sec):
    """渲染相对干声并按 max_event_end + release_tail + 0.05s 补尾，绝不截断延音/收尾。"""
    if not evs:
        return np.zeros((max(1, math.ceil(min_dur_sec * SR)), 2), dtype=np.float32)
    pan = float(L.get('声像', 0))
    rel_cfg = float(L.get('收', 0))
    clips = []
    max_event_end = 0.0
    max_audio_end = 0.0
    for idx, (t, what, dur, vel, lane) in enumerate(evs):
        if L['kind'] == '鼓':
            name = L['乐器'][lane]
            x = Y.INST[name][1](vel, idx)
            p = PAN.get(name, 0) + pan
        else:
            x = Y.INST[L['乐器']][1](what if L['kind'] == '音' else list(what), dur + rel_cfg, vel)
            p = pan
            if rel_cfg:
                ci, ck = int(dur * SR), int(rel_cfg * SR)
                x = x[:ci + ck].copy()
                w = np.cos(np.linspace(0, np.pi / 2, len(x) - min(ci, len(x)))) ** 2
                x[min(ci, len(x)):] *= w[:, None] if x.ndim == 2 else w
        clips.append((t, x, p))
        ev_end = t + dur
        if ev_end > max_event_end:
            max_event_end = ev_end
        au_end = t + len(x) / SR
        if au_end > max_audio_end:
            max_audio_end = au_end
    release_tail = max(rel_cfg, max_audio_end - max_event_end, 0.0)
    n_cell = max(1, math.ceil(max(min_dur_sec, max_event_end + release_tail + 0.05) * SR))
    buf = np.zeros((n_cell, 2), dtype=np.float64)
    for t, x, p in clips:
        put(buf, x, t, p)
    return buf.astype(np.float32)


def _save_npz_atomic(path, compressed=False, **arrays):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f'{path.stem}.{os.getpid()}.tmp.npz')
    try:
        with open(tmp, 'wb') as f:
            if compressed:
                np.savez_compressed(f, **arrays)
            else:
                np.savez(f, **arrays)
        swap(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def _touch_file(p):
    try:
        os.utime(p, None)
    except OSError:
        pass


def _cleanup_cache(cache_dir):
    if not cache_dir.exists():
        return
    for tmp in cache_dir.glob('*.tmp*'):
        tmp.unlink(missing_ok=True)
    entries = [p for p in cache_dir.glob('*.npz') if p.is_file()]
    if len(entries) > CACHE_MAX_ENTRIES:
        entries.sort(key=lambda p: p.stat().st_mtime, reverse=True)
        for old in entries[CACHE_MAX_ENTRIES:]:
            drop(old)


def _load_manifest(cache_dir):
    mf = cache_dir / 'manifest.json'
    try:
        return json.loads(mf.read_text(encoding='utf-8'))
    except (OSError, ValueError):
        return {}


def _save_manifest(cache_dir, manifest):
    cache_dir.mkdir(parents=True, exist_ok=True)
    mf = cache_dir / 'manifest.json'
    tmp = mf.with_name(f'manifest.{os.getpid()}.tmp.json')
    try:
        tmp.write_text(json.dumps(manifest, ensure_ascii=False), encoding='utf-8')
        swap(tmp, mf)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def put(buf, x, t, pan=0.0, g=1.0):
    i = int(round(t * SR))
    if pan:
        x = x * np.array([min(1, 1 - pan), min(1, 1 + pan)])
    if i < 0: x, i = x[-i:], 0
    k = min(len(x), len(buf) - i)
    if k > 0: buf[i:i + k] += x[:k] * g


# ───────────────────────── 混音 ─────────────────────────
_IR_CACHE = {}


def make_ir(rt, pre, seed, bright=1.0, dens=0.02):
    key = (round(float(rt), 4), round(float(pre), 4), int(seed), round(float(bright), 4), round(float(dens), 4))
    cached = _IR_CACHE.get(key)
    if cached is not None:
        return cached
    g = np.random.default_rng(seed); L = int(rt * 1.4 * SR); t = np.arange(L) / SR
    nz = g.normal(0, 1, (L, 2)); out = np.zeros((L, 2))
    for (a, b, k) in ((180, 600, 1.05), (600, 2200, 1.0), (2200, 6000, 0.72 * bright), (6000, 14000, 0.42 * bright)):
        out += Y.bp(nz, a, b, 2) * np.exp(-6.9 * t / (rt * k))[:, None]
    out *= (1 - np.exp(-t / dens))[:, None]
    out = np.concatenate([np.zeros((int(pre * SR), 2)), out])
    ir = out / np.sqrt((out ** 2).sum(0).mean())
    if len(_IR_CACHE) >= 16:
        _IR_CACHE.clear()
    _IR_CACHE[key] = ir
    return ir


_DUCK_CACHE = {}


def duck(times, depth, n, hold=.02, rel=.06):
    key = (tuple(round(float(x), 6) for x in times), round(float(depth), 6), int(n), round(float(hold), 6), round(float(rel), 6))
    cached = _DUCK_CACHE.get(key)
    if cached is not None:
        return cached
    L = int((hold + rel) * SR); t = np.arange(L) / SR
    sh = 1 - depth * (1 - np.sin(np.pi / 2 * np.clip((t - hold) / rel, 0, 1)) ** 1.6)
    g = np.ones(n)
    for x in times:
        i = int(x * SR)
        if 0 <= i < n: k = min(L, n - i); g[i:i + k] = np.minimum(g[i:i + k], sh[:k])
    out = g[:, None]
    if len(_DUCK_CACHE) >= 32:
        _DUCK_CACHE.clear()
    _DUCK_CACHE[key] = out
    return out


def comp(x, thr, ratio, atk, rel, knee=6.0, hop=48):
    H = hop; n = len(x) // H
    p = (x[:n * H] ** 2).mean(1).reshape(n, H).mean(1); o = 10 * np.log10(p + 1e-10) - thr
    gr = np.where(o < -knee / 2, 0, np.where(o > knee / 2, o, (o + knee / 2) ** 2 / (2 * knee))) * (1 - 1 / ratio)
    a, r = math.exp(-H / (atk * SR)), math.exp(-H / (rel * SR)); y = [0.0] * n; s = 0.0
    for i, g_val in enumerate(gr.tolist()):
        c = a if g_val > s else r; s = c * s + (1.0 - c) * g_val; y[i] = s
    return x * db(-np.interp(np.arange(len(x)), np.arange(n) * H + H / 2, np.asarray(y)))[:, None]


_METERS = {}
_CELL_MEM_CACHE = {}
_LOOP_MEM_CACHE = {}
_ADORN_MEM_CACHE = {}


def _meter(sr, block_size=0.4):
    key = (int(sr), round(float(block_size), 3))
    m = _METERS.get(key)
    if m is None:
        import pyloudnorm as pyln
        m = pyln.Meter(sr, block_size=block_size)
        _METERS[key] = m
    return m


def limiter(x, ceil_db, quick=False):
    from scipy.ndimage import minimum_filter1d, maximum_filter1d, uniform_filter1d
    from scipy.signal import resample_poly, oaconvolve
    c = db(ceil_db)
    if quick:
        pk = np.abs(x).max(1)
        if float(pk.max()) <= c:
            return x
        H = 48
        nb = len(pk) // H
        if nb > 16:
            bpk = pk[:nb * H].reshape(nb, H).max(1)
            bg = np.minimum(1.0, c / np.maximum(bpk, 1e-9)).astype(np.float32, copy=False)
            bg = uniform_filter1d(minimum_filter1d(bg, 9), 9, mode='nearest')
            g = np.interp(np.arange(len(x), dtype=np.float32), (np.arange(nb, dtype=np.float32) + 0.5) * H, bg)
            return x * g[:, None]
        g = np.minimum(1.0, c / np.maximum(pk, 1e-9)).astype(np.float32, copy=False)
        W = int(0.008 * SR) | 1
        g = minimum_filter1d(g, W)
        return x * uniform_filter1d(g, W, mode='nearest')[:, None]
    def peaks(x, oversample=True):
        """每个采样点的真峰值（4 倍过采样）。只在接近上限的地方过采样，其他地方真峰值不可能碰到上限，用采样值就够"""
        pk = np.abs(x).max(1)
        if not oversample:
            return pk
        B = 4800; near = np.unique(np.flatnonzero(pk > c * .78) // B)
        if len(near) * B > len(x) * .3:                          # 到处都接近上限（流行歌）：整首一起算更快
            u = np.abs(resample_poly(x.astype(np.float32, copy=False), 4, 1, axis=0)).max(1)
            return u[:len(x) * 4].reshape(-1, 4).max(1)
        for k in near:
            a, z = max(0, k * B - 64), min(len(x), (k + 1) * B + 64)
            u = np.abs(resample_poly(x[a:z].astype(np.float32, copy=False), 4, 1, axis=0)).max(1)[:(z - a) * 4].reshape(-1, 4).max(1)
            i0 = k * B - a; pk[k * B:min(len(x), (k + 1) * B)] = u[i0:i0 + min(B, len(x) - k * B)]
        return pk
    for over, win in ((1.12, 0.030), (1.0, 0.003), (1.0, 0.002)):
        pk = peaks(x, oversample=(over <= 1.0))
        if float(pk.max()) <= c * over * 1.002:
            continue
        g = np.minimum(1, c * over / np.maximum(maximum_filter1d(pk, 5), 1e-9))
        W = int(win * SR) | 1; g = minimum_filter1d(g, W).astype(np.float32, copy=False)
        w = np.hanning(W + 2)[1:-1].astype(np.float32); w /= w.sum()
        x = x * oaconvolve(np.pad(g, W // 2, mode='edge'), w, 'valid')[:, None]           # 和 np.convolve 一样，长曲子快几十倍
    return x


def master(x, lufs=-14., light=False, quick=False):
    """light（谱里 "母带": "轻"）：不压缩不加饱和，只拉响度、削尖峰。给片子配乐用，轻和响的落差留着。
    quick：只测一次响度、削一次峰（第 1–4 步用，只为互相比着听，差零点几分贝不要紧；长曲子快很多）"""
    if quick:
        x = hp(x.astype(np.float32, copy=False), 28)
        pk = float(np.abs(x).max())
        if pk < 1e-6: return x
        if light:
            x = x / pk
        else:
            x = comp(x / np.sqrt(float((x ** 2).mean()) + 1e-12) * .1, -22, 1.8, .025, .12, hop=192)
        step = 6 if len(x) >= SR else 1
        g = lufs - _meter(SR // step).integrated_loudness(x[::step])
        g = 0. if not np.isfinite(g) else g
        return fade(limiter(x * db(g), -1.5, quick=True), .001, .05)
    x = hp(x, 28)
    lo = lp(x, 120, 2); x = x - (lo - lo.mean(1, keepdims=True))                  # 120 Hz 以下收成单声道
    if np.abs(x).max() < 1e-6: return x
    if light:
        x = x / np.abs(x).max()
    else:
        x = comp(x / np.sqrt((x ** 2).mean() + 1e-12) * .1, -22, 1.8, .025, .12, hop=48)
        x = sat((x / np.abs(x).max()).astype(np.float32, copy=False), 1.25)
    met = _meter(SR); y = x
    g = lufs - met.integrated_loudness(x)                                  # 先按没削峰的算一个起点，通常一两次就对上
    g = 0. if not np.isfinite(g) else g
    for _ in range(4):
        y = limiter(x * db(g), -1.5); L = met.integrated_loudness(y)
        if not np.isfinite(L): break
        g += lufs - L
        if abs(L - lufs) < .15: break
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
    nz = np.flatnonzero(np.abs(send).max(1) > 1e-7)
    if not len(nz): return 0
    from scipy.signal import fftconvolve
    n = len(send); ir = make_ir(float(sc.d.get('混响秒', .3)), .006, 13, 1.1, .003)
    a = int(nz[0]); b = min(n, int(nz[-1]) + 1 + len(ir))
    seg = hp(send[a:b].astype(np.float32, copy=False), 300)
    wet = fftconvolve(seg, ir.astype(np.float32, copy=False), axes=0)[:b - a]
    if a == 0 and b == n:
        return wet
    out = np.zeros((n, 2), dtype=np.float32)
    out[a:b] = wet
    return out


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


def _write_wav_atomic(path, data, subtype='PCM_24', clip=True):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_name(f'{path.stem}.{os.getpid()}.tmp.wav')
    try:
        arr = np.clip(data, -1, 1) if clip else data
        sf.write(tmp, arr, SR, subtype=subtype, format='WAV')
        swap(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def write(path, x):
    _write_wav_atomic(path, x, subtype='PCM_24', clip=True)


def do(a):
    """做，并把窗口要看的写进 出/结果.json（做到哪步、每步的文件、每层的音在哪、对点结果）"""
    sc = Score(a.谱)
    out = sc.path.parent / sc.d.get('出', '出')
    out.mkdir(exist_ok=True)
    # 窗口自动重出时 AI 也在跑"做"：不排队会互删临时文件
    with locked(out / '.锁', '另一个正在出这首，等它出完'):
        return _make(a, Score(a.谱), out)                             # 排到了再读谱：等的时候可能又改过


def _make(a, sc, out):
    R = {'做于': time.time(), '到': 0, '步': {}, '事件': {}, '点缀': [], '停': [], '对点': [], '每段响': [], '提醒': []}
    mark = _cache_hash({k: v for k, v in sc.d.items() if k != '留言'})
    try:
        _do(a, sc, out, R)
        return R
    finally:
        tell = {**R, '谱印': mark, '旧': False} if R['到'] == 5 else _with_last(out, R, mark, sc.path)
        if tell:
            tmp = out / f'结果.json.{os.getpid()}'
            tmp.write_text(json.dumps(tell, ensure_ascii=False), encoding='utf-8'); swap(tmp, out / '结果.json')


def _with_last(out, R, mark, path):
    """没做到成品：上一版的成品、单听还在硬盘上，接着给窗口用，谱变过就标"旧"。一步都没做成就不动 结果.json"""
    f = out / '结果.json'
    try:
        last = json.loads(f.read_text(encoding='utf-8')); newer = f.stat().st_mtime_ns > path.stat().st_mtime_ns
    except (OSError, ValueError):
        return R
    if '5' not in (last.get('步') or {}) or not (out / '成品.wav').is_file():
        return R
    if not R['到']:
        return None
    fresh = {k: v for k, v in R.items() if k in ('做于', '提醒') or k == '事件' and v or k in ('点缀', '停') and R['到'] >= 4}
    return {**last, **fresh, '步': {**last['步'], **R['步']}, '旧': last.get('旧', False) or (last['谱印'] != mark if '谱印' in last else not newer)}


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
    cache_dir = out / '.cache'
    cache_dir.mkdir(exist_ok=True)
    manifest = _load_manifest(cache_dir)
    sc_rel = _RelScore(sc)
    timing_p = _timing_payload(sc)
    print(f'{sc.path.name}：{sc.bpm:g} 拍/分，{sc.beats} 拍一小节（{sc.bar:.3f} 秒），一格 {sc.step * 1000:.0f} 毫秒；{len(sc.sections)} 段 {sc.total_bars} 小节，{sc.total_bars * sc.bar + sc.t0:.1f} 秒')

    # 1 循环：照层的顺序一层一层加，循环放两遍
    emit_progress(1, 5, '1/5 循环')
    nb = int(loop['小节']); reps = 2
    n = int((sc.t0 + nb * reps * sc.bar + 2.5) * SR)
    d1 = out / '1_循环'; d1.mkdir(exist_ok=True)
    loop_entries = []
    loop_hashes = {}
    for L in sc.layers:
        pid = loop['用'].get(L['名'])
        if pid is None: continue
        lkey = _cache_hash({'type': 'loop', 'ver': CACHE_VER, 'layer': _layer_synth_payload(L), 'timing': timing_p, 'pid': str(pid), 'nb': nb, 'reps': reps})
        loop_hashes[L['名']] = lkey
        loop_entries.append((L, str(pid), lkey))

    step1_names = []
    acc_names = []
    for idx, (L, _, _) in enumerate(loop_entries, 1):
        acc_names.append(L['名'])
        fname = f'{idx}_{"+".join(acc_names)}.wav'
        step1_names.append((L['名'], fname))
    step1_hash = _cache_hash({
        'ver': CACHE_VER,
        'layers': [(L['名'], lk, L.get('让底鼓'), L.get('混响'), L.get('贝斯'), L['kind']) for L, _, lk in loop_entries],
        'mix': {k: sc.d.get('混音', {}).get(k) for k in sc.names},
        'reverb': float(sc.d.get('混响秒', .3)),
        'master': sc.d.get('母带'),
        't0': sc.t0, 'nb': nb, 'bar': sc.bar,
    })

    if manifest.get('step1_hash') == step1_hash and step1_names and all((d1 / fn).is_file() for _, fn in step1_names):
        for lname, fn in step1_names:
            R['步'].setdefault('1', []).append([lname, f'1_循环/{fn}'])
        step = len(step1_names)
    else:
        n1 = int((sc.t0 + nb * reps * sc.bar + 1.5) * SR)
        acc, step, loop_kicks = {}, 0, []
        leveled = {}
        kicks_sig = ()
        written_step1 = set()
        out1 = np.zeros((n1, 2), dtype=np.float64)
        send1 = np.zeros((n1, 2), dtype=np.float64)
        last_hall = None
        last_hall_send_id = None
        step1_jobs = []
        for L, pid, lkey in loop_entries:
            cf = cache_dir / f'loop_{lkey}.npz'
            c_buf = None
            kicks_rel = []
            if cf.is_file():
                mem = _LOOP_MEM_CACHE.get(lkey)
                if mem is not None:
                    c_buf, kicks_rel = mem
                    _touch_file(cf)
                else:
                    try:
                        with np.load(cf, allow_pickle=False) as data:
                            c_buf = data['buf']
                            meta = json.loads(data['meta'].tobytes().decode('utf-8'))
                            kicks_rel = meta.get('kicks', [])
                        _touch_file(cf)
                    except Exception:
                        c_buf = None
            if c_buf is None:
                evs_rel = events(sc_rel, L, pid, 0, nb * reps)
                c_buf = _render_padded_cell(L, evs_rel, nb * reps * sc.bar)
                kicks_rel = [t for t, w, d, v, ln in evs_rel if L['kind'] == '鼓' and L['乐器'].get(ln) == '底鼓']
                meta_bytes = np.frombuffer(json.dumps({'kicks': kicks_rel}, ensure_ascii=False).encode('utf-8'), dtype=np.uint8)
                _save_npz_atomic(cf, buf=c_buf, meta=meta_bytes)
            if len(_LOOP_MEM_CACHE) >= 32:
                _LOOP_MEM_CACHE.clear()
            _LOOP_MEM_CACHE[lkey] = (c_buf, kicks_rel)
            layer_buf = np.zeros((n1, 2), dtype=np.float64)
            put(layer_buf, c_buf, sc.t0)
            acc[L['名']] = layer_buf
            if kicks_rel:
                loop_kicks = sorted(set(loop_kicks) | {sc.t0 + kt for kt in kicks_rel})
            new_sig = tuple(loop_kicks)
            if new_sig != kicks_sig:
                leveled.clear()
                kicks_sig = new_sig
                last_hall = None
            out1.fill(0)
            send1.fill(0)
            send_sig = []
            for k_acc, buf_acc in acc.items():
                if k_acc not in leveled:
                    leveled[k_acc] = level(sc, k_acc, buf_acc, loop_kicks)
                lx, ls = leveled[k_acc]
                out1 += lx
                if ls:
                    send1 += lx * ls
                    send_sig.append((k_acc, id(lx), ls))
            send_sig = tuple(send_sig)
            if send_sig != last_hall_send_id or last_hall is None:
                last_hall = hall(sc, send1)
                last_hall_send_id = send_sig
            step += 1
            fn = f'{step}_{"+".join(acc)}.wav'
            step1_jobs.append((L['名'], fn, out1 + last_hall))
        from concurrent.futures import ThreadPoolExecutor
        def _run_step1_job(job):
            _, fn, mix1 = job
            write(d1 / fn, M(mix1, -16))
        if len(step1_jobs) > 1:
            with ThreadPoolExecutor(max_workers=min(4, len(step1_jobs))) as ex:
                list(ex.map(_run_step1_job, step1_jobs))
        elif step1_jobs:
            _run_step1_job(step1_jobs[0])
        for lname, fn, _ in step1_jobs:
            written_step1.add(fn)
            R['步'].setdefault('1', []).append([lname, f'1_循环/{fn}'])
        for f in d1.glob('*.wav'):
            if f.name not in written_step1:
                drop(f)
        manifest['step1_hash'] = step1_hash
        _save_manifest(cache_dir, manifest)

    R['到'] = 1
    print(f'1 循环：{nb} 小节放两遍，一层一层加，{step} 个文件在 {d1}')
    if upto < 2:
        _cleanup_cache(cache_dir)
        return

    if not sc.sections: die('谱里缺"段落"')
    emit_progress(2, 5, '2/5 旋律')
    N = int((sc.t0 + sc.total_bars * sc.bar + 3) * SR)
    ev = {k: [] for k in sc.names}
    on = []
    kicks = []
    bufs = {}
    lane_bufs = {}
    layer_cell_keys = {k: [] for k in sc.names}
    b0 = 0
    for s_idx, s in enumerate(sc.sections):
        nb_s = int(s['小节']); use = s.get('用', {}); s_db = float(s.get('响', 0))
        g_s = db(s_db)
        sec_t0 = sc.t0 + b0 * sc.bar
        for k, pid in use.items():
            if k not in ev: die(f'段落"{s.get("名", "")}"用了没有的层"{k}"')
            if pid is None: continue
            L = sc.layers[sc.names.index(k)]
            pid_s = str(pid)
            ckey = _cache_hash({
                'type': 'cell', 'ver': CACHE_VER,
                'layer': _layer_synth_payload(L),
                'timing': timing_p,
                'pid': pid_s, 'nb': nb_s, 's_db': s_db,
            })
            layer_cell_keys[k].append((b0, nb_s, ckey))
            cf = cache_dir / f'cell_{ckey}.npz'
            evs_rel = None
            kicks_rel = []
            cell_buf = None
            cell_lanes = None
            if cf.is_file():
                mem = _CELL_MEM_CACHE.get(ckey)
                if mem is not None:
                    evs_rel, kicks_rel, cell_buf, cell_lanes = mem
                    _touch_file(cf)
                else:
                    try:
                        with np.load(cf, allow_pickle=False) as data:
                            meta = json.loads(data['meta'].tobytes().decode('utf-8'))
                            raw_evs = meta['evs']
                            evs_rel = [(e[0], tuple(e[1]) if isinstance(e[1], list) else e[1], e[2], e[3], e[4]) for e in raw_evs]
                            kicks_rel = meta.get('kicks', [])
                            if L['kind'] == '鼓':
                                cell_lanes = {ln: data[f'lane__{idx}'] for idx, ln in enumerate(meta.get('lanes', []))}
                            else:
                                cell_buf = data['buf']
                        _touch_file(cf)
                    except Exception:
                        evs_rel = None
            if evs_rel is None:
                evs_rel = events(sc_rel, L, pid_s, 0, nb_s)
                if s_db != 0:
                    evs_rel = [(t, w, d, v * g_s, ln) for t, w, d, v, ln in evs_rel]
                if L['kind'] == '鼓':
                    cell_lanes = {}
                    for ln in L['乐器']:
                        lane_evs = [e for e in evs_rel if e[4] == ln]
                        if lane_evs:
                            cell_lanes[ln] = _render_padded_cell(L, lane_evs, nb_s * sc.bar)
                    kicks_rel = [t for t, w, d, v, ln in evs_rel if L['乐器'].get(ln) == '底鼓']
                    meta_obj = {'evs': evs_rel, 'kicks': kicks_rel, 'lanes': list(cell_lanes.keys())}
                    lane_arrays = {f'lane__{idx}': arr for idx, arr in enumerate(cell_lanes.values())}
                    _save_npz_atomic(cf, meta=np.frombuffer(json.dumps(meta_obj, ensure_ascii=False).encode('utf-8'), dtype=np.uint8), **lane_arrays)
                else:
                    cell_buf = _render_padded_cell(L, evs_rel, nb_s * sc.bar)
                    meta_obj = {'evs': evs_rel, 'kicks': []}
                    _save_npz_atomic(cf, buf=cell_buf, meta=np.frombuffer(json.dumps(meta_obj, ensure_ascii=False).encode('utf-8'), dtype=np.uint8))
            if len(_CELL_MEM_CACHE) >= 128:
                _CELL_MEM_CACHE.clear()
            _CELL_MEM_CACHE[ckey] = (evs_rel, kicks_rel, cell_buf, cell_lanes)

            ev[k].extend((sec_t0 + t, w, d, v, ln) for t, w, d, v, ln in evs_rel)
            if kicks_rel:
                kicks.extend(sec_t0 + kt for kt in kicks_rel)
            if L['kind'] == '鼓':
                if cell_lanes:
                    lmap = lane_bufs.setdefault(k, {})
                    layer_buf = bufs.setdefault(k, np.zeros((N, 2), dtype=np.float64))
                    for ln, c_arr in cell_lanes.items():
                        ln_buf = lmap.setdefault(ln, np.zeros((N, 2), dtype=np.float64))
                        put(ln_buf, c_arr, sec_t0)
                        put(layer_buf, c_arr, sec_t0)
            else:
                if evs_rel:
                    layer_buf = bufs.setdefault(k, np.zeros((N, 2), dtype=np.float64))
                    put(layer_buf, cell_buf, sec_t0)
        on += [[k for k, pid in use.items() if pid is not None]] * nb_s
        b0 += nb_s
    kicks.sort()
    R['事件'] = {L['名']: lanes_of(L, ev[L['名']]) for L in sc.layers}
    layer_dry_hashes = {
        L['名']: _cache_hash({'ver': CACHE_VER, 'cells': layer_cell_keys[L['名']], 't0': sc.t0, 'bar': sc.bar, 'N': N})
        for L in sc.layers if L['名'] in bufs
    }

    # 2 旋律：主旋律＋和弦
    mel = [L['名'] for L in sc.layers if L.get('主旋律')]
    harm = [L['名'] for L in sc.layers if L['kind'] == '和弦']
    if mel or harm:
        step2_layers = [L for L in sc.layers if L['名'] in (mel + harm) and L['名'] in bufs]
        step2_hash = _cache_hash({
            'ver': CACHE_VER,
            'layers': [(L['名'], layer_dry_hashes[L['名']], L.get('让底鼓'), L.get('混响'), L.get('贝斯'), L['kind']) for L in step2_layers],
            'mix': {L['名']: sc.d.get('混音', {}).get(L['名']) for L in step2_layers},
            'reverb': float(sc.d.get('混响秒', .3)),
            'master': sc.d.get('母带'),
            'N': N,
        })
        if manifest.get('step2_hash') == step2_hash and (out / '2_旋律.wav').is_file():
            R['步']['2'] = '2_旋律.wav'
        else:
            write(out / '2_旋律.wav', M(mixdown(sc, {k: bufs[k] for k in mel + harm if k in bufs}, []), -16))
            R['步']['2'] = '2_旋律.wav'
            manifest['step2_hash'] = step2_hash
            _save_manifest(cache_dir, manifest)
        print(f'2 旋律：{"、".join(mel) or "（没标主旋律）"} ＋ {"、".join(harm) or "（没有和弦层）"}，整首 → {out / "2_旋律.wav"}')
    R['到'] = 2
    if upto < 3:
        _cleanup_cache(cache_dir)
        return

    # 3 排段落
    emit_progress(3, 5, '3/5 排段落')
    step3_hash = _cache_hash({
        'ver': CACHE_VER,
        'layers': [(L['名'], layer_dry_hashes[L['名']], L.get('让底鼓'), L.get('混响'), L.get('贝斯'), L['kind']) for L in sc.layers if L['名'] in bufs],
        'kicks': [round(k, 6) for k in kicks],
        'mix': {k: sc.d.get('混音', {}).get(k) for k in sc.names},
        'reverb': float(sc.d.get('混响秒', .3)),
        'master': sc.d.get('母带'),
        'N': N,
    })
    step3_dry_cache = None
    if manifest.get('step3_hash') == step3_hash and (out / '3_排段落.wav').is_file():
        R['步']['3'] = '3_排段落.wav'
    else:
        out3 = np.zeros((N, 2), dtype=np.float64)
        send3 = np.zeros((N, 2), dtype=np.float64)
        for L in sc.layers:
            k = L['名']
            if k not in bufs:
                continue
            lx, ls = level(sc, k, bufs[k], kicks)
            out3 += lx
            send3 += lx * ls
        step3_dry_cache = (out3, send3, hall(sc, send3))
        write(out / '3_排段落.wav', M(out3 + step3_dry_cache[2], -16))
        R['步']['3'] = '3_排段落.wav'
        manifest['step3_hash'] = step3_hash
        _save_manifest(cache_dir, manifest)
    print(f'3 排段落：→ {out / "3_排段落.wav"}')
    R['到'] = 3
    table(sc, on)
    if upto < 4:
        _cleanup_cache(cache_dir)
        return

    # 4 点缀、停
    emit_progress(4, 5, '4/5 点缀')
    adorn_key = _cache_hash({'type': 'adorn', 'ver': CACHE_VER, '点缀': sc.d.get('点缀', []), 'timing': timing_p, 't0': sc.t0, 'N': N})
    af = cache_dir / f'adorn_{adorn_key}.npz'
    fx = hits = fx_each = None
    if af.is_file():
        mem = _ADORN_MEM_CACHE.get(adorn_key)
        if mem is not None:
            hits, fx_each, fx = mem
            _touch_file(af)
        else:
            try:
                with np.load(af, allow_pickle=False) as data:
                    meta = json.loads(data['meta'].tobytes().decode('utf-8'))
                    hits = [tuple(h) for h in meta.get('hits', [])]
                    fx_each = {nm: data[f'fx__{idx}'].astype(np.float64) for idx, nm in enumerate(meta.get('names', []))}
                    fx = sum(fx_each.values()) if fx_each else np.zeros((N, 2))
                _touch_file(af)
            except Exception:
                fx = None
    if fx is None:
        fx, hits, fx_each = adorn(sc, N)
        meta_obj = {'hits': [[float(t), nm] for t, nm in hits], 'names': list(fx_each.keys())}
        fx_arrays = {f'fx__{idx}': arr.astype(np.float32) for idx, arr in enumerate(fx_each.values())}
        _save_npz_atomic(af, compressed=True, meta=np.frombuffer(json.dumps(meta_obj, ensure_ascii=False).encode('utf-8'), dtype=np.uint8), **fx_arrays)
    if len(_ADORN_MEM_CACHE) >= 16:
        _ADORN_MEM_CACHE.clear()
    _ADORN_MEM_CACHE[adorn_key] = (hits, fx_each, fx)

    if hits: bufs['点缀'] = fx.copy()
    stops = sc.d.get('停', [])
    if stops:
        gate(sc, bufs, N)
        full = mixdown(sc, bufs, kicks) + 0
    elif step3_dry_cache is not None:
        out4, _, hall3 = step3_dry_cache
        if '点缀' in bufs:
            fx_x, fx_s = level(sc, '点缀', bufs['点缀'], kicks)
            full = out4 + fx_x + hall3 + (hall(sc, fx_x * fx_s) if fx_s else 0)
        else:
            full = out4 + hall3
    else:
        full = mixdown(sc, bufs, kicks) + 0
    step4_hash = _cache_hash({
        'ver': CACHE_VER,
        'step3': step3_hash,
        'adorn': adorn_key,
        '停': sc.d.get('停', []),
        'mix_fx': sc.d.get('混音', {}).get('点缀'),
        'fx_reverb': float(sc.d.get('点缀混响', .12)),
        't0': sc.t0, 'bar': sc.bar,
    })
    if manifest.get('step4_hash') == step4_hash and (out / '4_点缀.wav').is_file():
        R['步']['4'] = '4_点缀.wav'
    else:
        write(out / '4_点缀.wav', M(full, -16))
        R['步']['4'] = '4_点缀.wav'
        manifest['step4_hash'] = step4_hash
        _save_manifest(cache_dir, manifest)
    print(f'4 点缀：{len(hits)} 下，{len(sc.d.get("停", []))} 处停 → {out / "4_点缀.wav"}')
    R['到'] = 4
    R['点缀'] = [[round(t, 4), nm] for t, nm in hits]
    R['停'] = [[sc.at(x['从']), sc.at(x['到']), x.get('留', [])] for x in sc.d.get('停', [])]
    if upto < 5:
        _cleanup_cache(cache_dir)
        return

    # 5 成品
    emit_progress(5, 5, '5/5 母带')
    end = int((sc.t0 + sc.total_bars * sc.bar + float(sc.d.get('尾巴秒', 1.5))) * SR)
    y = M(full[:end], float(sc.d.get('响度', -14)))
    write(out / '成品.wav', y)
    st = out / '分轨'; st.mkdir(exist_ok=True)
    prev_stems = manifest.get('stems', {})
    new_stems = {}
    for k, x in bufs.items():
        shash = _cache_hash({'ver': CACHE_VER, 'dry': layer_dry_hashes.get(k, adorn_key), '停': sc.d.get('停', []), 't0': sc.t0, 'bar': sc.bar, 'end': end})
        new_stems[k] = shash
        sf_path = st / f'{k}.wav'
        if prev_stems.get(k) == shash and sf_path.is_file():
            continue
        _write_wav_atomic(sf_path, x[:end].astype(np.float32), subtype='FLOAT', clip=False)
    for f in st.glob('*.wav'):
        if f.stem not in bufs:
            drop(f)
    manifest['stems'] = new_stems
    _save_manifest(cache_dir, manifest)

    # 窗口里单听：每层、层里每个乐器各一个文件，都是放进混音时的音量（同一个缩放），窗口挑几个就加几个，再加混响
    lis = out / '听'; lis.mkdir(exist_ok=True)
    listen_hash = _cache_hash({
        'ver': CACHE_VER,
        'parts': [(L['名'], layer_dry_hashes[L['名']], L.get('让底鼓'), L.get('混响'), L.get('贝斯'), L['kind']) for L in sc.layers if L['名'] in bufs],
        'adorn': adorn_key if '点缀' in bufs else None,
        'stops': sc.d.get('停', []),
        'mix': {k: sc.d.get('混音', {}).get(k) for k in [*sc.names, '点缀']},
        'fx_reverb': float(sc.d.get('点缀混响', .12)),
        'kicks': [round(k, 6) for k in kicks],
        't0': sc.t0, 'bar': sc.bar, 'end': end,
    })
    prev_listen = manifest.get('listen_meta')
    if (manifest.get('listen_hash') == listen_hash and isinstance(prev_listen, dict)
            and all((out / p).is_file() for p in prev_listen.get('听', {}).values())):
        R['听'] = dict(prev_listen['听'])
        R['声部'] = list(prev_listen['声部'])
    else:
        each = {}                                            # 名 → (层, 声音)
        for L in sc.layers:
            if L['名'] in bufs:
                for nm, x in parts(sc, L, lane_bufs.get(L['名']), bufs[L['名']], N).items(): each[nm] = (L['名'], x)
        if '点缀' in bufs:
            sub = {f'点缀·{k}': x for k, x in fx_each.items()}
            gate(sc, sub, N, layer=lambda _: '点缀')
            for nm, x in (sub.items() if len(sub) > 1 else [('点缀', bufs['点缀'])]): each[nm] = ('点缀', x)
        lv = {nm: level(sc, k, x[:end], kicks) for nm, (k, x) in each.items()}
        pk = (max(float(np.abs(x).max()) for x, s in lv.values()) if lv else 0.0) or 1.0
        R['听'] = {}; R['声部'] = []
        written_lis = set()
        from concurrent.futures import ThreadPoolExecutor
        def _write_listen(item):
            i, nm, x = item
            fn = f'{i:02d}.wav'
            _write_wav_atomic(lis / fn, x / pk * .9, subtype='PCM_16', clip=True)
            return fn
        items = [(i, nm, x) for i, (nm, (x, s)) in enumerate(lv.items())]
        with ThreadPoolExecutor(max_workers=min(4, max(1, len(items)))) as ex:
            fns = list(ex.map(_write_listen, items))
        for fn, (nm, (x, s)) in zip(fns, lv.items()):
            written_lis.add(fn)
            R['听'][nm] = f'听/{fn}'
            R['声部'].append({'名': nm, '层': each[nm][0], '乐器': nm.split('·', 1)[1] if '·' in nm else None, '送': round(s, 3), '有': bool(np.abs(x).max() > 0)})
        for f in lis.glob('*.wav'):
            if f.name not in written_lis:
                drop(f)
        manifest['listen_hash'] = listen_hash
        manifest['listen_meta'] = {'听': R['听'], '声部': R['声部']}
        _save_manifest(cache_dir, manifest)
    R['混响秒'] = float(sc.d.get('混响秒', .3))
    print(f'5 成品：{out / "成品.wav"}（分轨在 {st}）')
    R['步']['5'] = '成品.wav'; R['到'] = 5; R['时长'] = round(end / SR, 3)
    R['对点'] = sync_check(sc, y, ev, hits) or []
    R['每段响'] = shape(sc, y)
    _cleanup_cache(cache_dir)
    if sc.d.get('画面'):
        v = (sc.path.parent / sc.d['画面']).resolve()
        m = re.search(r'Duration: (\d+):(\d+):([\d.]+)', subprocess.run([str(FF), '-i', str(v)], capture_output=True, text=True, errors='replace').stderr) if FF.exists() else None
        vlen = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3)) if m else None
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
    pts = json.loads((sc.path.parent / spec).read_text(encoding='utf-8-sig')) if isinstance(spec, str) else spec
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
    met = _meter(SR, block_size=.4); b = 0; got = []
    print('每段多响（LUFS，整首 -14）：')
    for s in sc.sections:
        a, z = int(sc.at(f'{b + 1}.1') * SR), int(sc.at(f'{b + int(s["小节"]) + 1}.1') * SR); b += int(s['小节'])
        seg = y[a:z]
        L = met.integrated_loudness(seg) if len(seg) > .5 * SR else float('nan')
        print(f"  {s.get('名', ''):6s} {L:6.1f}  {'▇' * max(0, int((L + 40) / 2)) if np.isfinite(L) else ''}")
        got.append([s.get('名', ''), round(float(L), 1) if np.isfinite(L) else None])
    return got

