# -*- coding: utf-8 -*-
"""编曲.py 的命令行：给 AI 用。开头只用标准库，没装依赖时也能说清楚缺什么。

    python 编曲/编曲.py 新 编曲.json              拷一份能直接出声的谱
    python 编曲/编曲.py 查 编曲.json              查对错，几十毫秒，不出声
    python 编曲/编曲.py 做 编曲.json [--到 1-5]    出声
    python 编曲/编曲.py 留言 编曲.json [--删 号…]  读人留的意见；改完删掉
    python 编曲/编曲.py 音色                      列音色，标出哪些还没装
    python 编曲/编曲.py 装音色 [名…|--谱 X|--全]   下载录音（CC0）
    python 编曲/编曲.py 登记 编曲.json [--开窗]    放到窗口首页第一个；要给人看就开窗

每个都能加 --json：标准输出只有一个 JSON 对象，过程写到标准错误。
退出码：0 成；1 程序自己出错；2 谱有错或命令写错；3 缺东西（依赖、音色、ffmpeg）。
"""
import argparse, contextlib, hashlib, importlib.util, json, math, os, shutil, subprocess, sys, time, traceback
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
OK, BROKE, WRONG, LACK = 0, 1, 2, 3
NEEDS = ('numpy', 'scipy', 'soundfile', 'soxr', 'pyloudnorm')


class Stop(Exception):
    """要停下来告诉人的事。more 放进 --json 的结果"""
    def __init__(self, code, msg, **more):
        super().__init__(msg); self.code, self.msg, self.more = code, msg, more


def swap(tmp, dst, wait=15):
    """写好的临时文件换上去。Windows 上窗口正在读旧的那份时换不了，等它读完"""
    end = time.monotonic() + wait
    while True:
        try:
            return os.replace(tmp, dst)
        except PermissionError:
            if time.monotonic() > end: raise
            time.sleep(.1)


def drop(p):
    """删掉不要的旧文件。Windows 上还有人在读就先留着，下次再删"""
    try:
        Path(p).unlink(missing_ok=True)
    except PermissionError:
        pass


@contextlib.contextmanager
def locked(path, say=''):
    """一次只让一个进程进来。进程死了锁自己放开"""
    with open(path, 'a+b') as f:
        if os.name == 'nt':
            import msvcrt
            def grab(): f.seek(0); msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        else:
            import fcntl
            def grab(): fcntl.flock(f, fcntl.LOCK_EX | fcntl.LOCK_NB)
        while True:
            try:
                grab(); break
            except OSError:
                if say: print(say, file=sys.stderr, flush=True); say = ''
                time.sleep(.05)
        yield


def env_dir():
    if os.environ.get('JSONSOUND_ENV_DIR'):
        return Path(os.environ['JSONSOUND_ENV_DIR']).absolute()
    return Path(os.environ.get('JSONSOUND_ROOT') or ROOT).absolute() / '环境'


def env_python():
    """编曲用的 Python。没有就返回 None。不解开符号链接：Linux 的 venv 解开就成了系统 Python，找不到依赖"""
    if os.environ.get('JSONSOUND_ARR_PYTHON'):
        return Path(os.environ['JSONSOUND_ARR_PYTHON']).absolute()
    for p in ('Scripts/python.exe', 'bin/python'):
        if (env_dir() / '配乐/.venv' / p).is_file():
            return env_dir() / '配乐/.venv' / p
    return None


def missing():
    return [m for m in NEEDS if importlib.util.find_spec(m) is None]


def ready(script):
    """这个 Python 缺依赖，就换成装好的那个再跑一遍；都没有就说怎么装"""
    lack = missing()
    if not lack:
        return
    py = env_python()
    if py and not os.environ.get('JSONSOUND_HOP'):
        r = subprocess.run([str(py), '-X', 'utf8', str(script), *sys.argv[1:]], env={**os.environ, 'JSONSOUND_HOP': '1'})
        sys.exit(r.returncode)
    raise Stop(LACK, f'缺 Python 依赖 {"、".join(lack)}。在仓库根目录跑一次：python 装.py', 缺=lack, 装='python 装.py')


def show(p):
    """命令里写的路径：有空格就加引号"""
    s = str(p)
    return f'"{s}"' if ' ' in s else s


# ───────────────────────── 谱 ─────────────────────────
def read(path):
    import 查谱
    d, bad = 查谱.read(path)
    if bad:
        raise Stop(WRONG, 查谱.line(bad[0]), 错=bad)
    return d


