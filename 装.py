# -*- coding: utf-8 -*-
"""一条命令装好编曲：python 装.py
    1 在 环境/配乐/.venv 建一套单独的 Python（已经有能用的就不动）
    2 装 requirements.txt 里的依赖
    3 下载基本音色包：34 MB 真乐器录音，CC0-1.0（公有领域，可商用）
    4 拿 示例/编曲.json 出一次声，确认不是静音
要 Python 3.10 到 3.13。--全部音色：把 540 MB 都下了（含钢琴、弦乐、管乐）；--不下音色：只装依赖。
不装听音的模型：那几个很大，其中 SongFormer 和 MuQ-MuLan 不许商用。
断了再跑一次，接着上次的做。退出码：0 装好了；1 出错；3 缺东西（写明缺什么）。
"""
import argparse, json, os, subprocess, sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT / '编曲'))
import 命令, 音色包


def works(py):
    """这个 Python 有没有编曲要的全部依赖"""
    return py is not None and subprocess.run([str(py), '-c', f'import {", ".join(命令.NEEDS)}'], capture_output=True).returncode == 0


def stop(msg, code=命令.LACK):
    print('错：' + msg, file=sys.stderr); sys.exit(code)


def main():
    for f in (sys.stdout, sys.stderr): f.reconfigure(encoding='utf-8', errors='replace')
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--全部音色', action='store_true'); ap.add_argument('--不下音色', action='store_true')
    a = ap.parse_args()
    say = lambda s: print(s, flush=True)

    py = 命令.env_python()
    if works(py):
        say(f'1/4 环境已经有了：{py}\n2/4 依赖都在')
    else:
        if not (3, 10) <= sys.version_info[:2] <= (3, 13):
            stop(f'这个 Python 是 {sys.version.split()[0]}，要 3.10 到 3.13（https://www.python.org/downloads/）')
        home = 命令.env_dir() / '配乐/.venv'
        if py is None:
            say(f'1/4 建环境：{home}')
            r = subprocess.run([sys.executable, '-m', 'venv', str(home)], capture_output=True, text=True, errors='replace')
            if r.returncode:
                stop(f'建不了环境：{(r.stdout + r.stderr).strip()[-400:]}\nDebian、Ubuntu 上先 sudo apt install python3-venv')
            py = 命令.env_python()
        else:
            say(f'1/4 环境在，依赖不全，补上：{py}')
        say('2/4 装依赖')
        if subprocess.run([str(py), '-m', 'pip', 'install', '--disable-pip-version-check', '-q', '-r', str(ROOT / 'requirements.txt')]).returncode or not works(py):
            stop('依赖没装上。看上面 pip 说的原因（多半是网络），修好再跑一次')

    if a.不下音色:
        say('3/4 跳过音色\n4/4 跳过试出声。之后装：python 编曲/编曲.py 装音色'); return
    say('3/4 音色')
    try:
        n, _ = 音色包.install(list(音色包.PACK['音色']) if a.全部音色 else 音色包.PACK['基本包'], say)
    except OSError as e:
        stop(f'{e}。看看网络（要能连 raw.githubusercontent.com），再跑一次会接着下')
    say(f'  新下 {n} 个' if n else '  都有了')

    say('4/4 拿示例出一次声（第一次十几秒）')
    r = subprocess.run([str(py), '-X', 'utf8', str(ROOT / '编曲/编曲.py'), '做', str(ROOT / '示例/编曲.json'), '--json'], capture_output=True, text=True, encoding='utf-8', errors='replace')
    try:
        got = json.loads(r.stdout)
    except ValueError:
        got = {}
    if not got.get('好') or got.get('静音'):
        stop(f'示例没出声：{got.get("说") or r.stderr.strip()[-600:]}', 命令.BROKE)
    say(f'装好了。示例的成品：{got["成品"]}（{got["时长"]:.0f} 秒）\n'
        '接着：\n  python 编曲/编曲.py 登记 示例/编曲.json --开窗     看窗口、听\n  python 编曲/编曲.py 新 我的歌/编曲.json              写自己的')


if __name__ == '__main__':
    main()
