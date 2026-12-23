# -*- coding: utf-8 -*-
"""查谱：出声之前把 编曲.json 从头到尾看一遍，一次说全哪几处不对、在哪个字段、怎么改。不碰声音，几十毫秒。
    错   ＝ 照这样做一定停在半路（和 编曲.py 真做时的规矩一致，不多拦）
    提醒 ＝ 做得出来，但多半不是你想要的（写错的字段名、没人用的型、越界的位置）
每条是 {"级", "在", "错", "改"}；"在" 是字段路径，数组从 0 数，比如 层[2].音.A
"""
import difflib, json, math, re
from pathlib import Path

TOP = {'名', '曲名', '标题', '速度', '每小节拍', '每拍格', '拍号', '拍号分母', '分母', '开头空', '摇摆', '画面', '对点', '层', '循环', '段落', '点缀', '点缀混响', '停', '混音', '响度', '母带', '尾巴秒', '混响秒', '留言', '出', '出完跑'}
LAYER = {'名', '乐器', '型', '音', '和弦', '力', '声像', '混响', '让底鼓', '收', '八度', '音区', '道响', '贝斯', '主旋律', 'kind'}
POS = re.compile(r'\s*(\d+)(?:\.(\d+))?(?:\+([\d.]+))?\s*')
NOTE = re.compile(r'[A-Ga-g][#b]?-?\d')


def read(path):
    """读谱。返回 (谱, 错的列表)。容得下 Windows 记事本和 PowerShell 写的 BOM"""
    bad = lambda what, fix, at='': (None, [{'级': '错', '在': at, '错': what, '改': fix}])
    try:
        text = Path(path).read_text(encoding='utf-8-sig')
    except FileNotFoundError:
        return bad(f'没有这个文件：{path}', '路径写全；还没有谱就先 编曲.py 新 编曲.json')
    except UnicodeDecodeError:
        return bad('不是 UTF-8 编码', '用 UTF-8 重新存一遍')
    except OSError as e:
        return bad(f'读不了：{e}', '看看路径和权限')
    try:
        d = json.loads(text)
    except ValueError as e:
        line = (text.splitlines() or [''])[min(e.lineno, len(text.splitlines()) or 1) - 1].strip()[:80] if hasattr(e, 'lineno') else ''
        return bad(f'JSON 写坏了：{e.msg}', f'看这一行附近（多半是少了或多了逗号、引号没配对）：{line}', f'第 {e.lineno} 行第 {e.colno} 列')
    if not isinstance(d, dict):
        return bad('最外层要是 {…}', '照 示例/编曲.json 的样子写')
    return d, []


