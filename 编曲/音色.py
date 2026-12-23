# -*- coding: utf-8 -*-
"""编曲用的音色。三种：
  音（旋律、贝斯）：f(midi, 长秒, 力) → (n, 2)
  和弦：           f([midi…], 长秒, 力) → (n, 2)
  鼓和点缀：       f(力, 第几下) → (n, 2)
真乐器都是 CC0 录音（环境/配乐/音色 下的 VCSL、VSCO-2-CE）；合成的那些搬自《墨点》流行版（主人评"做得最好的"，
作品/配乐实验6_墨点流行/过程/做曲.py），声音没改。主人 12-04 的放克考试：代码合成的主角听着劣质，真录音的好，所以主角优先用真乐器。
"""
import glob, os, re
import numpy as np
import soundfile as sf
import soxr
from scipy.signal import butter, sosfilt, fftconvolve, resample_poly, lfilter

SR = 48000


def _resolve_sound_lib():
    for key in ('JSONSOUND_SOUND_LIB',):
        val = os.environ.get(key)
        if val:
            return os.path.abspath(val)
    env_dir = os.environ.get('JSONSOUND_ENV_DIR')
    if env_dir:
        return os.path.join(os.path.abspath(env_dir), '配乐', '音色')
    root = os.environ.get('JSONSOUND_ROOT')
    base = os.path.abspath(root) if root else os.path.abspath(os.path.join(os.path.dirname(__file__), '..'))
    return os.path.join(base, '环境', '配乐', '音色')


LIB = _resolve_sound_lib()
rng = np.random.default_rng(552)


# ───────────────────────── 基础 ─────────────────────────
def hz(m): return 440.0 * 2 ** ((np.asarray(m, float) - 69) / 12)
def db(x): return 10 ** (x / 20)
def hp(x, f, o=2): return sosfilt(butter(o, f, 'hp', fs=SR, output='sos'), x, axis=0)
def lp(x, f, o=2): return sosfilt(butter(o, f, 'lp', fs=SR, output='sos'), x, axis=0)
def bp(x, a, b, o=2): return sosfilt(butter(o, [a, b], 'bp', fs=SR, output='sos'), x, axis=0)
def tt(sec): return np.arange(int(sec * SR)) / SR


def peq(x, f, gain, q=0.8, kind='peak'):
    A = 10 ** (gain / 40); w = 2 * np.pi * f / SR
    c, al = np.cos(w), np.sin(w) / (2 * q)
    if kind == 'peak':
        b = [1 + al * A, -2 * c, 1 - al * A]; a = [1 + al / A, -2 * c, 1 - al / A]
    else:
        s = 1 if kind == 'hs' else -1; r = 2 * np.sqrt(A) * al
        b = [A * ((A + 1) + s * (A - 1) * c + r), -2 * s * A * ((A - 1) + s * (A + 1) * c), A * ((A + 1) + s * (A - 1) * c - r)]
        a = [(A + 1) - s * (A - 1) * c + r, 2 * s * ((A - 1) - s * (A + 1) * c), (A + 1) - s * (A - 1) * c - r]
    return lfilter(np.array(b) / a[0], np.array(a) / a[0], x, axis=0)


def sat(x, drive, bias=0.0):
    u = resample_poly(x, 4, 1, axis=0) * drive
    u = np.tanh(u + bias) - np.tanh(bias)
    return resample_poly(u, 1, 4, axis=0)[:len(x)] / np.tanh(drive)


