# -*- coding: utf-8 -*-
"""成品在不在、是不是静音。只用标准库，不借编曲自己的话：python 自测/验声.py 自测/出/成品.wav [至少几秒]。0 有声，1 没有"""
import math, sys, wave

path, least = sys.argv[1], float(sys.argv[2]) if len(sys.argv) > 2 else 1
with wave.open(path) as w:
    ch, wide, sr, n = w.getnchannels(), w.getsampwidth(), w.getframerate(), w.getnframes()
    raw = w.readframes(n)
step = ch * wide * 16                                                  # 每 16 帧看一个左声道就够
xs = [int.from_bytes(raw[i:i + wide], 'little', signed=True) / 2 ** (8 * wide - 1) for i in range(0, len(raw) - wide + 1, step)]
peak, rms = max(map(abs, xs), default=0), math.sqrt(sum(x * x for x in xs) / max(1, len(xs)))
sec, part = n / sr, max(1, len(xs) // max(1, int(n / sr)))
quiet = sum(max(map(abs, xs[i:i + part])) < .003 for i in range(0, len(xs), part))
good = peak > .1 and rms > .01 and sec >= least and quiet < sec / 2
sys.stdout.reconfigure(encoding='utf-8')
print(f'{"有声" if good else "不行"}：{sec:.2f} 秒，{sr} Hz，峰值 {peak:.3f}，平均 {rms:.3f}，没声的秒数 {quiet}')
sys.exit(not good)
