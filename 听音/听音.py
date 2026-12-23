"""听音：给听不见的 AI 剪视频用。没有界面，用法见 说明.md。
    看歌 歌.mp3              → 歌.谱.json + 歌.谱.png（按小节编号）
    排   剪辑.json           → 剪辑.时间表.json（"9.1" 这种小节.拍 → 帧号）
    验片 成片.mp4 时间表.json → 每个点差几帧；退出码 0 过了，1 没过，3 还有要看图判断的，2 用法不对
"""
import argparse, hashlib, json, os, re, shutil, subprocess, sys, time
from pathlib import Path
import numpy as np

HERE = Path(__file__).resolve().parent


def _repo_root():
    env_root = os.environ.get('JSONSOUND_ROOT')
    return Path(env_root).resolve() if env_root else HERE.parent


def _env_dir():
    override = os.environ.get('JSONSOUND_ENV_DIR')
    return Path(override).resolve() if override else (_repo_root() / '环境')


def _resolve_ffmpeg():
    for key in ('JSONSOUND_FFMPEG', 'FFMPEG_PATH'):
        val = os.environ.get(key)
        if val:
            return str(Path(val).resolve()) if os.path.sep in val or '/' in val else val
    bundled = _env_dir() / 'ffmpeg/ffmpeg.exe'
    if bundled.is_file():
        return str(bundled)
    return shutil.which('ffmpeg') or str(bundled)


def _env_python(name):
    key = {'听段': 'JSONSOUND_SECTION_PYTHON', '分轨': 'JSONSOUND_SPLIT_PYTHON'}.get(name)
    if key and os.environ.get(key):
        return Path(os.environ[key]).resolve()
    return _env_dir() / name / '.venv/Scripts/python.exe'


def is_commercial_safe():
    """Return True when non-commercial models (SongFormer / MuQ-MuLan) must be isolated/skipped."""
    val = os.environ.get('JSONSOUND_COMMERCIAL_SAFE')
    if val is not None and val.strip() != '':
        norm = val.strip().lower()
        if norm in ('1', 'true', 'yes', 'on'):
            return True
        if norm in ('0', 'false', 'no', 'off'):
            return False
    cfg_override = os.environ.get('JSONSOUND_CONFIG')
    cfg_path = Path(cfg_override).resolve() if cfg_override else (_repo_root() / 'config.json')
    if cfg_path.is_file():
        try:
            cfg = json.loads(cfg_path.read_text(encoding='utf-8-sig'))
            if isinstance(cfg, dict) and 'commercial_safe' in cfg:
                return bool(cfg['commercial_safe'])
        except (OSError, ValueError):
            pass
    return False


FFMPEG = _resolve_ffmpeg()
SR = 22050
ACCENT, CHANGE = 5, 3   # 用有标准答案的歌调的，见 音频盲测/
MOOD_GAP = .05          # 段比本曲别段高这么多才说；三首歌里 0.03 以下的差别来回乱跳
if sys.stdout:
    sys.stdout.reconfigure(encoding='utf-8')


class Stop(SystemExit):
    pass


def die(msg):
    print('不行：' + msg)
    e = Stop(2)
    e.msg = msg
    raise e


def nearest(x):
    """第几帧：正好半帧时往后取（页面里的 JS 也这么取，两边才一样）"""
    return int(np.floor(x + .5 + 1e-9))


def load(p):
    try:
        return json.loads(Path(p).read_text(encoding='utf-8-sig'))
    except (OSError, ValueError) as e:
        die(f'读不了 {p}：{e}')


def dump(p, data):
    Path(p).write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')


def ff(args, what):
    try:
        r = subprocess.run([FFMPEG, '-v', 'error', '-nostdin', *args, '-'], capture_output=True)
    except OSError:
        die(f'找不到 ffmpeg（{FFMPEG}）：装一个，或用环境变量 JSONSOUND_FFMPEG 指给它')
    if r.returncode or not r.stdout:
        die(f'{what}：{r.stderr.decode("utf-8", "replace").strip()[-400:] or "没有内容"}')
    return r.stdout


def audio(path):
    """first_pts=0：声音流比画面晚开始的话，前面补静音，时间才和画面对得上"""
    return np.frombuffer(ff(['-i', str(path), '-vn', '-ac', '1', '-af', f'aresample={SR}:async=1:first_pts=0', '-f', 'f32le'], f'解不出 {path} 的声音'), '<f4')


# ── 看歌 ──

def track(y):
    """拍子、重拍各在第几秒；还有模型每 0.02 秒打的两个分（像不像拍子、像不像第 1 拍，0–1）"""
    from beat_this.inference import Audio2Beats, Audio2Frames
    net = Audio2Beats(checkpoint_path=str(HERE / 'final0.ckpt'), device='cpu', dbn=False)
    raw = Audio2Frames.__call__(net, y, SR)
    beats, downs = net.frames2beats(*raw)
    return np.asarray(beats, float), np.asarray(downs, float), np.stack([x.sigmoid().numpy() for x in raw])


def make_bars(beats, downs, end):
    """重拍 → 小节。漏掉的重拍按小节长补上，拍数不对的小节按拍号均分（记在"拍均分"，第 1 拍仍可信）；重拍本身不放心的写进"疑" """
    if len(downs) < 4:
        die('几乎找不到重拍：这首歌可能没有明显的拍子，不适合卡点')
    unit = float(np.median(np.diff(downs)))
    counts = [int(np.sum((beats > a - .04) & (beats < b - .04))) for a, b in zip(downs, downs[1:]) if abs(b - a - unit) < .12 * unit]
    meter = int(np.bincount(counts).argmax()) if counts else 4
    edges, i = [], 0
    while i < len(downs) - 1:
        # 往后找第一个和这里隔着整数个小节的重拍；中间对不上的（模型一时听岔）扔掉，按小节长补齐
        j, k = next(((j, k) for j in range(i + 1, min(i + 9, len(downs))) if (k := round((downs[j] - downs[i]) / unit)) >= 1 and abs(downs[j] - downs[i] - k * unit) < .08 * unit), (i + 1, 0))
        a, b = downs[i], downs[j]
        for n in range(max(k, 1)):
            x, y = a + (b - a) * n / max(k, 1), a + (b - a) * (n + 1) / max(k, 1)
            on_beat = j == i + 1 and np.abs(beats - x).min() < .05
            edges.append((x, y, '长短和别的小节不一样' if not k else '' if (j == i + 1 and n == 0) or on_beat else '重拍是补的'))
        i = j
    if downs[-1] + unit * .5 < end:
        edges.append((downs[-1], downs[-1] + unit, ''))
    bars = []
    for n, (a, b, doubt) in enumerate(edges, 1):
        seen = beats[(beats > a - .04) & (beats < b - .04)]
        even = a + (b - a) * np.arange(meter) / meter
        ok = len(seen) == meter and np.abs(seen - even).max() < .25 * (b - a) / meter
        bars.append({'号': n, '起': round(a, 3), '止': round(b, 3), '拍': [round(float(t), 3) for t in (seen if ok else even)], '疑': doubt, '拍均分': not ok})
    for b in (bars[0], bars[-1]):
        b['疑'] = b['疑'] or '开头结尾的小节常认错'
    return bars, meter, unit


def spectrum(y, hop=256, n=2048, bands=96):
    import torch
    S = torch.stft(torch.from_numpy(y.copy()), n, hop, window=torch.hann_window(n), center=True, return_complex=True).abs().numpy() ** 2
    f = np.fft.rfftfreq(n, 1 / SR)
    edge = np.geomspace(40, 11000, bands + 1)
    idx = np.searchsorted(f, edge)
    B = np.stack([S[a:max(b, a + 1)].mean(0) for a, b in zip(idx, idx[1:])])
    return B, edge[:-1], np.arange(B.shape[1]) * hop / SR


HOP = 110                                                       # 5 毫秒
_erb = np.linspace(21.4 * np.log10(1 + .00437 * 35), 21.4 * np.log10(1 + .00437 * 10500), 33)
EDGE = (10 ** (_erb / 21.4) - 1) / .00437                       # 人耳分得开的 32 个频带
MID = (EDGE[1:] + EDGE[:-1]) / 2
# 同样的能量，低音和极高音听着轻一些（80 方等响曲线，比 1 千赫要多给几分贝）
HEAR = -np.interp(np.log(MID), np.log([31, 50, 80, 125, 200, 400, 1000, 2000, 3150, 5000, 8000, 10500]), [30, 20, 12.5, 8, 4, 1, 0, -1.5, -4.5, -2, 8, 11])


def ear(y):
    """每 5 毫秒、每个频带多少能量。低音用长窗才分得开"""
    import torch

    def bands(n):
        S = torch.stft(torch.from_numpy(y.copy()), n, HOP, window=torch.hann_window(n), center=True, return_complex=True).abs().numpy() ** 2 / n ** 2
        f = np.fft.rfftfreq(n, 1 / SR)
        return np.stack([S[i].sum(0) if (i := (f >= a) & (f < b)).any() else S[np.abs(f - (a + b) / 2).argmin()] for a, b in zip(EDGE, EDGE[1:])])
    return np.where((MID < 300)[:, None], bands(1024), bands(512))


def sone(p):
    """能量 → 听着多响，按频带"""
    return ((p + 1e-13) * 10 ** (HEAR / 10)[:, None]) ** .3


