# -*- coding: utf-8 -*-
"""用假数据打开听音窗口：服务和页面都是真的，只把模型（认拍子、段落、歌词、拆层）换成会等、会失败的假结果。
不用装模型、不放声音。改听音窗口时拿它看各种状态：
    python 自测/假听音.py [歌.wav] [--等 1.5] [--坏 拍子|段落|歌词|拆层]… [--坏几次 1]
打印网址，用浏览器打开；窗口关掉几秒后自己退出。不给歌就现做一段 3 分钟的。
"""
import argparse, math, os, sys, tempfile, time, wave
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BPM, SEC = 120, 180


def make_song(path, sec=SEC, sr=24000, only=None):
    """每拍一声、每小节第一拍更低更响；每 32 秒换一次轻重，全曲图上看得出段"""
    import numpy as np
    t = np.arange(int(sec * sr)) / sr
    ph, beat = t % .5, (t // .5).astype(int)
    loud = np.array([.3, .6, 1.])[(t // 32).astype(int) % 3]
    kick = np.sin(2 * math.pi * np.where(beat % 4 == 0, 60, 90) * ph) * np.exp(-ph / .08)
    pad = .25 * np.sin(2 * math.pi * 220 * t) + .15 * np.sin(2 * math.pi * 330 * t)
    top = .2 * np.sin(2 * math.pi * 880 * t) * (beat % 8 < 5)
    x = {None: kick + pad + top, '鼓': kick, '其他': pad, '人声': top, '贝斯': .5 * np.sin(2 * math.pi * 55 * t) * np.exp(-ph / .3)}[only] * loud * .5
    with wave.open(str(path), 'wb') as w:
        w.setnchannels(1); w.setsampwidth(2); w.setframerate(sr)
        w.writeframes((np.clip(x, -1, 1) * 32000).astype('<i2').tobytes())
    return path


def stft_only():
    """没装 torch 时顶一下：听音.py 只用它的 stft，numpy 算出来一样"""
    try:
        import torch  # noqa: F401
        return
    except ImportError:
        pass
    import types
    import numpy as np

    class Box:
        def __init__(self, x): self.x = x
        def abs(self): return Box(np.abs(self.x))
        def numpy(self): return self.x

    def stft(y, n, hop, window, center=True, return_complex=True):
        x = np.pad(y.x, n // 2, mode='reflect') if center else y.x
        rows = np.lib.stride_tricks.sliding_window_view(x, n)[::hop]
        out = np.empty((n // 2 + 1, len(rows)), np.complex64)
        for i in range(0, len(rows), 4096):
            out[:, i:i + 4096] = np.fft.rfft(rows[i:i + 4096] * window, axis=1).T
        return Box(out)

    sys.modules['torch'] = types.SimpleNamespace(stft=stft, from_numpy=Box, hann_window=lambda n: np.hanning(n + 1)[:-1].astype(np.float32))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('歌', nargs='?')
    ap.add_argument('--等', type=float, default=1.5, help='每个模型假装要算几秒')
    ap.add_argument('--坏', action='append', default=[], choices=['拍子', '段落', '歌词', '拆层'], help='哪一步失败（可写多个）')
    ap.add_argument('--坏几次', type=int, default=1, help='失败几次以后就好了，用来试重试')
    a = ap.parse_args()
    box = tempfile.TemporaryDirectory(prefix='jsonsound_fake_')
    tmp = Path(box.name)
    os.environ['JSONSOUND_DATA_DIR'] = os.environ['LOCALAPPDATA'] = str(tmp / 'data')   # 不碰真的听过、标记
    os.environ.setdefault('JSONSOUND_ROOT', str(ROOT))
    song = Path(a.歌).resolve() if a.歌 else make_song(tmp / '假数据示例歌.wav')
    sys.path.insert(0, str(ROOT / '听音'))
    import numpy as np
    stft_only()
    import 界面 as J
    T, left = J.ting, {k: a.坏几次 for k in a.坏}

    def act(k):
        time.sleep(a.等)
        if left.get(k, 0) > 0:
            left[k] -= 1
            return f'假数据：故意让「{k}」失败'

    def track(y):
        why = act('拍子')
        if why: T.die(why)
        end = len(y) / T.SR
        beats = np.arange(0, end - .1, .5)
        gone = [9, 30, 57]                                                  # 这几小节的重拍没听到，才有“待确认”
        downs = np.delete(beats[::4], gone); beats = np.delete(beats, [i * 4 for i in gone])
        n = int(end * 50) + 1
        score = np.zeros((2, n), np.float32)
        for row, at in ((0, beats), (1, downs)):
            for d in (-1, 0, 1):
                score[row, np.clip((at * 50).round().astype(int) + d, 0, n - 1)] = .95 if d == 0 else .5
        return beats, downs, score

    def sections(src):
        why = act('段落')
        if why: return {'错': why}
        cut = [('前奏', 0), ('主歌', 32), ('副歌', 64), ('主歌', 96), ('副歌', 128), ('尾奏', 160), ('', SEC)]
        return {'段': [{'名': n, '起': s, '止': cut[i + 1][1]} for i, (n, s) in enumerate(cut[:-1])], '风格': ['电子', '流行'],
                '情绪': {'整首': [['明亮', .42], ['有力', .31], ['安静', .08]], '段': []}}

    def lyrics(src):
        why = act('歌词')
        return {'错': why} if why else {'语言': 'zh', '句': [[s, s + 3, f'假数据歌词第 {i + 1} 句'] for i, s in enumerate(range(34, 160, 6))]}

    split = []

    def layers(src, make=False, again=False):
        if split or not make: return split or None
        why = act('拆层')
        if why: return {'错': why}
        for n in ('鼓', '贝斯', '其他', '人声'):
            f = make_song(tmp / f'{n}.wav', only=n)
            y = T.audio(f); h = T.SR // 20
            e = np.sqrt((y[:len(y) // h * h].reshape(-1, h) ** 2).mean(1))
            split.append({'名': n, '属于': None, '文件': str(f), '响': (e / max(e.max(), 1e-9)).round(3).tolist()})
        return split

    T._env_python = lambda name: Path(sys.executable)                      # 假装模型都装了
    T.track, T.sections, T.lyrics, T.layers = track, sections, lyrics, layers
    sys.argv = ['界面.py', str(song)]
    J.main()


if __name__ == '__main__':
    main()