def check(d, INST, Q, base='.', upto=5):
    """d：读好的谱；INST：音色名单；Q：认得的和弦；base：谱所在文件夹；upto：打算做到第几步"""
    out = []

    def say(level, at, what, fix):
        out.append({'级': level, '在': at, '错': what, '改': fix})
    err = lambda *a: say('错', *a)
    hint = lambda *a: say('提醒', *a)

    def like(x, names):
        near = difflib.get_close_matches(str(x), [str(n) for n in names], 1, .5)
        return f'是不是想写"{near[0]}"？' if near else ''

    def num(v, at, whole=False, over=None):
        try:
            x = int(v) if whole else float(v)
            if not math.isfinite(x): raise ValueError
        except (TypeError, ValueError):
            err(at, f'要是{"整数" if whole else "数"}，现在是 {json.dumps(v, ensure_ascii=False)}', '写成数字，不加引号'); return None
        if over is not None and x <= over:
            err(at, f'要大于 {over}，现在是 {x}', '改成正数'); return None
        return x

    def unknown(o, known, at):
        for k in o:
            if k not in known:
                hint(f'{at}{k}', f'不认识"{k}"，会被忽略', like(k, known) or '删掉，或对照 编曲/说明.md 的字段名')

    unknown(d, TOP, '')
    if not d.get('速度'):
        err('速度', '没写速度', '加上每分钟几拍，如 "速度": 120')
        bpm = None
    else:
        bpm = num(d['速度'], '速度', over=0)
    beats = num(d.get('每小节拍', 4), '每小节拍', True, 0)
    grid = num(d.get('每拍格', 4), '每拍格', True, 0)
    for k in ('开头空', '摇摆', '响度', '尾巴秒', '混响秒', '点缀混响'):
        if k in d: num(d[k], k)
    per = beats * grid if beats and grid else None

    # 层
    layers = d.get('层')
    if not isinstance(layers, list) or not layers:
        err('层', '没有层', '至少写一层：{"名": "鼓", "乐器": {"底鼓": "底鼓"}, "型": {"A": {"底鼓": "x... x... x... x..."}}}')
        layers = []
    by, where = {}, {}
    for i, L in enumerate(layers):
        at = f'层[{i}]'
        if not isinstance(L, dict):
            err(at, '一层要是 {…}', '照 示例/编曲.json 的样子写'); continue
        unknown(L, LAYER, f'{at}.')
        name = L.get('名')
        if not name:
            err(f'{at}.名', '这层没有名字', '加上 "名": "鼓"（段落、循环里按这个名字用它）'); continue
        if not isinstance(name, str):
            err(f'{at}.名', '名字要是文字', '加引号'); continue
        if name in by:
            hint(f'{at}.名', f'和 {where[name]} 重名，后一层用不上', '换个名字')
        ins, kind = L.get('乐器'), L.get('kind')
        if isinstance(ins, dict):
            kind = kind or '鼓'
            for lane, n in ins.items():
                if n not in INST:
                    err(f'{at}.乐器.{lane}', f'没有音色"{n}"', like(n, INST) or '看 编曲.py 音色'); kind = '坏'
                elif INST[n][0] != '鼓':
                    hint(f'{at}.乐器.{lane}', f'"{n}"不是鼓类音色，当鼓敲出来会很怪', '换成 编曲.py 音色 里【鼓】那一类')
        elif not isinstance(ins, str) or ins not in INST:
            err(f'{at}.乐器', f'没有音色"{ins}"' if ins else '没写乐器', like(ins, INST) or '看 编曲.py 音色'); kind = '坏'
        elif INST[ins][0] == '鼓':
            err(f'{at}.乐器', f'"{ins}"是鼓类音色，不能直接写名字', f'写成一组：{{"{ins}": "{ins}"}}，型也按道写：{{"A": {{"{ins}": "x..."}}}}'); kind = '坏'
        else:
            kind = kind or INST[ins][0]
        for k in ('力', '声像', '混响', '让底鼓', '收'):
            if k in L: num(L[k], f'{at}.{k}')
        for k in ('八度', '音区'):
            if k in L: num(L[k], f'{at}.{k}', True)
        for k, v in (L.get('道响') or {}).items(): num(v, f'{at}.道响.{k}')
        by.setdefault(name, (L, kind, at)); where.setdefault(name, at)

    # 型、音、和弦：用到的写错是错，没人用的只提醒
    def cells(s, at, tell, what):
        c = [x for x in str(s) if x not in ' |\n']
        if not c:
            tell(at, f'{what}是空的', f'一小节写 {per} 格'); return c
        if per and len(c) % per:
            tell(at, f'有 {len(c)} 格，不是一小节 {per} 格的整数倍', f'{"补" if per - len(c) % per <= per // 2 else "删"} {min(per - len(c) % per, len(c) % per)} 格（空格和 | 不算格）')
        odd = sorted(set(c) - set('Xxo.-'))
        if odd: hint(at, f'有不认识的格子 {" ".join(odd)}，会当成不打', 'X 重、x 普通、o 轻、. 不打' + ('、- 按住' if what == '节奏' else ''))
        return c

    def pattern(L, kind, at, pid, tell):
        if kind == '鼓':
            p = L['型'][pid]
            if not isinstance(p, dict) or not p:
                tell(f'{at}.型.{pid}', '鼓的型要按道写', '{"底鼓": "x... x... x... x..."}'); return
            for lane, s in p.items():
                if lane not in L['乐器']:
                    tell(f'{at}.型.{pid}.{lane}', f'乐器里没有"{lane}"这一道', like(lane, L['乐器']) or f'在 {at}.乐器 里加上 "{lane}": "音色名"')
                cells(s, f'{at}.型.{pid}.{lane}', tell, '这一道')
        elif kind == '音':
            tk = [t for t in re.split(r'[\s|]+', str(L['音'][pid])) if t]
            p = f'{at}.音.{pid}'
            if not tk:
                tell(p, '一个音也没有', f'一小节写 {per} 格'); return
            if per and len(tk) % per:
                tell(p, f'有 {len(tk)} 格，不是一小节 {per} 格的整数倍', f'{"补" if per - len(tk) % per <= per // 2 else "删"} {min(per - len(tk) % per, len(tk) % per)} 格（一格一个，空格隔开：音名、- 延长、. 休止）')
            for n, t in enumerate(tk):
                if t in '.-': continue
                for x in t.rstrip('!_').split('+'):
                    if not NOTE.fullmatch(x.strip()):
                        tell(p, f'第 {n + 1} 格"{t}"认不出', '写成 E4、F#3、Bb2；重 E4!、轻 E4_、同时 E4+G4；- 延长、. 休止')
        elif kind == '和弦':
            p = f'{at}.和弦.{pid}'
            bars = [b.split() for b in str(L['和弦'][pid]).split('|') if b.strip()]
            if not bars: tell(p, '一个和弦也没有', '写成 "Am | F | C | G"')
            for n, b in enumerate(bars):
                for sym in b:
                    m = re.fullmatch(r'([A-G][#b]?)(.*?)(?:/([A-G][#b]?))?', sym)
                    if sym not in ('.', '-') and (not m or m.group(2) not in Q):
                        tell(p, f'第 {n + 1} 小节"{sym}"认不出', f'能写：{" ".join("C" + q for q in Q)}；低音写 /B')
            rhythm = (L.get('型') or {}).get(pid)
            if rhythm is not None: cells(rhythm, f'{at}.型.{pid}', tell, '节奏')

    KEY = {'鼓': '型', '音': '音', '和弦': '和弦'}
    seen = set()

    def use(o, at, strict):
        if not isinstance(o, dict):
            err(at, '要是 {层名: 型名}', '如 {"鼓": "A"}'); return
        for name, pid in o.items():
            p = f'{at}.{name}'
            if name not in by:
                (err if strict else hint)(p, f'没有叫"{name}"的层', like(name, by) or f'有的层：{"、".join(by) or "（没有）"}'); continue
            if pid is None: continue
            L, kind, lat = by[name]
            if kind not in KEY: continue
            m = re.fullmatch(r'(.+?)@(\d+)', str(pid)); pid = m.group(1) if m else str(pid)
            box = L.get(KEY[kind])
            if not isinstance(box, dict) or not box.get(pid):
                has = list(box) if isinstance(box, dict) else []
                err(p, f'层"{name}"没有{KEY[kind]}"{pid}"', f'在 {lat}.{KEY[kind]} 里加上 "{pid}"' + (f'，或改用 {"、".join(has)}' if has else '')); continue
            if (name, pid) not in seen:
                seen.add((name, pid)); pattern(L, kind, lat, pid, err)

    loop = d.get('循环')
    if not isinstance(loop, dict) or not loop:
        err('循环', '没写循环（第 1 步：最满的那几小节）', '"循环": {"小节": 4, "用": {"鼓": "A"}}')
    else:
        num(loop.get('小节'), '循环.小节', True, 0); use(loop.get('用'), '循环.用', False)
    secs, total = d.get('段落') or [], 0
    if not secs:
        (err if upto >= 2 else hint)('段落', '没有段落，只能做第 1 步', '"段落": [{"名": "主歌", "小节": 8, "用": {"鼓": "A"}}]；只想听循环就加 --到 1')
    elif not isinstance(secs, list):
        err('段落', '要是 […]', '每段一个 {…}'); secs = []
    for i, s in enumerate(secs):
        at = f'段落[{i}]'
        if not isinstance(s, dict):
            err(at, '一段要是 {…}', '{"名": "主歌", "小节": 8, "用": {"鼓": "A"}}'); continue
        unknown(s, {'名', '小节', '用', '响'}, f'{at}.')
        total += num(s.get('小节'), f'{at}.小节', True, 0) or 0
        if '响' in s: num(s['响'], f'{at}.响')
        use(s.get('用', {}), f'{at}.用', True)
    for name, (L, kind, at) in by.items():
        for pid in (L.get(KEY.get(kind)) or {}) if isinstance(L.get(KEY.get(kind)), dict) else {}:
            if (name, pid) not in seen:
                n = len(out); pattern(L, kind, at, pid, hint)
                if len(out) == n: hint(f'{at}.{KEY[kind]}.{pid}', '写了没用上', '在 段落 或 循环 的"用"里用它，或删掉')

    # 位置
    bar = 60 / bpm * beats if bpm and beats else None
    t0 = d.get('开头空', 0) if isinstance(d.get('开头空', 0), (int, float)) else 0

    def pos(v, at, tell=err):
        """返回秒；和 编曲.py 的 at() 同一套写法"""
        if isinstance(v, dict) and '秒' in v: v = v['秒']
        if isinstance(v, (int, float)) and not isinstance(v, bool): sec = float(v)
        else:
            m = POS.fullmatch(str(v))
            if not m or (m.group(3) or '0').count('.') > 1 or m.group(3) == '.':
                tell(at, f'认不出位置 {json.dumps(v, ensure_ascii=False)}', '写成 "9.2"（第 9 小节第 2 拍）、"9.2+0.5" 或秒数'); return None
            if bar is None: return None
            b, k, f = int(m.group(1)), int(m.group(2) or 1), float(m.group(3) or 0)
            if b < 1 or not 1 <= k <= beats: hint(at, f'"{v}" 不在一小节 {beats} 拍里（小节、拍都从 1 数）', f'拍写 1 到 {beats}')
            sec = t0 + (b - 1) * bar + (k - 1 + f) * bar / beats
        if bar and total and sec > t0 + total * bar + 1e-6:
            hint(at, f'在 {sec:.1f} 秒，超过了整首的结尾（{total} 小节）', '往前挪，或加长段落')
        return sec

    if upto >= 4:
        for i, a in enumerate(d.get('点缀') or []):
            at = f'点缀[{i}]'
            if not isinstance(a, dict): err(at, '要是 {…}', '{"在": "5.1", "乐器": "镲"}'); continue
            n = a.get('乐器')
            if n not in INST or INST[n][0] != '鼓':
                err(f'{at}.乐器', f'"{n}"不是鼓类音色', like(n, [k for k, v in INST.items() if v[0] == '鼓']) or '看 编曲.py 音色 里【鼓】那一类')
            if '在' not in a: err(f'{at}.在', '没写在哪', '如 "在": "5.1"')
            else: pos(a['在'], f'{at}.在')
            for k in ('力', '声像'):
                if k in a: num(a[k], f'{at}.{k}')
        for i, s in enumerate(d.get('停') or []):
            at = f'停[{i}]'
            if not isinstance(s, dict) or '从' not in s or '到' not in s:
                err(at, '要写 从 和 到', '{"从": "4.4+0.5", "到": "5.1", "留": ["钩子"]}'); continue
            a, z = pos(s['从'], f'{at}.从'), pos(s['到'], f'{at}.到')
            if a is not None and z is not None and z <= a: hint(at, '"到"不比"从"晚，等于没停', '把"到"往后写')
            for k in s.get('留') or []:
                if k not in by and k != '点缀': hint(f'{at}.留', f'没有叫"{k}"的层', like(k, [*by, '点缀']))
    mix = d.get('混音') or {}
    if not isinstance(mix, dict): err('混音', '要是 {层名: 分贝}', '{"鼓": -1}')
    else:
        for k, v in mix.items():
            if k in by or k == '点缀': num(v, f'混音.{k}')
            else: hint(f'混音.{k}', f'没有叫"{k}"的层', like(k, [*by, '点缀']) or '删掉')
    if upto >= 5:
        pts, at = d.get('对点'), '对点'
        if isinstance(pts, str):
            f = Path(base) / pts
            pts, bad = read(f) if not f.is_file() else (None, [])
            if bad: err('对点', f'找不到文件 {f}', '路径相对谱所在的文件夹写')
            else:
                try: pts = json.loads(f.read_text(encoding='utf-8-sig'))
                except ValueError as e: err('对点', f'{f.name} 的 JSON 写坏了：{e}', '修好那个文件')
        for i, p in enumerate(pts or [] if isinstance(pts, list) else []):
            if not isinstance(p, dict): err(f'对点[{i}]', '要是 {…}', '{"在": "7.1", "轻重": "重"}'); continue
            if '秒' in p: num(p['秒'], f'对点[{i}].秒')
            elif '在' in p: pos(p['在'], f'对点[{i}].在')
            else: err(f'对点[{i}]', '没写在哪', '加 "在": "7.1" 或 "秒": 12.5')
            if p.get('轻重', '') not in ('重', '中', '轻', ''): hint(f'对点[{i}].轻重', f'"{p["轻重"]}"不会被检查', '写"重"或"中"')
        for k in ('画面', '出完跑'):
            if d.get(k) and not (Path(base) / str(d[k])).is_file():
                err(k, f'找不到文件 {Path(base) / str(d[k])}', '路径相对谱所在的文件夹写；没有就删掉这个字段')
    for i, n in enumerate(d.get('留言') or []):
        if isinstance(n, dict) and '在' in n: pos(n['在'], f'留言[{i}].在', hint)
    return sorted(out, key=lambda x: x['级'] != '错')


def line(x):
    return f'{x["级"]}  {x["在"] or "整份谱"}：{x["错"]}' + (f' → {x["改"]}' if x['改'] else '')