def used(d, upto):
    """这次出声真会用到的音色"""
    maps = [(d.get('循环') or {}).get('用') or {}] + ([s.get('用') or {} for s in d.get('段落') or []] if upto > 1 else [])
    on, names = {k for m in maps for k, v in m.items() if v is not None}, []
    for L in d['层']:
        if L['名'] in on:
            names += L['乐器'].values() if isinstance(L['乐器'], dict) else [L['乐器']]
    if upto >= 4:
        names += [a['乐器'] for a in d.get('点缀') or []]
    return list(dict.fromkeys(names))


def bank(g):
    """音色.py 里那组采样；不是按音高录的（拍手、镲……）就没有"""
    import 音色 as Y
    b = getattr(Y, '_' + g, None)
    return b if isinstance(b, Y.Bank) else None


def inspect(path, upto):
    """查谱＋查缺什么。返回 (谱, 每条毛病, 缺的音色, 缺 ffmpeg 吗)"""
    import 查谱, 编曲 as B, 音色 as Y, 音色包
    path = Path(path).absolute()
    d = read(path)
    out = 查谱.check(d, Y.INST, B.Q, path.parent, upto)
    if any(x['级'] == '错' for x in out):
        return d, out, [], False
    lack = 音色包.lacking(used(d, upto), bank)
    return d, out, lack, bool(upto >= 5 and d.get('画面') and not Path(B.FF).exists())


def judge(path, upto):
    """不能出声就停，说全是哪几处。返回 (谱, 提醒)"""
    import 查谱
    d, out, lack, no_ff = inspect(path, upto)
    bad, hint = [x for x in out if x['级'] == '错'], [x for x in out if x['级'] != '错']
    if bad:
        for x in out:
            print(查谱.line(x), file=sys.stderr)
        raise Stop(WRONG, f'谱有 {len(bad)} 处错' + ('，先看 ' if len(bad) > 1 else '：') + 查谱.line(bad[0]).split('  ', 1)[1], 错=bad, 提醒=hint)
    if lack:
        cmd = f'python 编曲/编曲.py 装音色 {" ".join(lack)}'
        raise Stop(LACK, f'这几样音色还没装：{"、".join(lack)}。装：{cmd}', 缺=lack, 装=cmd, 提醒=hint)
    if no_ff:
        raise Stop(LACK, '谱里有"画面"，要 ffmpeg 才能封进去：装好并放进 PATH，或设 JSONSOUND_FFMPEG；只要声音就加 --到 4', 缺=['ffmpeg'], 提醒=hint)
    return d, hint


# ───────────────────────── 每个命令：返回给 --json 的结果 ─────────────────────────
def new(a):
    p = Path(a.谱).absolute()
    if p.exists():
        raise Stop(WRONG, f'已经有 {p}，不覆盖。换个名字')
    p.parent.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(ROOT / '示例/编曲.json', p)
    import 留言
    留言.forget(p)
    print(f'新谱：{p}\n出声：python 编曲/编曲.py 做 {show(p)}')
    return {'谱': str(p)}


def look(a):
    import 查谱
    d, hint = judge(a.谱, a.到)
    for x in hint:
        print(查谱.line(x))
    print('没有错' + (f'，{len(hint)} 条提醒' if hint else ''))
    return {'错': [], '提醒': hint, '留言': len(d.get('留言') or [])}


def _wrong(msg):
    raise Stop(WRONG, msg)


def saved(path):
    """人留的话被整份重写盖掉了就放回去"""
    import 留言
    p = Path(path).absolute()
    read(p)
    with 留言.hold(p):
        n = 留言.sync(p)
    if n: print(f'人留的话有 {n} 条被整份重写盖掉了，已放回。改完一条，用 留言 {show(path)} --删 号 删', file=sys.stderr)


def make(a):
    saved(a.谱)
    d, hint = judge(a.谱, a.到)
    if a.json:
        import 查谱
        for x in hint: print(查谱.line(x))
    import 编曲 as B, soundfile as sf, numpy as np
    B.die = _wrong
    R = B.do(a)                                                         # 只说这次真做了的；结果.json 里可能还留着上一版的成品
    out = Path(a.谱).absolute().parent / d.get('出', '出')
    got = {'到': R['到'], '结果': str(out / '结果.json'), '步': {k: str(out / v) if isinstance(v, str) else [str(out / f) for _, f in v] for k, v in R['步'].items()},
           '时长': R.get('时长'), '每段响': R['每段响'], '对点': R['对点'], '提醒': hint + [{'级': '提醒', '在': '画面', '错': x, '改': ''} for x in R['提醒']],
           '留言': len(d.get('留言') or [])}
    if '5' in R['步']:
        f = out / '成品.wav'; y, sr = sf.read(f, dtype='float32')
        peak = float(np.abs(y).max()) if len(y) else 0.
        loud = B._meter(sr).integrated_loudness(y) if len(y) > .5 * sr else float('-inf')
        got |= {'成品': str(f), '峰值': round(20 * math.log10(peak), 1) if peak else None, '响度': round(float(loud), 1) if math.isfinite(loud) else None, '静音': peak < .001}
        if got['静音']:
            print('!! 成品是静音：看看 段落 的"用"里有没有开层、型里有没有音', file=sys.stderr)
    return got


