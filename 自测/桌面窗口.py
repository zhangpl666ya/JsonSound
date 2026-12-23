# -*- coding: utf-8 -*-
"""真的打开 JsonSound.exe，读窗口上的字（只能在 Windows 上跑，只用标准库；没装听音环境的电脑）。
    python 自测/桌面窗口.py
打开歌要说清缺听音环境；打开 编曲.json 要能进编曲页面。不点播放，不放声。
"""
import ctypes, os, re, subprocess, sys, tempfile, time, wave
from ctypes import wintypes as W
from pathlib import Path

sys.stdout.reconfigure(encoding='utf-8')
ROOT = Path(__file__).resolve().parents[1]
u = ctypes.windll.user32
CB = ctypes.WINFUNCTYPE(W.BOOL, W.HWND, W.LPARAM)
u.SendMessageTimeoutW.argtypes = [W.HWND, W.UINT, W.WPARAM, ctypes.c_void_p, W.UINT, W.UINT, ctypes.c_void_p]
u.EnumWindows.argtypes = [CB, W.LPARAM]; u.EnumChildWindows.argtypes = [W.HWND, CB, W.LPARAM]
u.GetWindowThreadProcessId.argtypes = [W.HWND, ctypes.POINTER(W.DWORD)]; u.IsWindowVisible.argtypes = [W.HWND]


def text(h):
    b = ctypes.create_unicode_buffer(4096)
    u.SendMessageTimeoutW(h, 0x000D, 4096, b, 2, 1000, None)               # WM_GETTEXT
    return b.value


def texts(pid):
    """这个进程看得见的窗口和控件上的字"""
    got = []

    def each(h, _):
        if u.IsWindowVisible(h) and text(h): got.append(text(h))
        return True

    def top(h, _):
        p = W.DWORD(); u.GetWindowThreadProcessId(h, ctypes.byref(p))
        if p.value == pid: each(h, 0); u.EnumChildWindows(h, CB(each), 0)
        return True
    u.EnumWindows(CB(top), 0)
    return got


def open_(file, want, sec=60):
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as data:
        p = subprocess.Popen([str(ROOT / '程序/JsonSound.exe'), str(file)], env={**os.environ, 'LOCALAPPDATA': data})
        try:
            end, got = time.time() + sec, []
            while time.time() < end:
                got = texts(p.pid)
                if any(re.search(want, t, re.S) for t in got):
                    print(f'过  {Path(file).name}：{got}'); return True
                if p.poll() is not None: break
                time.sleep(.5)
            print(f'没过  {Path(file).name}：要 {want}，窗口上是 {got}，退出码 {p.poll()}'); return False
        finally:
            subprocess.run(['taskkill', '/T', '/F', '/PID', str(p.pid)], capture_output=True)


song = Path(tempfile.mkdtemp()) / '歌.wav'
with wave.open(str(song), 'wb') as w:
    w.setnchannels(1); w.setsampwidth(2); w.setframerate(22050); w.writeframes(b'\0\0' * 22050)
if (ROOT / '环境/听音/.venv').exists():
    sys.exit('这台电脑装了听音环境，测不了"没装"的样子')
good = [open_(ROOT / '示例/编曲.json', '晴天出门'), open_(song, '没装听音的环境.*装\\.py')]
sys.exit(not all(good))
