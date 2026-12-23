# -*- coding: utf-8 -*-
"""音色包：编曲用到的真乐器录音，按需下载。只用标准库，装依赖之前也能跑。
都是 CC0-1.0（公有领域，可商用，不用署名），来源、提交号、每个文件的校验值写在 音色包.json。
平时从 编曲.py 装音色 或 ../装.py 调用。
"""
import hashlib, json, os, time, urllib.error, urllib.parse, urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
PACK = json.loads((HERE / '音色包.json').read_text(encoding='utf-8'))


def folder():
    """音色库放哪，和 音色.py 同一套找法"""
    if os.environ.get('JSONSOUND_SOUND_LIB'):
        return Path(os.environ['JSONSOUND_SOUND_LIB']).absolute()
    if os.environ.get('JSONSOUND_ENV_DIR'):
        return Path(os.environ['JSONSOUND_ENV_DIR']).absolute() / '配乐/音色'
    return Path(os.environ.get('JSONSOUND_ROOT') or HERE.parent).absolute() / '环境/配乐/音色'


def files_of(names):
    """这些音色要哪些文件（合成的一个也不要）"""
    groups = dict.fromkeys(g for n in names for g in PACK['音色'].get(n, []))
    return list(dict.fromkeys(f for g in groups for f in PACK['组'][g]))


def lacking(names, bank=None):
    """哪些音色现在出不了声。bank(组名) → 音色.py 里那组采样（自己攒的库文件名对得上就算有，不强求和清单一样）"""
    root, out = folder(), []

    def has(g):
        b = bank(g) if bank else None
        if b is not None:
            try:
                return bool(b.z)
            except FileNotFoundError:
                return False
        need = PACK['组'][g]
        return any((root / f).is_file() for f in need) if g == 'tom' else all((root / f).is_file() for f in need)
    for n in dict.fromkeys(names):
        if not all(has(g) for g in PACK['音色'].get(n, [])):
            out.append(n)
    return out


def size(files):
    return sum(PACK['文件'][f][0] for f in files)


def _get(f, root):
    p = root / f
    want, sha = PACK['文件'][f]
    if p.is_file() and p.stat().st_size == want:
        return 0
    lib, rel = f.split('/', 1)
    src = PACK['来源'][lib]
    url = src['仓库'].replace('https://github.com/', 'https://raw.githubusercontent.com/') + f'/{src["提交"]}/{urllib.parse.quote(rel)}'
    for n in range(4):
        try:
            with urllib.request.urlopen(url, timeout=60) as r:
                data = r.read()
            if hashlib.sha256(data).hexdigest() != sha:
                raise OSError('校验值对不上')
            break
        except (OSError, urllib.error.URLError) as e:
            if n == 3:
                raise OSError(f'下不来 {f}：{e}') from e
            time.sleep(2 ** n)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_name(f'{p.name}.{os.getpid()}.part')
    tmp.write_bytes(data); os.replace(tmp, p)
    return want


def install(names, say=print):
    """把这些音色要的文件下齐。下过的跳过，断了再跑一次接着下。返回 (新下几个, 多少字节)"""
    root, need = folder(), files_of(names)
    todo = [f for f in need if not ((root / f).is_file() and (root / f).stat().st_size == PACK['文件'][f][0])]
    if not todo:
        return 0, 0
    total, done, n, told = size(todo), 0, 0, time.monotonic()
    say(f'下载 {len(todo)} 个录音，共 {total / 1e6:.0f} MB（CC0-1.0，VCSL 与 VSCO-2-CE）→ {root}')
    with ThreadPoolExecutor(8) as ex:
        for got in ex.map(lambda f: _get(f, root), todo):
            done += got; n += 1
            if time.monotonic() - told > 5:
                told = time.monotonic(); say(f'  {done / 1e6:.0f} / {total / 1e6:.0f} MB')
    (root / '许可.txt').write_text('这个文件夹里的录音都是 CC0-1.0（https://creativecommons.org/publicdomain/zero/1.0/），可商用，不用署名。\n'
                                  + ''.join(f'{k}：{v["作者"]}，{v["仓库"]} 提交 {v["提交"]}\n' for k, v in PACK['来源'].items()), encoding='utf-8')
    return n, done