def ident(n):
    """一条留言的号：按内容算，别处加了删了都不会错位"""
    return hashlib.sha1(json.dumps(n, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:6]


def notes(a):
    import 留言
    p = Path(a.谱).absolute()
    saved(a.谱)
    have = read(p).get('留言') or []
    if a.删:
        lost = [k for k in a.删 if k not in map(ident, have)]
        if lost:
            raise Stop(WRONG, f'没有这几号留言：{"、".join(lost)}。先看一遍：python 编曲/编曲.py 留言 {show(a.谱)}')
        with 留言.hold(p):
            d = read(p); have, gone = d.get('留言') or [], []            # 写之前再读一次，不盖掉窗口刚存的
            for k in a.删:
                i = next((i for i, n in enumerate(have) if ident(n) == k), None)
                if i is not None: gone.append(have.pop(i))
            if not have: d.pop('留言', None)
            留言.write(p, d); 留言.sync(p, gone)
        print(f'删了 {len(a.删)} 条')
    got = [{'号': ident(n), **n} if isinstance(n, dict) else {'号': ident(n), '话': str(n)} for n in have]
    for n in got:
        print(f'{n["号"]}  {n.get("在", "整首")}{"–" + str(n["到"]) if n.get("到") else ""}{"  " + str(n["层"]) if n.get("层") else ""}  {n.get("话", "")}')
    if not got: print('没有留言')
    return {'留言': got}


def voices(a):
    import 音色 as Y, 音色包
    gone = set(音色包.lacking(Y.INST, bank))
    for kind in ('音', '和弦', '鼓'):
        print(f'【{kind}】')
        for k, (kd, f, say) in Y.INST.items():
            if kd == kind: print(f'  {k:8s} {say}' + ('（没装）' if k in gone else ''))
    if gone: print('没装的：python 编曲/编曲.py 装音色 名字…（或 --全）')
    return {'音色': [{'名': k, '类': kd, '说': say, '有': k not in gone} for k, (kd, f, say) in Y.INST.items()]}


def install(a):
    import 音色包
    names = list(a.名)
    if a.全: names = list(音色包.PACK['音色'])
    if a.谱:
        from 音色 import INST
        for x in read(a.谱).get('层') or []:
            ins = x.get('乐器'); names += ins.values() if isinstance(ins, dict) else [ins]
        names += [x.get('乐器') for x in read(a.谱).get('点缀') or []]
        names = [n for n in names if n in INST]
    elif not names:
        names = 音色包.PACK['基本包']
    known = set(音色包.PACK['音色'])
    if a.名 and not a.谱:
        from 音色 import INST
        odd = [n for n in a.名 if n not in INST]
        if odd: raise Stop(WRONG, f'没有音色 {"、".join(odd)}（看 python 编曲/编曲.py 音色）')
    names = list(dict.fromkeys(n for n in names if n in known))
    try:
        n, size = 音色包.install(names)
    except OSError as e:
        raise Stop(LACK, f'{e}。看看网络（要能连 raw.githubusercontent.com），再跑一次会接着下') from e
    print(f'装好了：新下 {n} 个录音，{size / 1e6:.0f} MB' if n else '都装过了')
    return {'新下': n, '字节': size, '放在': str(音色包.folder()), '音色': names}


def enroll(a):
    d = read(a.谱); p = Path(a.谱).absolute()
    spec = importlib.util.spec_from_file_location('听音', ROOT / '听音/听音.py')
    ting = importlib.util.module_from_spec(spec); spec.loader.exec_module(ting)
    bars = sum(int(s.get('小节', 0)) for s in d.get('段落') or []) or int((d.get('循环') or {}).get('小节', 0))
    f = ting.register_recent('编曲', str(p), f'{len(d.get("层") or [])} 层 · {bars} 小节')
    print(f'已放到首页第一个（{f}）')
    got = {'登记': str(f)}
    if a.开窗:
        exe = ROOT / '程序/JsonSound.exe'
        flags = getattr(subprocess, 'DETACHED_PROCESS', 0) | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
        if os.name == 'nt' and exe.is_file():
            subprocess.Popen([str(exe), str(p)], cwd=exe.parent, creationflags=flags)
            print('开了 JsonSound 窗口'); got['窗口'] = 'JsonSound.exe'
        else:                                                           # 没有桌面窗口：同一个页面用浏览器看
            log = p.parent / d.get('出', '出') / '窗口.log'; log.parent.mkdir(exist_ok=True)
            with open(log, 'wb') as w:
                proc = subprocess.Popen([sys.executable, '-X', 'utf8', str(HERE / '界面.py'), str(p)], stdout=w, stderr=w, stdin=subprocess.DEVNULL, env={**os.environ, 'JSONSOUND_WAIT': '3600'},
                                        creationflags=flags, **({} if os.name == 'nt' else {'start_new_session': True}))
            url = ''
            for _ in range(150):
                url = next((x for x in log.read_text(encoding='utf-8', errors='replace').splitlines() if x.startswith('http')), '')
                if url or proc.poll() is not None: break
                time.sleep(.2)
            if not url: raise Stop(BROKE, f'窗口没起来，看 {log}')
            print(f'在浏览器里打开（一小时内有效，关掉页面就退出）：{url}'); got['网址'] = url
    return got


# ───────────────────────── 入口 ─────────────────────────
@contextlib.contextmanager
def only_json(on):
    """--json：标准输出只留给最后那个对象。连子进程（ffmpeg、出完跑）的输出也改去标准错误"""
    if not on:
        yield lambda got: None
        return
    sys.stdout.flush(); keep = os.dup(1); os.dup2(2, 1)
    try:
        yield lambda got: os.write(keep, (json.dumps(got, ensure_ascii=False) + '\n').encode('utf-8'))
    finally:
        sys.stdout.flush(); os.dup2(keep, 1); os.close(keep)


class Parser(argparse.ArgumentParser):
    def error(self, msg):
        raise Stop(WRONG, f'命令写错了：{msg}\n{self.format_usage().strip()}')


def parser():
    ap = Parser(prog='编曲.py', description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(required=True, metavar='命令', parser_class=Parser)

    def add(name, run, say, light=False):                               # light：只用标准库，没装依赖也能跑
        p = sub.add_parser(name, help=say, description=say); p.set_defaults(run=run, 轻=light)
        p.add_argument('--json', action='store_true', help='标准输出只打一个 JSON 对象'); return p
    p = add('新', new, '拷一份能直接出声的谱', True); p.add_argument('谱')
    for name, run, say in (('查', look, '查对错和缺什么，不出声'), ('做', make, '出声')):
        p = add(name, run, say); p.add_argument('谱')
        p.add_argument('--到', type=int, default=5, choices=range(1, 6), help='做到第几步（1 循环 2 旋律 3 排段落 4 点缀 5 成品）')
    p = add('留言', notes, '读人留的意见；改完用 --删 删掉', True); p.add_argument('谱'); p.add_argument('--删', nargs='+', metavar='号')
    add('音色', voices, '列出音色，标出没装的')
    p = add('装音色', install, '下载录音（CC0）。什么都不写就装基本包'); p.add_argument('名', nargs='*'); p.add_argument('--谱', help='这份谱要的都装上'); p.add_argument('--全', action='store_true', help='全部，约 540 MB')
    p = add('登记', enroll, '放到窗口首页第一个'); p.add_argument('谱'); p.add_argument('--开窗', action='store_true', help='给人看：开窗口（没有桌面窗口就给一个浏览器网址）')
    return ap


def main(script):
    for f in (sys.stdout, sys.stderr):
        if f: f.reconfigure(encoding='utf-8', errors='replace')
    early = a = None
    try:
        a = parser().parse_args()
        if not a.轻: ready(script)                                      # 换 Python 要在改输出之前，不然它的 JSON 会跑到标准错误
    except Stop as e:
        early = e
    with only_json('--json' in sys.argv[1:]) as tell:
        try:
            if early: raise early
            got, code = a.run(a) or {}, OK
        except Stop as e:
            got, code = {'说': e.msg, **e.more}, e.code
            print('错：' + e.msg, file=sys.stderr)
        except Exception as e:
            traceback.print_exc()
            got, code = {'说': f'程序出错：{type(e).__name__}：{e}'}, BROKE
            print('错：' + got['说'], file=sys.stderr)
        tell({'好': code == OK, '码': code, **got})
    return code