def fade(x, a=0.001, r=0.005):
    x = x.copy(); na, nr = max(1, int(a * SR)), max(1, min(len(x) // 2, int(r * SR)))
    sh = (slice(None),) + (None,) * (x.ndim - 1)
    x[:na] *= np.linspace(0, 1, na)[sh]
    x[-nr:] *= (0.5 + 0.5 * np.cos(np.linspace(0, np.pi, nr)))[sh]
    return x


def st2(x):
    return np.stack([x, x], 1) if x.ndim == 1 else x


def adsr(gate, a, d, s, r):
    n = int((gate + 5 * r) * SR); t = np.arange(n) / SR
    e = np.where(t < a, np.sin(np.pi / 2 * np.minimum(t / a, 1)) ** 2, s + (1 - s) * np.exp(-np.maximum(t - a, 0) / d))
    g = int(gate * SR)
    e[g:] = e[max(g - 1, 0)] * np.exp(-(t[g:] - gate) / r)
    e[-200:] *= np.linspace(1, 0, 200)
    return e


# ───────────────────────── 采样 ─────────────────────────
_smp = {}
def smp(rel, start_thr=0.08, dur=None, rel_fade=0.03):
    key = (rel, dur)
    if key not in _smp:
        x, sr = sf.read(os.path.join(LIB, rel), always_2d=True)
        if sr != SR: x = soxr.resample(x, sr, SR)
        if x.shape[1] == 1: x = np.repeat(x, 2, 1)
        m = np.abs(x).max(1); i = max(0, int(np.argmax(m > start_thr * m.max())) - 30)
        x = x[i:]
        if dur: x = x[:int(dur * SR)]
        x = fade(x, 0.0005, min(rel_fade, len(x) / SR / 2))
        _smp[key] = x / np.abs(x).max()
    return _smp[key]


NM = dict(C=0, D=2, E=4, F=5, G=7, A=9, B=11)
def midi(n):
    """音名 → MIDI：C4=60，可带 # 或 b"""
    m = re.fullmatch(r'([A-Ga-g])([#b]?)(-?\d)', n.strip())
    if not m: raise ValueError(f'认不出音名 {n}（写成 E4、F#3、Bb2 这样）')
    return NM[m.group(1).upper()] + {'#': 1, 'b': -1, '': 0}[m.group(2)] + 12 * (int(m.group(3)) + 1)


class Bank:
    """一组按音高录的采样：挑最近的那个，变调过去（变调不超过 ±4 个半音时最自然）。
    用到才去找文件：没装的音色不挡别的；other：这组没有时用哪组顶"""
    def __init__(self, pat, rx=r'_([A-G]#?-?\d)[_.]', keep=None, rel=.12, trim=.04, gain=1.0, loop=False, other=None):
        self.pat, self.rx, self.keep, self.other = pat, rx, keep, other
        self.rel, self.trim, self.gain, self.loop = rel, trim, gain, loop
        self._z = None

    @property
    def z(self):
        if self._z is None: self._z = self._find()
        return self._z

    def _find(self):
        pat, rx, keep, z = self.pat, self.rx, self.keep, {}
        files = sorted(glob.glob(os.path.join(LIB, pat))) or sorted(glob.glob(os.path.join(LIB, os.path.dirname(pat), '**', os.path.basename(pat)), recursive=True))
        for p in files:
            m = re.search(rx, os.path.basename(p))
            if m and (keep is None or re.search(keep, os.path.basename(p))):
                z.setdefault(midi(m.group(1)), os.path.relpath(p, LIB))
        if not z and self.other is not None: return self.other.z
        if not z: raise FileNotFoundError(pat)
        return z

    def __call__(self, m, dur, vel=.8):
        k = min(self.z, key=lambda k: abs(k - m))
        x = smp(self.z[k], start_thr=self.trim, dur=dur + self.rel + .05)
        r = 2 ** ((m - k) / 12)
        if abs(r - 1) > 1e-6: x = soxr.resample(x, SR * r, SR)
        n = int((dur + self.rel) * SR)
        if self.loop and len(x) < n: x = stretch(x, n)
        x = x[:n]
        if self.loop and dur > 1.5: x = steady(x)
        return fade(x, .0005, self.rel) * vel * self.gain


def steady(x, after=.5, win=.15, most=10):
    """长音拉平：起音之后，比中位轻的地方慢慢补上去（最多补 most dB）。录音里换弓的凹坑循环后会隔几秒出现一次，这样就听不出"""
    from scipy.ndimage import uniform_filter1d
    m = (x ** 2).mean(1) if x.ndim == 2 else x ** 2
    e = np.sqrt(uniform_filter1d(m, int(win * SR)) + 1e-12)
    i = int(after * SR)
    if len(x) <= i + SR: return x
    ref = np.median(e[i:])
    g = np.clip(ref / e, 1, 10 ** (most / 20))
    g = uniform_filter1d(g, int(.2 * SR))
    ramp = np.clip((np.arange(len(x)) - i) / (.3 * SR), 0, 1)
    g = 1 + (g - 1) * ramp
    return x * (g[:, None] if x.ndim == 2 else g)


def _seam(x, a, xf, lo, hi):
    """循环的终点挑在 lo–hi 之间波形和起点最像的地方：不然接缝两边相位对不上，低音会互相抵掉（低音提琴掉过 20 dB）"""
    from scipy.signal import correlate
    m = x.mean(1) if x.ndim == 2 else x
    tpl = m[a:a + xf]; r = m[lo - xf:hi]
    if len(r) <= xf or not np.any(tpl): return int(.85 * len(x))
    c = correlate(r, tpl, 'valid', method='fft')
    cs = np.concatenate([[0], np.cumsum(r ** 2)]); en = np.sqrt(cs[xf:] - cs[:-xf] + 1e-12)[:len(c)]
    return lo + int(np.argmax(c / en))


def stretch(x, n):
    """长音比录音还长：把录音中段（35%–85%）一遍遍接上，接缝处 0.25 秒等功率交叉淡化。弦乐、铜管、木管的长音用"""
    L = len(x); a = int(L * .35); xf = max(1, min(int(.25 * SR), int(L * .15)))
    b = _seam(x, a, xf, int(L * .7), int(L * .92))
    seg = x[a:b]
    w = np.sin(np.linspace(0, np.pi / 2, xf))[:, None]
    out = x[:b].copy()
    while len(out) < n:
        out[-xf:] = out[-xf:] * w[::-1] + seg[:xf] * w
        out = np.concatenate([out, seg[xf:]])
    return out


S = 'VCSL/Idiophones/Struck Idiophones/'
M = 'VCSL/Membranophones/Struck Membranophones/'
V = 'VSCO-2-CE/'
_piano = Bank('VCSL/Chordophones/Zithers/Grand Piano, Kawai/Sustains/*_v2_rr1_*.wav', rel=.25)
_piano_soft = Bank('VCSL/Chordophones/Zithers/Grand Piano, Kawai/Sustains/*_v1_rr1_*.wav', rel=.25, other=_piano)
_mar = Bank(S + 'Marimba/*_loud_01.wav', rel=.08)
_glock = Bank(S + 'Glockenspiel/glock_loud_*_01.wav', rel=.3)
_vibe = Bank(S + 'Vibraphone/Soft Mallets/Vibes_soft_*_v2_rr1_Main.wav', rel=.35)
_xylo = Bank(S + 'Xylophone/Xylo_Medium_*_ff_01_far.wav', rel=.08)
_harp = Bank('VCSL/Chordophones/Composite Chordophones/Concert Harp/KSHarp_*_mf1.wav', rx=r'_([A-G]#?\d)_', rel=.4)
_vln = Bank(V + 'Strings/Violin Section/susVib/*_v1.wav', rel=.3, trim=.02, loop=True)
_vla = Bank(V + 'Strings/Viola Section/susvib/*_v1_1.wav', rel=.3, trim=.02, loop=True)
_vc = Bank(V + 'Strings/Cello Section/susvib/*_v1_1.wav', rel=.3, trim=.02, loop=True)
_pizz = Bank(V + 'Strings/Violin Section/Pizz/*_v2_rr1.wav', rel=.1)
_spic = Bank(V + 'Strings/Violin Section/Spic/*_v2_rr1.wav', rel=.06)
_cbpizz = Bank(V + 'Strings/Solo Contrabass/Pizz/*_v3_rr1.wav', rel=.12)
_tpt_s = Bank(V + 'Brass/Trumpet/stac/*_v2_rr1.wav', rel=.06)
_tpt_l = Bank(V + 'Brass/Trumpet/sus/*_v1_rr1.wav', rel=.15, trim=.03, loop=True)
_tbn_s = Bank(V + 'Brass/Tenor Trombone/stac/*_v2_rr1.wav', rel=.06)
_tbn_l = Bank(V + 'Brass/Tenor Trombone/sus/*_v1_1.wav', rel=.2, trim=.03, loop=True)
_cb = Bank(V + 'Strings/Solo Contrabass/SusVib/*_v3_rr1.wav', rel=.35, trim=.03, loop=True)
_horn = Bank(V + 'Brass/F Horn/sus/*_v2_1.wav', rel=.2, trim=.03, loop=True)
_fl = Bank(V + 'Woodwinds/Flute/susvib/*.wav', rel=.15, trim=.03, loop=True)
_cl = Bank(V + 'Woodwinds/Clarinet/susLong/*_v2_rr1_sum.wav', rel=.12, trim=.03, loop=True)
_ob = Bank(V + 'Woodwinds/Oboe/Sus/*_v1_Main.wav', rel=.12, trim=.03, loop=True)


def strings(m, dur, vel=.8):
    """弦乐组长音：按音区挑大提琴、中提琴、小提琴"""
    b = _vc if m < 55 else _vla if m < 67 else _vln
    x = b(m, dur, vel)
    e = np.minimum(1, np.arange(len(x)) / (.06 * SR))                                    # 弓子起得慢一点
    return x * e[:, None]


def piano(m, dur, vel=.8):
    return (_piano if vel >= .6 else _piano_soft)(m, dur, min(1., vel * 1.1))


# ───────────────────────── 波表合成（搬自墨点流行版） ─────────────────────────
_tab = {}
NF, TL = 44, 4096
FCG = np.geomspace(60, 20000, NF)


def wtable(wave, fnom, fmax, reso, poles):
    key = (wave, round(fnom, 2), round(fmax, 1), reso, poles)
    if key in _tab: return _tab[key]
    nh = int(min(17500 / fmax, TL // 2 - 2)); k = np.arange(1, nh + 1)
    a = 1 / k if wave == 'saw' else (k % 2) / k * 1.3 if wave == 'sq' else np.sin(np.pi * k * float(wave[1:])) / k * 1.2
    edge = np.clip((17500 - k * fmax) / 4000, 0, 1) ** 0.5
    tabs = np.zeros((NF, TL + 1))
    for j, fc in enumerate(FCG):
        s = 1j * k * fnom / fc
        H = (1 + 0.5 * reso) / ((1 + s) ** 4 + reso) if poles == 4 else 1 / (1 + s / max(reso, 0.5) + s * s)
        sp = np.zeros(TL // 2 + 1, complex); sp[1:nh + 1] = -0.5j * a * edge * H * TL
        w = np.fft.irfft(sp, TL); tabs[j, :TL] = w; tabs[j, TL] = w[0]
    _tab[key] = tabs
    return tabs


def wt(f, fc, wave='saw', reso=0.6, poles=4, ph0=None):
    fnom = float(np.exp(np.mean(np.log(f)))); fmax = float(f.max())
    tabs = wtable(wave, fnom, fmax, reso, poles)
    ph = (np.cumsum(f) / SR + (rng.random() if ph0 is None else ph0)) % 1.0
    fr = np.clip(np.log(fc * fnom / f / FCG[0]) / np.log(FCG[-1] / FCG[0]) * (NF - 1), 0, NF - 1.001)
    j = fr.astype(np.int64); fj = fr - j
    p = ph * TL; i = np.minimum(p.astype(np.int64), TL - 1); fi = p - i
    r = tabs.ravel(); b = j * (TL + 1) + i
    lo = r[b] * (1 - fi) + r[b + 1] * fi; b += TL + 1
    hi = r[b] * (1 - fi) + r[b + 1] * fi
    return lo * (1 - fj) + hi * fj


def unison(f, fc, cents, spread=1.0, **kw):
    out = np.zeros((len(f), 2)); v = len(cents)
    order = np.linspace(-1, 1, v) if v > 1 else [0]
    for c, p in zip(cents, order):
        x = wt(f * 2 ** (c / 1200), fc, **kw); a = (p * spread + 1) * np.pi / 4
        out[:, 0] += x * np.cos(a); out[:, 1] += x * np.sin(a)
    return out / np.sqrt(v)


VOW = {'a': (800, 1250, 2800, 3700, 4900), 'o': (480, 880, 2700, 3500, 4800), 'u': (370, 780, 2500, 3400, 4700),
       'e': (520, 1950, 2750, 3650, 4900), 'i': (330, 2300, 3000, 3700, 4900)}
BWS = np.array((90, 110, 150, 220, 300))


def formant_mag(f, F, shift):
    out = np.ones_like(f)
    for i in range(5):
        Fi = F[..., i] * shift; B = BWS[i] * 1.15; s2 = Fi ** 2
        out = out * s2 / np.sqrt((s2 - f ** 2) ** 2 + (B * f) ** 2)
    return out


def voice(m, gate, vow='a', vow2=None, voices=4, a=0.018, r=0.07, breath=0.045, scoop=1.2, bright=1.0, vib=0.18, spread=0.7, seed=0):
    """"切片人声"：声门脉冲 → 共振峰。不是真人声，听着像合成器里的人声音色"""
    g = np.random.default_rng(seed)
    n = int((gate + 5 * r) * SR); t = np.arange(n) / SR
    mc = np.full(n, float(m))
    H = 96; nc = n // H + 2; tc = np.arange(nc) * H / SR
    mix = np.clip((tc - 0.04) / max(gate * 0.7, 0.08), 0, 1)
    F1, F2 = np.array(VOW[vow]), np.array(VOW[vow2 or vow]); F = F1 + (F2 - F1) * mix[:, None]
    amp = adsr(gate, a, 0.25, 0.78, r); amp = np.pad(amp, (0, max(0, n - len(amp))))[:n]
    out = np.zeros((n, 2))
    for v in range(voices):
        det = (v - (voices - 1) / 2) * 7.5 + g.normal(0, 1.5)
        pan = (v - (voices - 1) / 2) / max(1, (voices - 1) / 2) * spread if voices > 1 else 0
        dly = abs(g.normal(0, 0.005)) if v else 0
        sh = 1.0 + g.uniform(-0.035, 0.045)
        wob = lfilter([0.0015], [1, -0.9985], g.normal(0, 1, n)) * 2.4
        vb = vib * np.clip((t - 0.16) / 0.25, 0, 1) * np.sin(2 * np.pi * (5.1 + 0.25 * v) * t + v)
        f = hz(mc + det / 100 + wob + vb - scoop * np.exp(-t / 0.028)); ph = 2 * np.pi * np.cumsum(f) / SR + g.random() * 6.28
        fcv = np.interp(tc, t, f); nh = int(min(11000 / f.max(), 60))
        z = np.exp(1j * ph); cur = np.ones(n, complex); x = np.zeros(n)
        for k in range(1, nh + 1):
            cur *= z; fk = fcv * k
            A = formant_mag(fk, F, sh) ** 0.74 * k ** -(0.78 / bright) / (1 + (fk / 8500) ** 4)
            x += cur.imag * np.interp(t, tc, A)
        nz = g.normal(0, 1, n); ns = np.zeros(n)
        for Fi, gi in zip(F1[1:4] * sh, (1, .8, .5)): ns += bp(nz, Fi * 0.85, min(Fi * 1.18, 20000), 1) * gi
        nenv = amp * (0.35 + 1.6 * np.exp(-t / 0.03))
        x = x * amp / (np.sqrt(np.mean(x[:max(int(gate * SR), 100)] ** 2)) + 1e-9) * 0.2 + ns * nenv * breath * 0.5
        if dly: x = np.concatenate([np.zeros(int(dly * SR)), x])[:n]
        an = (pan + 1) * np.pi / 4; out[:, 0] += x * np.cos(an); out[:, 1] += x * np.sin(an)
    return hp(out / np.sqrt(voices), 170)


_vseed = [0]
def vox(m, dur, vel=.8, vow=('a', 'e')):
    _vseed[0] += 1
    return voice(m, dur * .85, vow[0], vow[1], voices=4, a=.005, r=.014, scoop=.5, vib=0, bright=1.2, spread=.6, seed=700 + _vseed[0]) * vel * 1.6


def ink(m, dur, vel=.8, bright=.6):
    """墨：脉冲波拨奏＋一点 FM 弹性＋真马林巴的头。《墨点》流行版的主角"""
    gate = dur * .85
    e = adsr(gate, .0015, .10, .22, .012); n = len(e); u = np.arange(n) / SR
    f = np.full(n, float(hz(m))) * (1 + .035 * np.exp(-u / .006))
    fc = 500 + 500 * bright + (3000 + 6500 * bright) * vel * np.exp(-u / .050)
    x = unison(f, fc, (-7, 7), .55, wave='p0.28', reso=1.4) + .55 * unison(f * .5, fc * .55, (0,), 0, wave='saw', reso=.8)
    fm = np.sin(2 * np.pi * np.cumsum(f) / SR + 2.2 * np.exp(-u / .028) * np.sin(2 * np.pi * 3 * np.cumsum(f) / SR))
    x = (x + .55 * fm[:, None]) * e[:, None]
    mb = _mar(m, min(gate, .2) + .02, 1.)
    L = max(len(x), len(mb)); y = np.zeros((L, 2)); y[:len(x)] += x * .8; y[:len(mb)] += mb * .75
    return sat(y * .8, 1.3) * vel


def glass(m, dur, vel=.8):
    """玻璃点：短、亮、高"""
    t = tt(.35); f = float(hz(m))
    x = np.sin(2 * np.pi * f * t + 1.6 * np.exp(-t / .03) * np.sin(2 * np.pi * 3.5 * f * t))
    return st2(fade(x * np.exp(-t / .07), .0004, .02)) * vel


def rubber(m, dur, vel=.8, bite=1.0):
    """橡皮低音：起音张嘴，立刻合上"""
    e = adsr(dur * .9, .002, .16, .50, .010); n = len(e); u = np.arange(n) / SR
    f = np.full(n, float(hz(m))) * (1 + .5 * np.exp(-u / .007))
    fc = 150 + 2600 * bite * np.exp(-u / .042)
    b = unison(f, fc, (-6, 6), 0, wave='saw', reso=2.0) + .45 * unison(f, fc, (0,), 0, wave='sq', reso=1.4)
    b = hp(sat(b * e[:, None] * 1.2, 2.4), 95)
    ff = f if m >= 28 else f * 2
    s = np.sin(2 * np.pi * np.cumsum(ff) / SR); s = sat((s + .12 * np.sin(4 * np.pi * np.cumsum(ff) / SR)) * e, 1.4)
    return (s[:, None] * .62 + b * .30) * vel


def sub(m, dur, vel=.8):
    """圆低音：正弦为主，几乎没有咬字，铺底用"""
    e = adsr(dur * .95, .004, .3, .8, .02); n = len(e); f = float(hz(m))
    s = np.sin(2 * np.pi * f * np.arange(n) / SR) + .15 * np.sin(4 * np.pi * f * np.arange(n) / SR)
    return st2(sat(s * e, 1.2)) * vel


def lead(m, dur, vel=.8):
    """锯齿主音：多份失谐、亮。容易显得廉价，先试真乐器"""
    e = adsr(dur * .9, .004, .2, .7, .03); n = len(e); u = np.arange(n) / SR
    f = np.full(n, float(hz(m))); fc = 900 + 3500 * vel * (.5 + .5 * np.exp(-u / .2))
    return unison(f, fc, (-12, -4, 4, 12), .8, reso=.8) * e[:, None] * vel * .8


def stab(chord, dur, vel=.8, bright=.6):
    """短切和弦：亮度 0 闷、1 脆"""
    out = None
    for m in chord:
        e = adsr(dur * .9, .0015, .07, .30, .012); n = len(e); u = np.arange(n) / SR
        fc = 450 + (2200 + 8000 * bright) * np.exp(-u / .055)
        x = unison(np.full(n, float(hz(m))), fc, (-14, -5, 5, 14), 1.0, reso=1.0) * e[:, None]
        out = x if out is None else out + x
    return hp(sat(out * .32, 1.8), 180) * vel


def pad(chord, dur, vel=.8):
    """铺底：慢起慢收的失谐锯齿，低通"""
    out = None
    for m in chord:
        e = adsr(dur, .25, .5, .8, .4); n = len(e)
        x = unison(np.full(n, float(hz(m))), np.full(n, 1400.), (-10, -3, 3, 10), 1.0, reso=.4) * e[:, None]
        out = x if out is None else out + x
    return out * .22 * vel


def chank(chord, dur, vel=.8, g=.955, seed=None):
    """闷音扫弦：拨弦模型，右手一带而过"""
    r = np.random.default_rng(seed if seed is not None else int(rng.integers(1 << 30))); n = int(.10 * SR); out = np.zeros(n)
    for i, m in enumerate(chord):
        P = SR / float(hz(m)); d = int(P - .5); w = P - .5 - d
        ex = np.zeros(n); k = int(i * .0016 * SR); L = int(P); ex[k:k + L] = r.uniform(-1, 1, L); ex = hp(ex, 700, 1)
        a = np.zeros(d + 3); a[0] = 1; a[d] -= g * .5 * (1 - w); a[d + 1] -= g * .5; a[d + 2] -= g * .5 * w
        out += lfilter([1], a, ex)
    out = bp(out, 400, 6500, 1)
    return st2(fade(out / np.abs(out).max(), .0003, .03)) * vel


def as_chord(f):
    """把一件"音"乐器当和弦乐器用：每个音各弹一次，加起来"""
    def g(chord, dur, vel=.8):
        xs = [f(m, dur, vel * .7) for m in chord]; L = max(map(len, xs)); y = np.zeros((L, 2))
        for i, x in enumerate(xs):
            k = int(i * .004 * SR)                                                       # 一点点先后，不像机器
            y[k:k + len(x)] += x[:L - k]
        return y
    return g


# ───────────────────────── 鼓 ─────────────────────────
SN = M + 'Snare Drum, Modern 1/'


def metal(d, dec, lo=6500):
    t = tt(d); x = np.zeros(len(t))
    for f in (2490, 3317, 4178, 5011, 6143, 7411):
        for k in (1, 3):
            if f * k < 21000: x += np.sin(2 * np.pi * f * k * t + rng.random() * 6) / k
    return hp((x * 0.35 + rng.normal(0, 1, len(t)) * 0.8) * np.exp(-t / dec), lo, 4)


def kick(v=.8, i=0):
    t = tt(.26); f = 50 + 120 * np.exp(-t / .020) + 700 * np.exp(-t / .0035)
    x = np.sin(2 * np.pi * np.cumsum(f) / SR) * np.where(t < .03, 1, np.exp(-(t - .03) / .055))
    x = sat(x, 2.3) + bp(rng.normal(0, 1, len(t)), 2000, 7500) * np.exp(-t / .0028) * .55
    return st2(fade(x, .0003, .04)) * v


def clap(v=.8, i=0):
    t = tt(.20); n = rng.normal(0, 1, (len(t), 2)); e = np.zeros(len(t))
    for d, g in ((0, .9), (.008, .6), (.016, .8)): e += g * np.where(t >= d, np.exp(-(t - d) / .003), 0)
    e += np.where(t >= .020, np.exp(-(t - .02) / .030), 0) * .8
    x = (bp(n, 1000, 3600, 1) + hp(n, 5000) * .25) * e[:, None] * .55
    c = hp(smp(S + f'Claps/Clap_rr{i % 6 + 1}.wav', dur=.13, rel_fade=.07), 400); x[:len(c)] += c * .5
    s = hp(smp(SN + f'Snare2_HitSN_v9_rr{i % 2 + 1}_Mid.wav', dur=.14, rel_fade=.09), 160); x[:len(s)] += s * .65
    x += (np.sin(2 * np.pi * np.cumsum(205 + 140 * np.exp(-t / .01)) / SR) * np.exp(-t / .032))[:, None] * .45
    return fade(sat(x, 1.6), .0003, .03) * v


def handclap(v=.8, i=0):
    """真人拍手（录音），没有军鼓垫底"""
    return hp(smp(S + f'Claps/Clap_rr{i % 6 + 1}.wav', dur=.2, rel_fade=.1), 300) * v


def snare(v=.8, i=0):
    return hp(smp(SN + f'Snare2_HitSN_v7_rr{i % 2 + 1}_Mid.wav', dur=.18, rel_fade=.1), 180) * v


def snap(v=.8, i=0):
    t = tt(0.16); n = rng.normal(0, 1, (len(t), 2))
    e = np.where(t < 0.007, np.exp(-t / 0.002) * .5, np.exp(-(t - 0.007) / 0.014))
    x = bp(n, 1500, 2900, 2) * e[:, None] * 1.5
    x += (np.sin(2 * np.pi * 2050 * t) * np.exp(-np.maximum(t - .007, 0) / 0.008) * (t > .007))[:, None] * 0.35
    c = smp(S + f'Claps/SoloClap_vl{3 + i % 2}.wav', dur=0.14, rel_fade=0.08); x[:len(c)] += hp(c, 500) * 0.35
    return fade(x, 0.0004, 0.03) * v


def hat(v=.8, i=0, op=False):
    if op:
        s = smp(S + f'Hi-Hat Cymbal/HiHat_HitO_rr{i % 2 + 1}_Mid.wav', dur=0.30, rel_fade=0.16); y = metal(0.30, 0.12)
    else:
        s = smp(S + f'Hi-Hat Cymbal/HiHat_HitC_v{3 + i % 2}_rr{i // 2 % 2 + 1}_Mid.wav', dur=0.085, rel_fade=0.06); y = metal(0.085, 0.020)
    x = hp(s, 4200, 2); x = x / np.abs(x).max(); x[:len(y)] += (y / np.abs(y).max() * 0.40)[:len(x), None]
    return fade(x, 0.0004, 0.02) * v * .6


def openhat(v=.8, i=0): return hat(v, i, True)


def shaker(v=.8, i=0):
    nm = ('Up_rr1', 'Down_rr2', 'Up_rr2', 'Down_rr1')[i % 4]
    return hp(smp(S + f'Shaker, Small/Mid_ShakerLowFaster_{nm}.wav', dur=0.10, rel_fade=0.05, start_thr=0.3), 3500) * v * .5


def tamb(v=.8, i=0):
    return hp(smp(S + f'Tambourine 1/Tamb1_Hit_v{1 + i % 2}_rr1_Mid.wav', dur=.25, rel_fade=.12), 2500) * v * .6


def tock(v=.8, i=0):
    """木块：单数下高、双数下低"""
    hi = i % 2 == 0; s = smp(S + 'Woodblock/wood_click_f_rr1.wav', dur=.06, rel_fade=.04)
    y = hp(soxr.resample(s, SR * (1.25 if hi else .95), SR), 500) * .6; t = tt(len(y) / SR)
    return (y + st2(np.sin(2 * np.pi * (2637 if hi else 1976) * t) * np.exp(-t / .007) * .4)) * v


def tom(v=.8, i=0):
    f = sorted(glob.glob(os.path.join(LIB, M + 'Tom 1', '**', 'TomH_HitM_v3_rr*_Mid.wav'), recursive=True))
    return smp(os.path.relpath(f[i % len(f)], LIB), dur=.4, rel_fade=.2) * v


def crash(v=.8, i=0, dur=.55):
    """短镲：响一下就掐掉"""
    c = hp(smp(S + 'Clash Cymbals 1/cymbal_crash1_ff2.wav', dur=dur, rel_fade=dur * .75), 1200)
    m = metal(dur, dur * .22, 5000); m = fade(m / np.abs(m).max(), .0003, dur * .4)
    c = c / np.abs(c).max() * .6; c[:len(m)] += m[:len(c), None] * .4
    return c * v


def longcrash(v=.8, i=0): return crash(v, i, 1.6)


def revcrash(v=.8, i=0, dur=1.0):
    """反镲：倒着放的镲，结尾正好落在这一刻。写"在"时写它要落到的那一刻"""
    c = hp(smp(S + 'Clash Cymbals 1/cymbal_crash1_ff2.wav', dur=dur, rel_fade=.05), 1500)[::-1]
    c = c * np.linspace(0, 1, len(c))[:, None] ** 2
    return c * v


def riser(v=.8, i=0, dur=2.0):
    """上扬：白噪声越来越亮越来越响。也是落在"在"那一刻"""
    n = int(dur * SR); u = np.linspace(0, 1, n); x = rng.normal(0, 1, (n, 2))
    y = np.zeros_like(x); k = 2048
    for a in range(0, n, k):                                                              # 分块扫低通
        f = 400 + 9000 * u[a] ** 2
        y[a:a + k] = lp(x[a:a + k], f, 2)
    return y * (u ** 2)[:, None] * .5 * v


def drop(v=.8, i=0):
    """砸：低频一沉加一口噪声，最重的那一下用"""
    t = tt(.6)
    s = np.sin(2 * np.pi * np.cumsum(36.7 + 60 * np.exp(-t / .05)) / SR) * np.exp(-t / .14)
    n = lp(rng.normal(0, 1, len(t)), 1500) * np.exp(-t / .055) * .5
    return st2(fade(s + n, .001, .1)) * v


P = V + 'Percussion/Timpani/'


def timp(v=.8, i=0):
    """定音鼓一下（最低那面，约 90 Hz），留 4 秒余音"""
    return smp(P + f'Timpani1_Hit_v3_rr{i % 2 + 1}_Sum.wav', dur=4, rel_fade=2.5) * v


def timp_roll(v=.8, i=0, dur=4.0):
    """定音鼓滚奏渐强：4 秒从无到满，落在"在"那一刻（后面常接一下定音鼓）"""
    x = smp(P + 'Rolls/Timpani1_Roll_v5_rr1_Sum.wav', dur=dur + .2, rel_fade=.05)[:int(dur * SR)]
    return x * (np.linspace(0, 1, len(x)) ** 2.2)[:, None] * v


def bass_drum(v=.8, i=0):
    """音乐会大鼓：很低的一声"咚"，像远处打雷"""
    return smp(M + f'Bass Drum 1/BDrumNew_hit_v5_rr{i % 2 + 1}_Sum.wav', dur=3.3, rel_fade=1.5) * v


def cym_swell(v=.8, i=0):
    """吊镲渐强：用槌滚奏，4 秒涨到最响；最响那一刻落在“在”"""
    return smp(S + 'Suspended Cymbal 1/susCymb1_cresc_4s.wav', dur=6.5, rel_fade=2.0) * v


def cym_soft(v=.8, i=0):
    """吊镲轻轻一下，长长的嗡"""
    return smp(S + 'Suspended Cymbal 1/susCymb1_hit_pp1.wav', dur=7, rel_fade=4) * v


def hey(v=.8, i=0):
    """喊"嘿"：合成的人声感，不是真人。真人喊声没有素材"""
    return voice(57 + (i % 2) * 2, .16, 'e', 'a', voices=6, a=.004, r=.04, breath=.25, scoop=3, vib=0, bright=1.4, spread=.9, seed=900 + i) * v * 2.2


def gliss_up(v=.8, i=0, dur=1.0):
    n = int(dur * SR); u = np.linspace(0, 1, n); f = hz(64 + 24 * u ** 1.4)
    x = unison(f, 1200 + 5000 * u, (-8, 8), .5, wave='p0.3', reso=1.2) * (u ** 1.5)[:, None]
    return fade(x, .004, .006) * v * .6


def gliss_down(v=.8, i=0, dur=1.5):
    n = int(dur * SR); u = np.linspace(0, 1, n); f = hz(86 - 48 * u ** 1.6)
    x = unison(f, 6000 - 4800 * u, (-8, 8), .5, wave='p0.4', reso=1.2)
    return fade(x, .004, .05) * v * .6


# ───────────────────────── 名单 ─────────────────────────
ENDS_AT = {'反镲', '上扬', '上滑', '定音鼓渐强'}
def _peak(x):
    e = (x ** 2).mean(1); k = int(.05 * SR)
    return float(np.argmax(np.convolve(e, np.ones(k) / k, 'same')) / SR)
LAND = {'吊镲渐强': _peak}                        # 写的"在"是它最响的那一刻          # 这几样写的"在"是它结束（落下）的那一刻，从前面开始响
# 名字 → (种类, 函数, 一句话)。种类：音 / 和弦 / 鼓（鼓也用作点缀）
INST = {
    '钢琴': ('音', piano, '真钢琴（Kawai），能弹旋律也能弹和弦'),
    '马林巴': ('音', _mar, '真马林巴，木头的短音'),
    '钟琴': ('音', _glock, '真钟琴，高、亮、叮'),
    '颤音琴': ('音', _vibe, '真颤音琴，柔，带余音'),
    '木琴': ('音', _xylo, '真木琴，比马林巴更干更亮'),
    '竖琴': ('音', _harp, '真竖琴，拨弦，长余音'),
    '弦乐': ('音', strings, '真弦乐组长音（按音区换大提琴、中提琴、小提琴）'),
    '弦乐拨奏': ('音', _pizz, '真小提琴组拨弦'),
    '弦乐短弓': ('音', _spic, '真小提琴组短弓，跳'),
    '低音提琴拨奏': ('音', _cbpizz, '真低音提琴拨弦，原声贝斯'),
    '小号短': ('音', _tpt_s, '真小号断奏'),
    '小号长': ('音', _tpt_l, '真小号长音'),
    '长号短': ('音', _tbn_s, '真长号断奏'),
    '长号长': ('音', _tbn_l, '真长号长音，低而宽'),
    '低音提琴': ('音', _cb, '真低音提琴长音，最低到 E1，宏大的底'),
    '圆号': ('音', _horn, '真圆号长音，宽'),
    '长笛': ('音', _fl, '真长笛'),
    '单簧管': ('音', _cl, '真单簧管'),
    '双簧管': ('音', _ob, '真双簧管'),
    '墨': ('音', ink, '合成脉冲拨奏（偏尖刺玩具感，在商业/力量型曲风里极易突兀难听，非特殊玩具风请少用或禁用；主旋律优先真钢琴/铜管/弦乐）'),
    '玻璃': ('音', glass, '合成玻璃点，短亮（偏尖，仅极轻点缀用，少作主角）'),
    '橡皮低音': ('音', rubber, '合成贝斯，起音咬一下（《墨点》流行版）'),
    '圆低音': ('音', sub, '合成贝斯，圆、软'),
    '锯齿主音': ('音', lead, '合成主音，亮；容易廉价'),
    '人声感': ('音', vox, '合成的"啊"声，像切片人声，不是真人'),
    '短切和弦': ('和弦', stab, '合成短和弦（《墨点》流行版）'),
    '铺底': ('和弦', pad, '合成长和弦，慢起慢收'),
    '闷音扫弦': ('和弦', chank, '合成吉他闷音扫一下（《墨点》流行版）'),
    '钢琴和弦': ('和弦', as_chord(piano), '真钢琴弹和弦'),
    '弦乐和弦': ('和弦', as_chord(strings), '真弦乐组铺和弦'),
    '弦乐拨奏和弦': ('和弦', as_chord(_pizz), '真弦乐组拨和弦'),
    '马林巴和弦': ('和弦', as_chord(_mar), '真马林巴敲和弦'),
    '颤音琴和弦': ('和弦', as_chord(_vibe), '真颤音琴和弦'),
    '竖琴和弦': ('和弦', as_chord(_harp), '真竖琴和弦'),
    '底鼓': ('鼓', kick, '合成底鼓，紧'),
    '拍手': ('鼓', clap, '拍手叠军鼓（《墨点》流行版）'),
    '真拍手': ('鼓', handclap, '只有真人拍手录音'),
    '军鼓': ('鼓', snare, '真军鼓'),
    '响指': ('鼓', snap, '响指感，轻'),
    '踩镲': ('鼓', hat, '闭镲'),
    '开镲': ('鼓', openhat, '开镲'),
    '沙锤': ('鼓', shaker, '真沙锤'),
    '铃鼓': ('鼓', tamb, '真铃鼓'),
    '木块': ('鼓', tock, '木块，单数下高双数下低（怀表）'),
    '嗵鼓': ('鼓', tom, '真嗵鼓，过门'),
    '镲': ('鼓', crash, '短镲，响一下掐掉'),
    '长镲': ('鼓', longcrash, '镲，留 1.6 秒尾巴'),
    '反镲': ('鼓', revcrash, '倒放的镲，1 秒，结尾落在"在"那一刻'),
    '上扬': ('鼓', riser, '噪声上扬 2 秒，落在"在"那一刻'),
    '上滑': ('鼓', gliss_up, '音高往上滑 1 秒，落在"在"那一刻'),
    '下坠': ('鼓', gliss_down, '音高往下掉 1.5 秒，从"在"开始'),
    '砸': ('鼓', drop, '低频一沉，全曲最重的一下'),
    '嘿': ('鼓', hey, '合成的喊"嘿"，不是真人'),
    '定音鼓': ('鼓', timp, '真定音鼓一下，低，余音 4 秒'),
    '定音鼓渐强': ('鼓', timp_roll, '真定音鼓滚奏 4 秒渐强，落在"在"那一刻'),
    '大鼓': ('鼓', bass_drum, '真音乐会大鼓，远雷一样的"咚"'),
    '吊镲渐强': ('鼓', cym_swell, '真吊镲滚奏渐强，最响那一刻落在"在"'),
    '吊镲': ('鼓', cym_soft, '真吊镲轻轻一下，长长的嗡'),
}