def force(y, bars):
    """每小节的"力" 0–9：一半看铺满（有多少频带同时到了它自己最响时的一半），一半看总能量（比最响的小 12 分贝算没有）。
    高潮和主歌听着常常一样响，差的是满不满"""
    n = sone(ear(y))
    full = (n > np.percentile(n, 90, axis=1, keepdims=True) * .5).mean(0)
    part = lambda x, h, b: x[int(b['起'] / h):max(int(b['止'] / h), int(b['起'] / h) + 1)]
    a = np.array([part(full, HOP / SR, b).mean() if len(part(full, HOP / SR, b)) else 0 for b in bars])
    d = np.array([10 * np.log10(np.mean(part(y, 1 / SR, b) ** 2) + 1e-7) if len(part(y, 1 / SR, b)) else -70 for b in bars])
    v = 4.5 * (np.clip(a / np.percentile(a, 95), 0, 1) + np.clip(1 + (d - np.percentile(d, 95)) / 12, 0, 1))
    for b, x in zip(bars, v):
        b['力'] = round(float(x), 1)
    # 连成几大段：每段至少 4 小节，段里越齐越好，多分一段要罚
    n, c1, c2 = len(v), np.concatenate([[0], np.cumsum(v)]), np.concatenate([[0], np.cumsum(v ** 2)])
    best, frm = [0] + [1e9] * n, [0] * (n + 1)
    for j in range(1, n + 1):
        for i in range(0, max(1, j - 3)):
            cost = best[i] + c2[j] - c2[i] - (c1[j] - c1[i]) ** 2 / (j - i) + 6
            if cost < best[j]:
                best[j], frm[j] = cost, i
    out, j = [], n
    while j:
        i = frm[j]
        out.insert(0, {'从': bars[i]['号'], '到': bars[j - 1]['号'], '起': bars[i]['起'], '止': bars[j - 1]['止'], '力': round(float(v[i:j].mean()), 1), '头': round(float(v[i:min(j, i + 2)].mean()), 1), '尾': round(float(v[max(i, j - 2):j].mean()), 1)})
        j = i
    return out


def digit(x, lo=5, hi=95):
    a, b = np.percentile(x, [lo, hi])
    return np.clip(np.round((x - a) / max(b - a, 1e-9) * 9), 0, 9).astype(int)


def describe(bars, B, freq, ts):
    db = lambda p: 10 * np.log10(p + 1e-9)
    at = lambda t: int(np.clip(np.searchsorted(ts, t), 0, len(ts) - 1))
    mean = np.stack([B[:, at(b['起']):max(at(b['止']), at(b['起']) + 1)].mean(1) for b in bars])
    level = {'响': db(mean.sum(1)), '低': db(mean[:, freq < 150].sum(1)), '高': db(mean[:, freq > 4000].sum(1))}
    for b, x in zip(bars, level['响']):
        if x < level['响'].max() - 40 and not b['疑']:
            b['疑'] = '几乎没声音'
    coarse = db(mean.reshape(len(bars), 12, -1).sum(2))
    coarse = np.maximum(coarse, coarse.max() - 50)
    change = np.zeros(len(bars))
    for i in range(1, len(bars)):
        change[i] = np.abs(coarse[i:i + 2].mean(0) - coarse[max(0, i - 2):i].mean(0)).mean()
    # 一处变化只标一次，标在前后两小节落差最大的那一小节：鼓正式进来的前一小节常有过门，别标早了
    amp = np.sqrt(mean.reshape(len(bars), 12, -1).sum(2))
    step = np.concatenate([[0], np.abs(np.diff(amp, axis=0)).sum(1)])
    peaks = [i for i in range(1, len(bars)) if change[i] > 0 and change[i] == change[max(0, i - 1):i + 2].max()]
    moved = np.zeros(len(bars))
    for i in peaks:
        k = max(range(max(1, i - 1), min(len(bars), i + 2)), key=lambda k: step[k])
        k = k if step[k] > 1.5 * step[i] else i
        moved[k] = max(moved[k], change[i])
    change = moved
    for k, v in [*((k, digit(v)) for k, v in level.items()), ('变', np.clip(np.round(change / max(change.max(), 6) * 9), 0, 9).astype(int))]:
        for b, x in zip(bars, v):
            b[k] = int(x)


def accents(bars, B, ts):
    """只响一次的重音：和前后 4 小节同一位置比，各个频段一起突然多出来"""
    D = 10 * np.log10(B.reshape(12, -1, B.shape[1]).sum(1) + 1e-12)
    D = np.maximum(D, D.max() - 50)
    cell = lambda b, s: D[:, (ts >= b['起'] + (b['止'] - b['起']) * s / 16) & (ts < b['起'] + (b['止'] - b['起']) * (s + 1) / 16)]
    G = np.stack([np.stack([c.mean(1) if (c := cell(b, s)).size else np.full(12, D.min()) for s in range(16)]) for b in bars])
    score = np.zeros(G.shape[:2])
    for i in range(len(bars)):
        near = [j for j in range(max(0, i - 4), min(len(bars), i + 5)) if j != i]
        score[i] = np.maximum(0, G[i] - G[near].max(0)).mean(1)
    flat, out = score.ravel(), []
    for k in np.argsort(-flat):
        if flat[k] < ACCENT or len(out) == 8:
            break
        b, s = bars[k // 16], k % 16
        if any(abs(k - o) < 16 for o, _ in out):   # 余音也算在同一下里
            continue
        lo = b['起'] + (b['止'] - b['起']) * (s - 1) / 16
        w = np.flatnonzero((ts >= lo) & (ts < lo + (b['止'] - b['起']) / 8))
        rise = np.array([D[:, min(x + 4, D.shape[1] - 1)].mean() - D[:, max(x - 4, 0)].mean() for x in w])
        t = float(ts[w[rise.argmax()]])
        out.append((k, {'秒': round(t, 3), '位置': where(bars, t), '强': round(float(flat[k]), 1)}))
    return sorted((x for _, x in out), key=lambda x: x['秒'])


def draw(path, bars, B, freq, ts, acc, per=16):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    plt.rcParams['font.sans-serif'] = ['Microsoft YaHei']
    D = 10 * np.log10(B + 1e-9)
    top = np.percentile(D, 99.7)
    loud = np.sqrt(B.sum(0))
    rows = [bars[i:i + per] for i in range(0, len(bars), per)]
    unit = np.median([b['止'] - b['起'] for b in bars])
    pages = [rows[i:i + 6] for i in range(0, len(rows), 6)]
    files = []
    for p, page in enumerate(pages):
        fig, ax = plt.subplots(len(page) * 2, 1, figsize=(20, 3.7 * len(page) + .4), squeeze=False, gridspec_kw={'height_ratios': [3, 1] * len(page), 'hspace': .34})
        for r, row in enumerate(page):
            a, c = ax[2 * r][0], ax[2 * r + 1][0]
            x0, x1 = row[0]['起'], max(row[-1]['止'], row[0]['起'] + per * unit)
            w = (ts >= x0) & (ts <= x1)
            a.pcolormesh(ts[w], np.arange(len(freq)), D[:, w], cmap='magma', vmin=top - 65, vmax=top, shading='nearest', rasterized=True)
            c.fill_between(ts[w], loud[w], color='#4a90d9')
            c.set_ylim(0, np.percentile(loud, 99.8))
            for b in row:
                if b['疑']:
                    a.axvspan(b['起'], b['止'], color='red', alpha=.28, lw=0)
                a.text((b['起'] + b['止']) / 2, len(freq) + 2, f"{b['号']}{'?' if b['疑'] else ''}{' ' + b['段'] if '段' in b else ''}{' ★' if b.get('高潮') else ''}", ha='center', va='bottom', fontsize=15, fontweight='bold', color='red' if b['疑'] else 'black')
                for k, t in enumerate(b['拍']):
                    for z in (a, c):
                        z.axvline(t, color='cyan' if k == 0 else 'white' if z is a else 'gray', lw=1.6 if k == 0 else .6, alpha=.95 if k == 0 else .6)
                if b['变'] >= CHANGE:
                    a.axvline(b['起'], color='#39ff14', lw=4)
            for x in acc:
                if x0 <= x['秒'] < row[-1]['止']:
                    a.plot(x['秒'], len(freq) - 5, marker='v', color='yellow', ms=13)
            for z in (a, c):
                z.set_xlim(x0, x1); z.set_yticks([]); z.set_xticks([])
            a.set_ylim(0, len(freq))
            c.set_xticks([b['起'] for b in row[::2]], [f"{b['起']:.1f}s" for b in row[::2]], fontsize=9)
        f = path if len(pages) == 1 else path.with_name(f'{path.stem}{p + 1}{path.suffix}')
        fig.savefig(f, dpi=75, bbox_inches='tight')
        plt.close(fig)
        files.append(f)
    return files


HEAR_STEPS = ('读取声音', '认拍子和重拍', '算频谱和响度')


def hear(src, say=lambda step: None):
    """say：每开始一步就叫一声（HEAR_STEPS 里的名字），窗口拿它显示走到哪了"""
    say(HEAR_STEPS[0])
    y = audio(src)
    say(HEAR_STEPS[1])
    beats, downs, score = track(y)
    bars, meter, unit = make_bars(beats, downs, len(y) / SR)
    say(HEAR_STEPS[2])
    B, freq, ts = spectrum(y)
    describe(bars, B, freq, ts)
    sheet = {'歌': str(Path(src).resolve()), '时长': round(len(y) / SR, 3), '速度': round(60 * meter / unit, 1), '每小节拍': meter, '小节': bars, '轻重': force(y, bars), '重音': accents(bars, B, ts)}
    # 整首靠不靠得住：红的太多，或者两个重拍之间数出来的拍数不齐（三拍子最容易这样）
    n = np.array([np.sum((beats > a - .04) & (beats < b - .04)) for a, b in zip(downs, downs[1:])])
    if sum(1 for b in bars if b['疑']) > .25 * len(bars):
        sheet['提醒'] = '很多小节不放心，这首歌的拍子认得不稳'
    elif meter == 1 or np.mean(n == meter) < .7:
        sheet['提醒'] = '每小节几拍数得不齐，先听一遍再用'
    return sheet, unit, (B, freq, ts), {'拍': beats, '重拍': downs, '分': score}


def _data_root():
    override = os.environ.get('JSONSOUND_DATA_DIR')
    if override:
        return Path(override).resolve()
    return Path(os.environ.get('LOCALAPPDATA') or Path.home() / '.local/share') / '听音改片'


KEPT = _data_root()
KEEP_SPLITS = 50                                                # 拆层最多留几首（C 盘，一首一两百 MB）
sha = lambda p: hashlib.sha256(Path(p).read_bytes()).hexdigest()[:24]


def marks(src):
    """主人在听音窗口里标的高潮，按歌的内容记，一首一个小文件：[[起秒, 止秒], …]，还没标结束的止是 null"""
    f = KEPT / '标记' / f'{sha(src)}.json'
    got = load(f)['高潮'] if f.exists() else []
    if got and not isinstance(got[0], list):   # 最早的写法：进、出各标一下，连着记
        got = [[a, b] for a, b in zip(got[::2], [*got[1::2], None])]
    return f, got


def sections(src):
    """模型认的段落和风格。第一次半分钟上下，之后读记录。认不了就说为什么，不耽误别的"""
    if is_commercial_safe():
        return {
            '跳过': True,
            '商业安全': True,
            '原因': 'commercial_safe 模式已启用：已跳过非商用段落与风格情绪模型（SongFormer / MuQ-MuLan）',
            '段': [],
            '风格': [],
        }
    f = _data_root() / '听段' / f'{sha(src)}-{sha(HERE / "听段.py")[:8]}.json'
    if f.exists():
        return load(f)
    py = _env_python('听段')
    try:
        bg_threads = str(max(1, min(2, (os.cpu_count() or 4) // 2)))
        bg_env = {**os.environ, 'OMP_NUM_THREADS': bg_threads, 'MKL_NUM_THREADS': bg_threads, 'OPENBLAS_NUM_THREADS': bg_threads, 'TORCH_NUM_THREADS': bg_threads}
        bg_flags = getattr(subprocess, 'CREATE_NO_WINDOW', 0) | getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0)
        r = subprocess.run([py, HERE / '听段.py', Path(src).resolve()], capture_output=True, encoding='utf-8', errors='replace', timeout=600, env=bg_env, creationflags=bg_flags)
        got = json.loads(r.stdout.splitlines()[-1]) if r.returncode == 0 else None
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired) as e:
        return {'错': str(e)[:200]}
    if not got:
        return {'错': (r.stderr.strip().splitlines() or ['没说原因'])[-1][:200]}
    got['风格'] = [a for a, x in got['风格'] if x >= .3][:2]   # 低于 0.3 的基本是瞎猜
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(f'.{os.getpid()}')
    tmp.write_text(json.dumps(got, ensure_ascii=False), encoding='utf-8'); os.replace(tmp, f)
    return got


def lyrics(src):
    """每句歌词和起止秒（Whisper，见 听词.py）。第一次十几秒，之后读记录。听不了就说为什么，不耽误别的"""
    f = _data_root() / '听词' / f'{sha(src)}-{sha(HERE / "听词.py")[:8]}.json'
    if f.exists():
        return load(f)
    py = _env_python('听段')
    try:
        r = subprocess.run([py, HERE / '听词.py', Path(src).resolve()], capture_output=True, encoding='utf-8', errors='replace', timeout=600, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        got = json.loads(r.stdout.splitlines()[-1]) if r.returncode == 0 else None
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired) as e:
        return {'错': str(e)[:200]}
    if not got:
        return {'错': (r.stderr.strip().splitlines() or ['没说原因'])[-1][:200]}
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(f'.{os.getpid()}')
    tmp.write_text(json.dumps(got, ensure_ascii=False), encoding='utf-8'); os.replace(tmp, f)
    return got


def layers(src, make=False, again=False):
    """拆好的几层：[{名, 属于, 文件, 响}…]，文件换成完整路径。没拆过又没说要拆，给 None；拆不了就说为什么。
    拆层.py 改过以后，旧版拆的照样拿来用（只是"其他"分得粗些），不重拆；again 才按新版重拆"""
    box = _data_root() / '拆层'
    d = box / f'{sha(src)}-{sha(HERE / "拆层.py")[:8]}'
    old = sorted((x for x in box.glob(f'{sha(src)}-*') if (x / '层.json').exists()), key=lambda x: -(x / '层.json').stat().st_mtime) if box.exists() else []
    if not (d / '层.json').exists() and old and not again:
        d = old[0]
    if not (d / '层.json').exists():
        if not make and not again:
            return None
        box.mkdir(parents=True, exist_ok=True)
        py = _env_python('分轨')
        try:
            r = subprocess.run([py, HERE / '拆层.py', Path(src).resolve(), d], capture_output=True, encoding='utf-8', errors='replace', timeout=1200, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
        except (OSError, subprocess.TimeoutExpired) as e:
            return {'错': str(e)[:200]}
        if not (d / '层.json').exists():
            return {'错': (r.stderr.strip().splitlines() or ['没说原因'])[-1][:200]}
        for x in old:                                                       # 同一首的旧版拆法删掉
            shutil.rmtree(x, ignore_errors=True)
        for x in sorted((x for x in box.iterdir() if (x / '层.json').exists()), key=lambda x: -(x / '层.json').stat().st_mtime)[KEEP_SPLITS:]:   # 一首一两百 MB，只留最近这么多首
            shutil.rmtree(x, ignore_errors=True)
    os.utime(d / '层.json')
    return [{**x, '文件': str(d / x['文件'])} for x in load(d / '层.json')]


def by_layer(bars, got):
    """每小节各层多响；哪层停了、哪层回来了；伴奏临时停一口；鼓点"""
    Y = {x['名']: audio(x['文件']) for x in got}
    main = [x['名'] for x in got if not x['属于']]
    db = lambda p: 10 * np.log10(p + 1e-9)
    cut = lambda y, a, b: y[int(a * SR):max(int(b * SR), int(a * SR) + 1)]
    P = {k: np.array([np.mean(cut(y, b['起'], b['止']) ** 2) if b['起'] * SR < len(y) else 0 for b in bars]) for k, y in Y.items()}
    top = db(max(P[k].max() for k in main))
    events = []
    for k, p in P.items():
        v = db(p) - top
        ref = np.median(np.sort(v)[len(v) // 2:])
        for b, x in zip(bars, v):
            b.setdefault('层', {})[k] = int(np.clip(round(9 + x / 3), 0, 9))   # 9＝这首歌里最响的一层最响的一小节，每小 3 dB 减 1
        if k not in main or ref < -35:
            continue
        half = db(np.array([np.mean(cut(Y[k], b['起'], (b['起'] + b['止']) / 2) ** 2) if b['起'] * SR < len(Y[k]) else 0 for b in bars])) - top
        on, gone = v[0] > ref - 12, 0
        for i in range(1, len(v)):
            if on and v[i] < ref - 15:
                on, gone = False, i
                events.append((i, 'a', k, 0))
            elif not on and v[i] > ref - 8:
                on = True
                i += half[i] < ref - 15 and i + 1 < len(v) and v[i + 1] > ref - 8   # 只在小节末尾垫了一下，下一小节才算真进来
                events.append((i, 'b', k, i - gone))
    for i, what, k, n in sorted(events):
        bars[i].setdefault('层变', []).append(f'{k}停了' if what == 'a' else f'{k}进来' if n == i else f'{k}回来（空了 {n} 小节）')
    # 一口空白：小节末尾一两拍，鼓和贝斯、其他一起小下去，下一小节第 1 拍又响起来
    back = sum(Y[k] for k in main if k != '人声')
    for b, c in zip(bars, bars[1:]):
        ticks = [*b['拍'], b['止']]
        v = [db(np.mean(cut(back, s, e - .03) ** 2)) for s, e in zip(ticks, ticks[1:])]
        hit = db(np.mean(cut(back, c['起'], c['拍'][1] if len(c['拍']) > 1 else c['止']) ** 2))
        n = next((n for n in (2, 1) if len(v) > n and max(v[-n:]) < min(hit, np.mean(v[:-n])) - 10), 0)
        if n and hit > top - 12:
            b.setdefault('层变', []).append(f'最后 {n} 拍伴奏停住，下一小节砸下来')
    # 鼓点：鼓那层每 5 毫秒看一次，突然变响的地方
    import torch
    y, hop = Y['鼓'], 110
    S = torch.stft(torch.from_numpy(y.copy()), 512, hop, window=torch.hann_window(512), center=True, return_complex=True).abs().numpy() ** 2
    f = np.fft.rfftfreq(512, 1 / SR)
    T = db(S.sum(0))
    rise = np.maximum(0, T - np.concatenate([np.full(4, T[0]), T[:-4]]))
    band = {'低': S[f < 150].sum(0), '中': S[(f >= 150) & (f < 2500)].sum(0), '高': S[f >= 4000].sum(0)}
    norm = {k: np.percentile(v, 99.5) + 1e-12 for k, v in band.items()}
    loud, hits = np.percentile(T, 99.8), []
    ms = SR // 1000
    E = np.convolve(np.sqrt((y[:len(y) // ms * ms].reshape(-1, ms) ** 2).mean(1)), np.ones(4) / 4, 'same')
    def start(t):   # 上面那样找只准到 10 毫秒。回到波形，从最响处往前退，退到还只有一成响的那一刻
        a = max(0, int(t * SR / ms) - 25)
        w = E[a:a + 90]
        k = 20 + int(w[20:].argmax()) if len(w) > 20 else 0
        low = w[:20].min() if len(w) > 20 else 0
        while k > 0 and w[k] > low + (w[20:].max() - low) * .1:
            k -= 1
        return (a + k) * ms / SR
    for i in range(12, len(T) - 12):
        if rise[i] > 5 and rise[i] == rise[i - 12:i + 13].max() and (h := T[i:i + 8].max()) > loud - 22:
            t = start((i - 2) * hop / SR)
            if bars[0]['起'] - .05 < t < bars[-1]['止']:
                hits.append({'秒': round(t, 3), '位置': where(bars, t), '响': int(np.clip(round(9 + (h - loud) / 2.5), 0, 9)), '像': max(band, key=lambda k: band[k][i:i + 8].max() / norm[k])})
    return hits


ON, FULL = 5, 1        # 编曲表：一层某小节离它自己最响的小节不到 5 格（15 dB）、又过了 1 格（比整首最响的一层小 24 dB 以内）才算"有"；离最响 1 格内算"满"


def band_map(bars, got, meter):
    """编曲表：每小节谁在响。鼓再按声音高低分成底鼓、第 2/4 拍的军鼓或拍手、踩镲；"其他"拆过就用拆出来的乐器代替"其他"。
    返回 (行名, 每行每小节 0 没有 / 1 有 / 2 满)，并给每小节写上 b['有']"""
    import torch
    db = lambda p: 10 * np.log10(p + 1e-12)
    Y = {x['名']: x['文件'] for x in got}
    subs = [x['名'] for x in got if x['属于']]
    y = audio(Y['鼓'])
    S = torch.stft(torch.from_numpy(y.copy()), 1024, 256, window=torch.hann_window(1024), return_complex=True).abs().numpy() ** 2
    f, fr = np.fft.rfftfreq(1024, 1 / SR), lambda t: max(0, int(t * SR / 256))
    low, mid, high = S[f < 120].sum(0), S[(f >= 1500) & (f < 5000)].sum(0), S[f >= 7000].sum(0)
    cut = lambda v, b: v[fr(b['起']):max(fr(b['止']), fr(b['起']) + 1)]
    drum_on = [b['层']['鼓'] >= FULL for b in bars]
    def part(e):        # 鼓件只和自己比：鼓那层这小节在响，这个频段又离它自己最响的小节不到 15 dB
        v = np.array([db(cut(e, b).mean()) for b in bars])
        peak = np.percentile(v[drum_on] if any(drum_on) else v, 95)
        return [0 if not o or x < peak - 3 * ON else 2 if x >= peak - 3 else 1 for o, x in zip(drum_on, v)]
    def back(b):        # 第 2、4 拍比第 1、3 拍和半拍处响多少（中高频，打下去 0.1 秒内的峰）
        if meter != 4 or len(b['拍']) < 4:
            return -99.
        ticks = [*b['拍'], b['止']]
        pk = lambda t: mid[fr(t - .02):fr(t + .1)].max(initial=0)
        on = [pk(ticks[i]) for i in (1, 3)]
        off = [pk(ticks[i]) for i in (0, 2)] + [pk((ticks[i] + ticks[i + 1]) / 2) for i in range(4)]
        return db(min(on)) - db(np.median(off))
    out = {'底鼓': part(low), '2·4拍': [0 if not o else 2 if (d := back(b)) > 8 else 1 if d > 4 else 0 for o, b in zip(drum_on, bars)], '踩镲': part(high)}   # 2·4拍：第 2、4 拍比别的拍响 4 dB 以上，8 dB 以上算满
    for k in ['贝斯', *(subs or ['其他']), '人声']:
        v = np.array([b['层'][k] for b in bars])
        peak = np.percentile(v, 95)
        out[k] = [0 if x < FULL or x < peak - ON else 2 if x >= peak - 1 else 1 for x in v]
    for i, b in enumerate(bars):
        b['有'] = [k for k in out if out[k][i]]
    return list(out), out


def sections_of(bars, out):
    """把编曲表并成一块一块：谁进来、谁停了（连着两小节以上才算）就切一刀，模型认的段落开头也切。
    每块写有谁，和上一块比多了谁、少了谁；块名用它所在的模型段落"""
    def steady(v):      # 只响或只停一小节的当没变
        v = [bool(x) for x in v]
        for i in range(1, len(v) - 1):
            if v[i] != v[i - 1] and v[i] != v[i + 1]:
                v[i] = v[i - 1]
        return v
    S = {k: steady(v) for k, v in out.items()}
    sets = [frozenset(k for k in S if S[k][i]) for i in range(len(bars))]
    cut = [i for i in range(len(bars)) if i == 0 or bars[i].get('段') or sets[i] != sets[i - 1]]
    keep = [0]
    for i in cut[1:]:                   # 碎块并进前一块：编曲变了的至少隔 4 小节才切，模型段落开头至少隔 2 小节
        if i - keep[-1] >= (2 if bars[i].get('段') else 4):
            keep.append(i)
    cut = keep
    name, res, before = '', [], None
    for i, b in enumerate(bars):
        name = b.get('段', name)
        b['_段'] = name
    for a, z in zip(cut, [*cut[1:], len(bars)]):
        has = [k for k in S if sum(S[k][a:z]) * 2 >= z - a]
        res.append({'段': bars[a].pop('_段'), '从': a + 1, '到': z, '有': has, '多了': [k for k in has if before is not None and k not in before], '少了': [k for k in before or [] if k not in has]})
        before = has
    for b in bars:
        b.pop('_段', None)
    return res


def lead(bars, got, drums):
    """每个时刻谁最抢耳朵。各层放回整首里，按人耳的频带算还听得见多少，再看哪一刻突然冒出来。被别的声音盖住的不算。
    "其他"拆细过的，就让拆出来的乐器（钢琴、铜管……）各自上场比；"其他"里没拆出来的剩下部分，仍叫"其他"一起比"""
    Y = {x['名']: audio(x['文件']) for x in got if not x['属于']}
    subs = {x['名']: audio(x['文件']) for x in got if x['属于'] == '其他'}
    if subs and '其他' in Y:
        n = min(map(len, [*Y.values(), *subs.values()]))
        rest = Y.pop('其他')[:n] - sum(v[:n] for v in subs.values())
        Y = {k: v[:n] for k, v in Y.items()} | {k: v[:n] for k, v in subs.items()}
        if np.mean(rest ** 2) > 1e-3 * max(np.mean(v ** 2) for v in Y.values()):      # 剩下的不是零头才算一层
            Y['其他'] = rest
    size, hop = min(map(len, Y.values())), HOP
    P = {k: ear(y[:size]) for k, y in Y.items()}
    total = sum(P.values()) + 1e-13
    loud = sone(total)
    win = np.lib.stride_tricks.sliding_window_view

    def rise(x):   # 后 60 毫秒里最响处，比前 80 毫秒多出来多少；只算多出来的频带
        before = win(np.pad(x, ((0, 0), (16, 0)), mode='edge')[:, :-1], 16, axis=1).mean(-1)
        after = win(np.pad(x, ((0, 0), (1, 12)), mode='edge'), 3, axis=1).mean(-1)
        return np.maximum(0, win(after, 12, axis=1).max(-1)[:, :x.shape[1]] - before)
    N = {k: loud * p / total for k, p in P.items()}
    up = {k: rise(x) for k, x in N.items()}
    whole = rise(loud).sum(0)
    top = np.percentile([whole[max(0, int(b['起'] * SR / hop)):max(1, int(b['止'] * SR / hop))].max(initial=0) for b in bars], 90) + 1e-12
    out = []
    for i in range(20, len(whole) - 20):
        if whole[i] < top * .15 or whole[i] != whole[i - 14:i + 15].max():
            continue
        part = {k: float(v[:, i - 3:i + 10].sum(0).max()) for k, v in up.items()}
        who = max(part, key=part.get)
        # 响起来的那一刻：领头那层走到一半高的时候
        w = (N[who] * (up[who][:, i] > 0)[:, None])[:, i - 8:i + 20].sum(0)
        a, z = w[:8].mean(), w[8:].max()
        t = (i - 8 + next((j for j in range(6, len(w)) if w[j] >= (a + z) / 2), 8)) * hop / SR
        near = [d for d in drums if abs(d['秒'] - t) < .06]
        if near and part.get('鼓', 0) > .5 * part[who]:   # 同时有鼓，鼓的时刻更准
            t = max(near, key=lambda d: d['响'])['秒']
        if not bars[0]['起'] - .05 < t < bars[-1]['止'] or out and t - out[-1]['秒'] < .06:
            continue
        kind = {'低': '底鼓'}.get(max(near, key=lambda d: d['响'])['像'], '鼓') if near and who == '鼓' else who
        out.append({'秒': round(t, 3), '位置': where(bars, t), '抢': round(min(9., float(whole[i] / top * 9)), 1), '谁': kind, '该多大': round(min(9., float(whole[i] / top * 9)) * next((b['力'] for b in reversed(bars) if b['起'] <= t + .02), 9) / 9, 1), '各层': {k: round(v / top * 9, 1) for k, v in part.items() if v > top * .1}})
    return out


def draw_layers(path, bars, got):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    plt.rcParams['font.sans-serif'] = ['Microsoft YaHei']
    fig, ax = plt.subplots(len(got), 1, figsize=(24, 1.5 * len(got) + .6), sharex=True, squeeze=False)
    for a, x in zip(ax[:, 0], got):
        a.fill_between(np.arange(len(x['响'])) / 20, x['响'], color='#b07cd8' if x['属于'] else '#4a90d9', lw=0)
        a.set_ylabel(x['名'], rotation=0, ha='right', va='center', fontsize=15 if not x['属于'] else 12)
        a.set_ylim(0, 1); a.set_yticks([]); a.margins(x=0)
        for b in bars:
            a.axvline(b['起'], color='#39a012' if b.get('段') else '#c8ced2', lw=2 if b.get('段') else .4)
    for b in bars:
        if b.get('段') or b.get('高潮') and not bars[b['号'] - 2].get('高潮'):
            ax[0][0].text(b['起'], 1.04, f"{b['号']}{b.get('段', '')}{'★' if b.get('高潮') else ''}", fontsize=13)
    ax[-1][0].set_xticks([b['起'] for b in bars[::4]], [b['号'] for b in bars[::4]], fontsize=10)
    fig.savefig(path, dpi=70, bbox_inches='tight')
    plt.close(fig)
    return path


def look(a):
    src = Path(a.歌)
    song, unit, (B, freq, ts), _ = hear(src)
    bars, meter, acc = song['小节'], song['每小节拍'], song['重音']
    out = Path(a.o) if a.o else src.parent
    out.mkdir(parents=True, exist_ok=True)
    near = lambda t: min(bars, key=lambda b: abs(b['起'] - t))['号']
    told = []
    for t, z in marks(src)[1]:
        i, j = near(t), near(z) - 1 if z is not None and z < bars[-1]['止'] - .5 * unit else bars[-1]['号'] if z is not None else None
        told.append(f'第 {i}–{j} 小节（{bars[i - 1]["起"]:.2f}–{bars[j - 1]["止"]:.2f} 秒）' if j else f'从第 {i} 小节起（{bars[i - 1]["起"]:.2f} 秒），没标结束')
        for b in bars[i - 1:j or i]:
            b['高潮'] = True
    heard = sections(src)
    for p in heard.get('段', []):
        bars[near(p['起']) - 1]['段'] = p['名']
    song['风格'] = heard.get('风格', [])
    if '情绪' in heard:
        song['情绪'] = heard['情绪']
    if heard.get('跳过'):
        song['商业安全'] = True
        song['段落模型跳过'] = heard.get('原因', '')
    words = lyrics(src)
    if '句' in words:
        song['歌词'] = [{'位置': where(bars, a), '秒': a, '止': b, '词': t} for a, b, t in words['句']]
    got = layers(src, a.拆 or a.重拆, a.重拆)
    if (a.拆 or a.重拆) and isinstance(got, dict):
        die('拆不了层：' + got['错'])
    if not got:     # 没拆：重点直接从整首的高低音图谱算。12-07 两首歌比过，和拆过的 97–98% 在 1 帧内，抢 6 以上 100%；拆只多给"谁"
        song['重点'] = lead(bars, [{'名': '整首', '文件': str(src), '属于': None}], [])
    if got:
        song['鼓点'] = by_layer(bars, got)
        song['重点'] = lead(bars, got, song['鼓点'])
        song['层'] = {x['名']: x['文件'] for x in got}
        rows, table = band_map(bars, got, meter)
        song['编曲表'] = {'行': rows, '每小节': table, '段': sections_of(bars, table)}
        if '歌词' in song:      # 拆过层就知道哪小节没人声：那里"听到"的歌词是 Whisper 编的（纯音乐最常编 "Thank you."）
            no_voice = lambda t: not table['人声'][next((b['号'] for b in reversed(bars) if b['起'] <= t + .02), 1) - 1]
            song['歌词'] = [x for x in song['歌词'] if not (no_voice(x['秒']) and no_voice((x['秒'] + x['止']) / 2))]
            words['句'] = [w for w in words['句'] if any(x['秒'] == w[0] for x in song['歌词'])]
    doubt = [b for b in bars if b['疑']]
    sheet = out / f'{src.stem}.谱.json'
    dump(sheet, song)
    pics = draw(out / f'{src.stem}.谱.png', bars, B, freq, ts, acc)
    if got:
        pics.append(draw_layers(out / f'{src.stem}.层.png', bars, got))
    print(f'{src.name}  {song['时长']:.1f} 秒  约 {60 * meter / unit:.0f} 拍/分  每小节 {meter} 拍（{unit:.2f} 秒）  共 {len(bars)} 小节')
    if '提醒' in song:
        print(f'!! {song["提醒"]}（{len(doubt)}/{len(bars)} 小节不放心）。换一首，或请人听一遍再用')
    names = [x['名'] for x in got or [] if not x['属于']]
    print('小节  起秒   力  响低高变' + (f"  {' '.join(names)}" if got else '') + '  （0–9，和这首歌自己比；变＝和前两小节差多少' + ('；各层每小 1 就是小 3 分贝）' if got else '）'))
    for b in bars:
        print(f"{b['号']:>4} {b['起']:7.2f}  {b['力']:3.1f}  {b['响']} {b['低']} {b['高']} {b['变']}" + (f"   {'   '.join(str(b['层'][k]) for k in names)} " if got else '') + ('  ←变' if b['变'] >= CHANGE else '') + (f"  【{b['段']}】" if '段' in b else '') + ('  ★高潮' if b.get('高潮') else '') + (f"  ？{b['疑']}" if b['疑'] else '  拍均分' if b['拍均分'] else '') + ''.join(f'  ·{x}' for x in b.get('层变', [])))
    print('轻重（力 0–9，画面的劲跟着它走）：')
    for s in song['轻重']:
        print(f"  {s['从']:>3}–{s['到']:<3} {s['起']:6.1f}–{s['止']:<6.1f} 秒  力 {s['力']:3.1f}  {'▇' * round(s['力'] * 2)}" + ('  一路往上' if s['尾'] - s['头'] > 2 else '  一路往下' if s['头'] - s['尾'] > 2 else ''))
    print('主人标的高潮（以这个为准）：' + '；'.join(told) if told else '主人没标高潮。可以先用【副歌】，拿不准就请主人在"听音"窗口里标')
    if heard.get('跳过'):
        print(heard.get('原因', 'commercial_safe 模式已跳过非商用段落与风格情绪模型'))
    else:
        print('段落和风格没认出来：' + heard['错'] if '错' in heard else f'风格像：{"、".join(song["风格"]) or "认不准"}。【】是模型认的段落开头：副歌比较可信，别的名字常认错，只当线索')
    if '情绪' in song:
        mood = song['情绪']
        print('情绪（MuQ-MuLan 拿整首和情绪词比；数只能比大小，和别的歌比才有意义）：' + '、'.join(f'{a}{x:+.2f}' for a, x in mood['整首'][:4]))
        for s in mood['段']:
            up = [f'{a}{x:+.2f}' for a, x in sorted(s['比别段'].items(), key=lambda kv: -kv[1]) if x >= MOOD_GAP][:2]
            if up:
                print(f"  {s['起']:6.1f}–{s['止']:<6.1f} 秒【{s['名']}】比本曲别段更{'、'.join(up)}")
        print(f'  （只列比别段高 {MOOD_GAP} 以上的。整首的气质可信，段和段的差别只当线索；歌词意思变了的地方要靠下面的歌词自己读）')
    if '句' in words:
        print(f"歌词（Whisper 听的，{words['语言']}，同音字会错；时间准到半秒上下，句头常偏早，只拿来认在哪一小节，卡拍子还看重点和鼓点）：" if words['句'] else '没听到歌词（纯音乐，或唱得太糊）')
        for x in song['歌词']:
            print(f"  {x['位置']:<11}{x['秒']:6.1f}  {x['词']}")
    else:
        print('歌词没听成：' + words.get('错', '没说原因'))
    if acc:
        print('只响一次的重音：' + '，'.join(f"{x['位置']}（{x['秒']:.2f} 秒）" for x in acc))
    if got:
        print(f"鼓点 {len(song['鼓点'])} 个，在谱的“鼓点”里（位置、秒、多响；像“低”的一定是底鼓，“中”可能是底鼓也可能是军鼓）。")
        show_map(bars, song['编曲表'], got)
    print(f"重点 {len(song['重点'])} 个，在谱的“重点”里：整首听下来每一刻什么最抢耳朵（抢 0–9）。卡点先看它：抢 3 以上都要有动作碰在那一帧；动作多大看“该多大”（抢 × 力 ÷ 9），不看抢；相差半拍以内的两个，卡更抢的。"
          + ("“谁”：鼓、底鼓、贝斯、人声，“其他”拆细过就写拆出来的乐器" if got else "没拆，“谁”都写“整首”；剪辑够用，要知道是什么乐器、谁进谁出（编曲表）再加 --拆（多等两到五分钟）"))
    for b in bars:
        x = [h for h in song['重点'] if b['起'] - .03 <= h['秒'] < b['止'] - .03 and h['该多大'] >= 4.5]
        if x and b.get('高潮'):
            print(f"  {b['号']:>3} 小节：" + '  '.join(f"{h['位置']} {h['谁']}{h['该多大']:.0f}" for h in x))
    print('谱：', sheet)
    print('图（一定要看）：', *pics)


def show_map(bars, m, got):
    """把编曲表打出来：一格一小节，段和段之间一条竖线；下面一段一行，写这段有谁、比上一段多了谁少了谁"""
    rows, table, secs = m['行'], m['每小节'], m['段']
    start = {s['从'] - 1 for s in secs[1:]}
    line = lambda cells: ''.join(('|' if i in start else '') + c for i, c in enumerate(cells))
    head = [' '] * len(bars)
    for s in secs:
        tag = f"{s['从']}{s['段']}"
        for j, ch in enumerate(tag[:max(1, s['到'] - s['从'] + 1)]):
            head[s['从'] - 1 + j] = ch
    sure = {x['名']: x for x in got if x['属于']}
    print('编曲表（一格一小节：█ 满（离这层最响的小节 3 dB 内）  ▓ 有  · 没有；竖线是模型认的段落开头）')
    print('  鼓按声音高低分：底鼓＝120 Hz 以下；2·4拍＝第 2、4 拍比别的拍明显响，多半是军鼓或拍手；踩镲＝7000 Hz 以上（也含镲片、沙锤）')
    if sure:
        print('  “其他”拆出来的乐器：不带“像”的是两个模型（拆的和认的）都这么说；带“像”的只有一个这么说或都拿不准，当线索。合成器能学任何乐器，最常是“像…”')
    w = max(len(k) for k in rows) + 2
    print(f"{'':{w}s}  " + line(head))
    for k in rows:
        print(f"{k:{w}s}  " + line('·▓█'[x] for x in table[k]))
    for s in secs:
        more = (f"；多了 {'、'.join(s['多了'])}" if s['多了'] else '') + (f"；少了 {'、'.join(s['少了'])}" if s['少了'] else '')
        print(f"  {s['从']:>3}–{s['到']:<3}{('【' + s['段'] + '】') if s['段'] else '':6s} 有 {'、'.join(s['有']) or '（没有）'}{more}")
    first = sorted((next(i for i, x in enumerate(v) if x and (i + 1 >= len(v) or v[i + 1])), k) for k, v in table.items() if sum(v) and any(x and (i + 1 >= len(v) or v[i + 1]) for i, x in enumerate(v)))
    print('  进场顺序：' + ' → '.join(f'{k} {i + 1}' for i, k in first) + '（连着响两小节才算进场）')


# ── 排 ──

def where(bars, t):
    b = next((b for b in reversed(bars) if b['起'] <= t + .02), bars[0])
    ticks = [*b['拍'], b['止']]
    k = max(i for i in range(len(b['拍'])) if i == 0 or ticks[i] <= t + .02)
    part = round((t - ticks[k]) / (ticks[k + 1] - ticks[k]) * 4) / 4
    if part >= 1:   # 离下一拍更近
        k, part = k + 1, 0
        if k == len(b['拍']) and b['号'] < len(bars):
            return f"{b['号'] + 1}.1"
    return f"{b['号']}.{min(k, len(b['拍']) - 1) + 1}" + (f'+{part:g}' if part > 0 else '')


POS = re.compile(r'^(\d+)\.(\d+)(?:\+(\d*\.?\d+))?(?:([+-]\d+)帧)?$')


def seconds(bars, pos):
    m = POS.match(str(pos).strip())
    if not m:
        die(f'位置写成"小节.拍"，后面可以再加几分之几拍或几帧，例如 "9.1"、"9.2+0.5"、"9.1-2帧"（要加引号），不是 {pos!r}')
    n, k, part = int(m[1]), int(m[2]), float(m[3] or 0)
    if not 1 <= n <= len(bars):
        die(f'{pos}：这首歌只有第 1–{len(bars)} 小节')
    b = bars[n - 1]
    if not 1 <= k <= len(b['拍']) or part >= 1:
        die(f'{pos}：第 {n} 小节只有 {len(b["拍"])} 拍，"+" 后面要小于 1')
    ticks = [*b['拍'], b['止']]
    return ticks[k - 1] + part * (ticks[k] - ticks[k - 1]), b


def sound_at(sheet, spot, t):
    """位置 spot（拍子格子上是第 t 秒）真正该对的那一刻：那里最抢耳朵的声音响起来的时候；没有够抢的，对鼓；都没有，就是格子"""
    if hit := [h for h in sheet.get('重点', []) if h['位置'] == spot and h['抢'] >= 3]:
        return max(hit, key=lambda h: h['抢'])['秒']
    if hit := [h for h in sheet.get('鼓点', []) if h['位置'] == spot or abs(h['秒'] - t) < .02]:
        return min(hit, key=lambda h: abs(h['秒'] - t))['秒']
    return t


def sounds(sheet):
    """每个有声音的位置对到第几秒。改片的页面照这张表算，和"排"是同一个规则"""
    bars = sheet['小节']
    spots = {h['位置'] for k in ('重点', '鼓点') for h in sheet.get(k, [])} | {f"{b['号']}.{i}" for b in bars for i in range(1, len(b['拍']) + 1)}
    return {p: sound_at(sheet, p, seconds(bars, p)[0]) for p in spots}


def arrange(a):
    src = Path(a.剪辑)
    plan = load(src)
    for k in ('谱', '起', '止', '帧率'):
        if k not in plan:
            die(f'剪辑里缺"{k}"')
    sheet = load(src.parent / plan['谱'])
    bars, fps = sheet['小节'], plan['帧率']
    t0, t1 = seconds(bars, plan['起'])[0], seconds(bars, plan['止'])[0]
    if t1 <= t0:
        die('"止"要在"起"后面')
    total = nearest((t1 - t0) * fps)
    warn, rows = [], []

    def frame(pos, name):
        t, b = seconds(bars, pos)
        spot = re.sub(r'[+-]\d+帧$', '', str(pos).strip())
        t = sound_at(sheet, spot, t)
        f = nearest((t - t0) * fps)
        f = {str(plan['起']): 0, str(plan['止']): total}.get(spot, 0 if -3 < f < 0 else total if total < f < total + 3 else f)   # 写在开头、结尾的，就是第 0 帧、最后一帧
        f += int(POS.match(str(pos).strip())[4] or 0)
        if not 0 <= f <= total:
            die(f'{name} {pos} 不在 {plan["起"]}–{plan["止"]} 里')
        if b['疑'] and t < t1 - 1e-6:
            warn.append(f'{name} {pos} 落在不放心的第 {b["号"]} 小节（{b["疑"]}）')
        elif b['拍均分'] and not re.match(r'^\d+\.1$', str(pos).strip()):
            warn.append(f'{name} {pos}：第 {b["号"]} 小节里的拍是均分出来的，没听清；能挪到第 1 拍更稳')
        return f, round(f / fps, 4), b

    def walk(x, name):
        if isinstance(x, list):
            for i, v in enumerate(x, 1):
                walk(v, f'{name}{i}')
        elif isinstance(x, dict):
            if '在' in x:
                x['帧'], x['秒'], b = frame(x['在'], name)
                if '到' in x:
                    x['止帧'] = frame(x['到'], name)[0]
                rows.append((name, x, b))
            for k, v in x.items():
                if isinstance(v, (list, dict)):
                    walk(v, k)

    for k, v in plan.items():
        if isinstance(v, (list, dict)):
            walk(v, k)
    shots = plan.get('镜头', [])
    for s, n in zip(shots, [*shots[1:], None]):
        s.setdefault('止帧', n['帧'] if n else total)
    if shots and shots[0]['帧'] != 0:
        warn.append(f'第一个镜头从第 {shots[0]["帧"]} 帧才开始，前面是空的')
    for i, (s, n) in enumerate(zip(shots, shots[1:]), 1):
        if n['帧'] != s['止帧']:
            warn.append(f'镜头{i} 到第 {s["止帧"]} 帧，镜头{i + 1} 从第 {n["帧"]} 帧开始，没接上')
    for name, x, _ in rows:
        if '止帧' in x and x['止帧'] <= x['帧']:
            die(f'{name} {x["在"]} 的结尾不在开头后面')
    plan.update(总帧=total, 歌=sheet['歌'], 歌起秒=round(t0, 4), 时长秒=round(total / fps, 4), 歌谱=str((src.parent / plan['谱']).resolve()))
    out = src.with_name(src.stem + '.时间表.json')
    dump(out, plan)
    beat = np.median([b['止'] - b['起'] for b in bars]) / sheet['每小节拍']
    print(f'{plan["起"]}–{plan["止"]}：{total} 帧，{total / fps:.2f} 秒；配乐从歌的 {t0:.4f} 秒取')
    for name, x, b in rows:
        n = x.get('止帧', x['帧']) - x['帧']
        print(f"{name:<6} {x['在']:<9} 第 {x['帧']:>5} 帧" + (f'  长 {n:>3} 帧 ≈ {n / fps / beat:.1f} 拍' if n else '') + f"  那里响 {b['响']}" + (f"  {x.get('文') or x.get('素材') or ''}"))
    for w in warn:
        print('注意：' + w)
    print('时间表：', out)


# ── 验片 ──

def lag(film, song, want):
    """这首歌在成片里晚了几秒（负的是早），和有多像（0–1）；只在前后 1 秒里找"""
    pad, n = SR, min(len(film), len(song))
    f = np.concatenate([np.zeros(pad), film[:n], np.zeros(pad)]).astype(float)
    s = song[:n].astype(float)
    size = 1 << int(np.ceil(np.log2(len(f) + n)))
    c = np.fft.irfft(np.fft.rfft(f, size) * np.conj(np.fft.rfft(s, size)), size)[:2 * pad + 1]
    energy = np.concatenate([[0], np.cumsum(f ** 2)])
    e = np.sqrt((energy[n:n + 2 * pad + 1] - energy[:2 * pad + 1]) * (s ** 2).sum()) + 1e-9
    k = int(np.abs(c / e).argmax())
    return (k - pad) / SR - want, float(abs(c[k] / e[k]))


def frames(path, fps, w=160):
    info = subprocess.run([FFMPEG, '-hide_banner', '-i', str(path)], capture_output=True).stderr.decode('utf-8', 'replace')
    m = re.search(r'Video:.*?(\d{2,5})x(\d{2,5}).*?([\d.]+) fps', info)
    if not m:
        die(f'{path} 里没有画面')
    h = max(2, round(w * int(m[2]) / int(m[1]) / 2) * 2)
    raw = ff(['-i', str(path), '-vf', f'fps={fps}:start_time=0,scale={w}:{h}:flags=area', '-pix_fmt', 'rgb24', '-f', 'rawvideo'], f'解不出 {path} 的画面')
    return np.frombuffer(raw, np.uint8).reshape(-1, h, w, 3), float(m[3])


def changes(V, cell=16):
    """每一帧和前一帧差多少：整幅的平均，和分成小块各自的（字只占一小块）"""
    H, W = V.shape[1] // cell * cell, V.shape[2] // cell * cell
    whole, block = np.zeros(len(V)), np.zeros((len(V), H * W // cell ** 2))
    for i in range(1, len(V)):
        d = np.abs(V[i].astype(np.int16) - V[i - 1]).mean(2)
        whole[i] = d.mean()
        block[i] = d[:H, :W].reshape(H // cell, cell, W // cell, cell).mean((1, 3)).ravel()
    return whole, block


def check(a):
    plan = load(a.时间表)
    if '歌谱' not in plan:
        die('第二个文件要用"排"出来的 .时间表.json')
    fps, total, bars = plan['帧率'], plan['总帧'], load(plan['歌谱'])['小节']
    V, real = frames(a.成片, fps)
    bad, note, unsure = [], [], []
    if abs(real - fps) > .05:
        bad.append(f'成片是 {real:g} 帧/秒，时间表是 {fps}')
    if abs(len(V) - total) > 1:
        bad.append(f'成片 {len(V)} 帧，时间表 {total} 帧')
    film, song = audio(a.成片), audio(plan['歌'])[round(plan['歌起秒'] * SR):][:round(plan['时长秒'] * SR)]
    n, part = min(len(film), len(song)), 6 * SR
    late, like = lag(film[:min(n, part)], song[:min(n, part)], 0)
    late2, like2 = lag(film[max(0, n - part):n], song[max(0, n - part):n], 0)
    if min(like, like2) < .2:
        bad.append(f'成片里听不出这首歌（像 {like:.2f}/{like2:.2f}）：配乐换了、没放，或差了一秒以上')
        late = late2 = 0
    elif max(abs(late), abs(late2)) > .5 / fps + .004:
        bad.append(f'配乐整体晚 {late * 1000:+.0f} 毫秒（结尾处 {late2 * 1000:+.0f}），超过半帧')
    whole, block = changes(V)

    events = []
    def walk(x, name):
        if isinstance(x, list):
            for i, v in enumerate(x, 1):
                walk(v, f'{name}{i}')
        elif isinstance(x, dict):
            if '帧' in x and 0 < x['帧'] < len(V):
                events.append((x['帧'], name, x))
            for k, v in x.items():
                if isinstance(v, (list, dict)):
                    walk(v, k)
    for k, v in plan.items():
        if isinstance(v, (list, dict)) and k not in ('批注', '关键帧', '叠层'):   # 人留的话不是画面上的点；后两样只在 CapCut 草稿里有
            walk(v, k)
    events.sort(key=lambda e: e[0])
    planned = np.array([e[0] for e in events] or [-99])
    show, reach = [], 5
    print('点        位置       该在  实在  差')
    for p, name, x in events:
        curve = whole[:, None] if name.startswith('镜头') else block
        lo, hi = max(1, p - reach), min(len(V), p + reach + 1)
        around = np.concatenate([curve[max(1, p - 20):lo], curve[hi:p + 21]])
        usual = np.percentile(around, 80, axis=0) if len(around) else 0   # 每一块只和自己平时比：旁边有东西在动，不盖住字
        jump = np.maximum(curve - usual * 1.5, 0).max(1)
        # 隔壁的点也在窗里时，只在离自己更近的那几帧里找
        other = planned[planned != p]
        mine = [f for f in range(lo, hi) if abs(f - p) <= np.abs(other - f).min(initial=99)]
        f = max(mine, key=lambda f: jump[f])
        quiet = [g for g in range(max(1, p - 20), min(len(V), p + 21)) if abs(g - p) > reach and np.abs(other - g).min(initial=99) > 1]
        shot = name.startswith('镜头')
        clear = jump[f] >= 4 and (shot or jump[f] >= 3 * (np.percentile(jump[quiet], 90) if quiet else 0) + 1.5)
        off = f - p
        if clear and (shot or abs(off) <= 1):   # 字和小动作旁边常有别的在动，对上了算数，对不上交给看图
            print(f"{name:<8} {x['在']:<9} {p:>5} {f:>5}  {off:+d}" + ('' if abs(off) <= 1 else '   ← 差多了'))
            if abs(off) > 1:
                bad.append(f'{name} {x["在"]} 画面{"晚" if off > 0 else "早"}了 {abs(off)} 帧')
                show.append((p, f'{name} {x["在"]} 差 {off:+d} 帧'))
        elif shot and jump[f] < 1.5:
            print(f"{name:<8} {x['在']:<9} {p:>5}    –   画面没换")
            bad.append(f'{name} {x["在"]}（第 {p} 帧）前后 {reach} 帧里画面没换')
            show.append((p, f'{name} {x["在"]} 画面没换'))
        else:
            print(f"{name:<8} {x['在']:<9} {p:>5}    ?   " + (f'最明显的变化在第 {f} 帧（{off:+d}），看图' if clear else '变化太小，工具判不了，看图'))
            unsure.append(f'{name} {x["在"]}')
            show.append((p, f'{name} {x["在"]} 看图：到红框这帧应该已经明显变了'))
    cut = [f for f in range(2, len(V) - 1) if whole[f] > 18 and whole[f] > 4 * np.median(whole[max(1, f - 8):f + 9]) and whole[f] == whole[max(1, f - 2):f + 3].max()]
    for f in cut:
        if np.abs(planned - f).min() > reach:
            t = f / fps + plan['歌起秒']
            near = min((abs(t - k), k, b['号'], i) for b in bars for i, k in enumerate(b['拍'], 1))
            note.append(f'第 {f} 帧有个计划外的硬切，离最近的拍 {near[2]}.{near[3]} 差 {round((t - near[1]) * fps):+d} 帧')
            show.append((f, f'计划外硬切 {f}'))
    print(f'配乐：开头 {late * 1000:+.0f} 毫秒，结尾 {late2 * 1000:+.0f} 毫秒（正数是比画面晚），像 {like:.2f}/{like2:.2f}')
    if show:
        print('要看的图：', *strip(a.成片, fps, show, Path(a.成片)))
    for x in note:
        print('留意：' + x)
    if unsure:
        print(f'\n还有 {len(unsure)} 处要你看图判断：' + '、'.join(unsure))
    if bad:
        print(f'\n没过，{len(bad)} 处：')
        for x in bad:
            print(' - ' + x)
        sys.exit(1)
    print('\n' + ('工具能判的' if unsure else '') + f'过了：{len(events) - len(unsure)} 个点都在 ±1 帧内。只说明对得上拍，好不好看、歌合不合适要人看。')
    if unsure:
        sys.exit(3)


def strip(path, fps, items, film, w=200):
    from PIL import Image, ImageDraw, ImageFont
    V, _ = frames(path, fps, w)
    row, font = V.shape[1] + 34, ImageFont.truetype('msyh.ttc', 20)
    per = max(2, 1700 // row)
    out = []
    for n in range(0, len(items), per):
        page = items[n:n + per]
        img = Image.new('RGB', (7 * (w + 6), len(page) * row), 'white')
        d = ImageDraw.Draw(img)
        for r, (p, label) in enumerate(page):
            d.text((4, r * row + 2), f'{label}（红框是第 {p} 帧，左右各 3 帧）', 'black', font)
            for c, f in enumerate(range(p - 3, p + 4)):
                if 0 <= f < len(V):
                    img.paste(Image.fromarray(V[f]), (c * (w + 6) + 3, r * row + 31))
                    if f == p:
                        d.rectangle((c * (w + 6), r * row + 28, c * (w + 6) + w + 5, r * row + 33 + V.shape[1]), outline='red', width=4)
        out.append(film.with_name(f'{film.stem}.验片{n // per + 1}.png'))
        img.save(out[-1])
    return out


def register_recent(kind, path_str, desc, ident=None):
    """置顶登记到最近打开列表（%LOCALAPPDATA%\\听音改片\\{kind}.最近.json）。"""
    recent_file = _data_root() / f'{kind}.最近.json'
    recent_file.parent.mkdir(parents=True, exist_ok=True)
    try:
        items = json.loads(recent_file.read_text(encoding='utf-8-sig'))
        if not isinstance(items, list):
            items = []
    except (OSError, ValueError):
        items = []
    norm = str(Path(path_str).resolve())
    items = [x for x in items if isinstance(x, dict) and str(x.get('路径', '')).lower() != norm.lower()]
    items.insert(0, {'路径': norm, '时': int(time.time() * 1000), '说': desc, '图': None, '认': ident})
    tmp = recent_file.with_suffix(f'.{os.getpid()}.tmp')
    tmp.write_text('[\n' + ',\n'.join(json.dumps(x, ensure_ascii=False) for x in items[:60]) + '\n]', encoding='utf-8')
    os.replace(tmp, recent_file)
    return recent_file


def generate_arrangement_template(src, sheet, parts_data=None, out_dir=None, register=True):
    """按歌曲的速度、拍号与段落结构生成一份可直接打开渲染的 starter 编曲.json，并可选登记到编曲最近列表。"""
    src = Path(src).resolve()
    bars = sheet.get('小节') or []
    total_bars = max(1, len(bars))
    bpm = round(max(20.0, min(320.0, float(sheet.get('速度') or 120.0))), 1)
    meter = max(1, int(sheet.get('每小节拍') or 4))
    grid = 4
    per_bar = meter * grid
    t0 = round(max(0.0, float(bars[0]['起'])), 3) if bars else 0.0

    kick_beats = {0, 3 * grid} if meter == 6 else ({0, 2 * grid} if meter >= 4 else {0})
    snare_beats = {grid, 3 * grid} if meter >= 4 else {grid} if meter >= 2 else set()
    kick_a = ''.join('x' if k in kick_beats else '.' for k in range(per_bar))
    snare_a = ''.join('x' if k in snare_beats else '.' for k in range(per_bar))
    hat_a = ''.join('x' if k % 2 == 0 else '.' for k in range(per_bar))
    kick_b = ''.join('x' if k == 0 else '.' for k in range(per_bar))
    hat_b = ''.join('x' if k % grid == 0 else '.' for k in range(per_bar))

    layers = [
        {
            '名': '鼓',
            '乐器': {'底鼓': '底鼓', '军鼓': '军鼓', '踩镲': '踩镲'},
            '型': {
                'A': {'底鼓': kick_a, '军鼓': snare_a, '踩镲': hat_a},
                'B': {'底鼓': kick_b, '军鼓': snare_a, '踩镲': hat_b},
            },
        },
        {
            '名': '和弦',
            '乐器': '钢琴和弦',
            '音区': 64,
            '和弦': {'A': 'C | G | Am | F'},
            '型': {'A': 'x' + '-' * (per_bar - 1)},
        },
        {
            '名': '贝斯',
            '乐器': '圆低音',
            '贝斯': True,
            '音': {
                'A': ' | '.join(
                    ' '.join(root if k == 0 else '-' if k < grid else '.' for k in range(per_bar))
                    for root in ('C2', 'G2', 'A2', 'F2')
                )
            },
        },
        {
            '名': '旋律',
            '乐器': '钢琴',
            '主旋律': True,
            '音': {
                'A': ' '.join(
                    'E5' if k == 0 else 'G5' if k == grid else 'C5' if meter >= 3 and k == 2 * grid else '.'
                    for k in range(per_bar)
                )
            },
        },
    ]

    sec_specs = []
    raw_parts = (parts_data or {}).get('段') if isinstance(parts_data, dict) else None
    if raw_parts and bars:
        starts = []
        for p in raw_parts:
            try:
                t_start = float(p.get('起', 0))
            except (TypeError, ValueError):
                continue
            idx = min(range(len(bars)), key=lambda i: abs(bars[i]['起'] - t_start))
            nm = str(p.get('名') or '段落').strip() or '段落'
            if not starts:
                starts.append((0, nm if idx == 0 else '前奏'))
                if idx > 0:
                    starts.append((idx, nm))
            elif idx > starts[-1][0]:
                starts.append((idx, nm))
        for i, (a, nm) in enumerate(starts):
            z = starts[i + 1][0] if i + 1 < len(starts) else len(bars)
            if z > a:
                sec_specs.append((nm, z - a, a, z))
    elif sheet.get('轻重') and bars:
        dyn = sheet['轻重']
        for idx, s in enumerate(dyn):
            a = max(0, int(s.get('从', 1)) - 1)
            z = min(len(bars), int(s.get('到', a + 1)))
            if sec_specs and a > sec_specs[-1][3]:
                a = sec_specs[-1][3]
            if z <= a:
                continue
            force_val = float(s.get('力', 5.0))
            has_top = any(b.get('高潮') for b in bars[a:z])
            if has_top or force_val >= 6.0:
                nm = '副歌'
            elif idx == 0 and force_val < 5.5:
                nm = '前奏'
            elif idx == len(dyn) - 1 and force_val < 5.5:
                nm = '尾奏'
            else:
                nm = '主歌'
            sec_specs.append((nm, z - a, a, z))
        if sec_specs and sec_specs[-1][3] < len(bars):
            nm, n, a, _ = sec_specs[-1]
            sec_specs[-1] = (nm, len(bars) - a, a, len(bars))
    if not sec_specs:
        sec_specs = [('主段', total_bars, 0, total_bars)]

    sections_out = []
    for nm, nbars, a, z in sec_specs:
        has_top = any(b.get('高潮') for b in bars[a:z]) if bars else False
        if has_top or '副歌' in nm or '高潮' in nm:
            use = {'鼓': 'A', '和弦': 'A', '贝斯': 'A', '旋律': 'A'}
        elif nm in ('前奏', '尾奏', '没声音'):
            use = {'和弦': 'A', '旋律': 'A'}
        else:
            use = {'鼓': 'B', '和弦': 'A', '贝斯': 'A'}
        sections_out.append({'名': nm, '小节': int(nbars), '用': use})

    score_data = {
        '名': f'{src.stem}（编曲模板）',
        '速度': bpm,
        '每小节拍': meter,
        '每拍格': grid,
        '开头空': t0,
        '参考音频': str(src),
        '层': layers,
        '循环': {'小节': min(4, total_bars), '用': {'鼓': 'A', '和弦': 'A', '贝斯': 'A', '旋律': 'A'}},
        '段落': sections_out,
        '混音': {'鼓': -1.0, '和弦': -2.0, '贝斯': -1.0, '旋律': 0.0},
        '响度': -14,
        '母带': '轻',
        '混响秒': 0.35,
        '尾巴秒': 1.5,
    }

    if out_dir is not None:
        target_dir = Path(out_dir).resolve()
    else:
        target_dir = src.parent / f'{src.stem}_编曲'
        suffix = 2
        while (target_dir / '编曲.json').exists():
            target_dir = src.parent / f'{src.stem}_编曲_{suffix}'
            suffix += 1
    target_dir.mkdir(parents=True, exist_ok=True)
    score_path = target_dir / '编曲.json'
    tmp = score_path.with_suffix(f'.{os.getpid()}.tmp')
    tmp.write_text(json.dumps(score_data, ensure_ascii=False, indent=1), encoding='utf-8')
    os.replace(tmp, score_path)

    sum_bars = sum(s['小节'] for s in sections_out)
    if register:
        register_recent('编曲', str(score_path), f'{len(layers)} 层 · {sum_bars} 小节')
    return score_path, score_data


if __name__ == '__main__':
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(required=True)
    p = sub.add_parser('看歌'); p.add_argument('歌'); p.add_argument('-o', help='放到哪个文件夹（默认歌旁边）'); p.add_argument('--拆', action='store_true', help='把声音拆成鼓、贝斯、其他、人声，写出鼓点和谁停了谁回来'); p.add_argument('--重拆', action='store_true', help='拆层.py 改过、想按新拆法再拆一次'); p.set_defaults(run=look)
    p = sub.add_parser('排'); p.add_argument('剪辑'); p.set_defaults(run=arrange)
    p = sub.add_parser('验片'); p.add_argument('成片'); p.add_argument('时间表'); p.set_defaults(run=check)
    a = ap.parse_args()
    a.run(a)
