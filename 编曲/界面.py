# -*- coding: utf-8 -*-
"""编曲的窗口：看每层怎么叠、单听一层、点格子开关某段的某层、调每层多响、留言给 AI。
    ../环境/配乐/.venv/Scripts/python.exe 界面.py 编曲.json     打印网址；平时由 ../程序/编曲.exe 开
谱（编曲.json）一变——不管是窗口里点的，还是 AI 在对话里改的——就自动重新出声，窗口跟着刷新。
窗口里每改一次，改之前的谱存进 出/改动/，“撤销”拿回上一份。
"""
import json, os, subprocess, sys, threading, time, urllib.error, urllib.request
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import importlib.util
import 命令
if __name__ == '__main__':
    try:
        命令.ready(__file__)
    except 命令.Stop as e:
        sys.exit(e.msg)
_spec = importlib.util.spec_from_file_location('听音界面', HERE.parent / '听音/界面.py')
J = importlib.util.module_from_spec(_spec); _spec.loader.exec_module(J)      # 听音的小服务：serve、KEY、stay_open，两个窗口一套
import 查谱, 留言, 音色包
import 编曲 as B
import 音色 as Y


def _die(msg):
    raise SystemExit(msg)
B.die = _die          # 在窗口里谱写错了，别退出，把哪里错告诉页面


def _repo_root():
    override = os.environ.get('JSONSOUND_ROOT')
    return Path(override).resolve() if override else HERE.parent


PY = 命令.env_python() or Path(sys.executable)
sse_bus = J.SseBus()


def instrument_catalog():
    """从 音色.py 导出可用音色目录，供编曲界面选择。"有"：录音下载了没有"""
    gone = set(音色包.lacking(Y.INST, 命令.bank))
    return [{'名': k, '类': kd, '说': desc, '有': k not in gone} for k, (kd, _, desc) in Y.INST.items()]


def find_jsoncut_exe():
    """查找 JsonCut.exe：优先 JSONCUT_EXE 环境变量，其次同级 ../jsoncut/app/JsonCut.exe。"""
    env_exe = os.environ.get('JSONCUT_EXE')
    if env_exe:
        p = Path(env_exe).expanduser().resolve()
        if p.is_file():
            return p
    root = _repo_root()
    for cand in (
        root.parent / 'jsoncut/app/JsonCut.exe',
        root.parent / 'JsonCut/app/JsonCut.exe',
    ):
        if cand.is_file():
            return cand.resolve()
    return None


def read_jsoncut_recent():
    """读取 %LOCALAPPDATA%\\JsonCut\\recent.json 中现存的最近工程路径列表。"""
    override = os.environ.get('JSONCUT_DATA_DIR')
    base = Path(override).resolve() if override else (Path(os.environ.get('LOCALAPPDATA', '')) / 'JsonCut')
    recent_file = base / 'recent.json'
    if not recent_file.is_file():
        return []
    try:
        items = json.loads(recent_file.read_text(encoding='utf-8-sig'))
        if not isinstance(items, list):
            return []
    except (OSError, ValueError):
        return []
    out = []
    for item in items:
        p = item.get('path') if isinstance(item, dict) else None
        if isinstance(p, str) and p.strip():
            fp = Path(p)
            if fp.is_file():
                out.append({'path': str(fp.resolve()), 'updatedAt': item.get('updatedAt', 0)})
    return out


def send_to_jsoncut(score_path, out_dir):
    """登记编曲并联动 JsonCut：优先调用运行中的 /api/jsonsound/import，否则启动 JsonCut.exe。"""
    score = Path(score_path).resolve()
    out_dir = Path(out_dir).resolve()
    d = json.loads(score.read_text(encoding='utf-8-sig'))
    title = next((str(d[k]).strip() for k in ('名', '曲名', '标题') if isinstance(d.get(k), str) and str(d[k]).strip()), '') or score.parent.name
    layers_count = len(d.get('层') or [])
    bars_count = sum(int(s.get('小节', 0)) for s in (d.get('段落') or [])) or int((d.get('循环') or {}).get('小节', 0))
    J.ting.register_recent('编曲', str(score), f'{layers_count} 层 · {bars_count} 小节')

    master_wav = out_dir / '成品.wav'
    audio_path = str(master_wav.resolve()) if master_wav.is_file() else None

    candidates = []
    env_url = os.environ.get('JSONCUT_URL', '').strip().rstrip('/')
    if env_url:
        candidates.append(env_url)
    if 'http://127.0.0.1:4173' not in candidates:
        candidates.append('http://127.0.0.1:4173')

    for url in candidates:
        try:
            with urllib.request.urlopen(f'{url}/api/health', timeout=0.6) as r:
                health = json.loads(r.read().decode('utf-8'))
            if r.status == 200 and isinstance(health, dict) and health.get('ok'):
                payload = json.dumps({
                    'sourcePath': str(score),
                    'audioPath': audio_path,
                    'sheetPath': str(score),
                    'name': title,
                    'includeMarkers': True,
                }, ensure_ascii=False).encode('utf-8')
                req = urllib.request.Request(
                    f'{url}/api/jsonsound/import',
                    data=payload,
                    headers={'Content-Type': 'application/json; charset=utf-8'},
                    method='POST',
                )
                with urllib.request.urlopen(req, timeout=5.0) as resp:
                    res = json.loads(resp.read().decode('utf-8'))
                proj_name = Path(health['projectPath']).parent.name if health.get('projectPath') else '当前工程'
                return {
                    '好': True,
                    '方式': 'import',
                    'url': url,
                    '说': f'已直接导入到运行中的 JsonCut（{proj_name}）',
                    '结果': res,
                }
        except urllib.error.HTTPError as e:
            err_raw = e.read().decode('utf-8', 'replace')
            try:
                err_msg = json.loads(err_raw).get('error') or err_raw
            except ValueError:
                err_msg = err_raw
            return {'好': False, '方式': 'import_error', '说': f'JsonCut 导入失败：{err_msg}'}
        except (OSError, ValueError, urllib.error.URLError):
            continue

    exe = find_jsoncut_exe()
    recent = read_jsoncut_recent()
    if exe is not None:
        args = [str(exe)]
        if recent:
            args.append(recent[0]['path'])
        flags = getattr(subprocess, 'DETACHED_PROCESS', 0) | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
        subprocess.Popen(args, cwd=str(exe.parent), creationflags=flags)
        proj_note = f'（打开最近工程：{Path(recent[0]["path"]).parent.name}）' if recent else ''
        return {
            '好': True,
            '方式': 'launch',
            'exe': str(exe),
            '最近工程': recent[0]['path'] if recent else None,
            '说': f'已登记到最近列表并启动 JsonCut{proj_note}，在顶部点「从 JsonSound 导入」即可引入本曲',
        }

    return {
        '好': False,
        '方式': 'missing',
        '说': '未找到 JsonCut.exe（可通过环境变量 JSONCUT_EXE 指定，或放在同级 ../jsoncut/app/JsonCut.exe）。当前编曲已登记到 JsonSound 最近列表。',
    }


class Work:
    """谱一变就重新出声。正在出声时又变了，出完再出一遍"""
    def __init__(self, score, bus=None):
        self.score = Path(score).resolve()
        self.out = self.score.parent / (查谱.read(self.score)[0] or {}).get('出', '出')      # 谱写坏了窗口也要能开，好告诉人哪里坏
        self.bus = bus if bus is not None else sse_bus
        self.lock = threading.Lock()
        self.busy = False
        self.again = False
        self.cancelled = False
        self.proc = None
        self.err = ''
        self.log = ''
        self.seen = 0
        self.progress = {'busy': False, 'step': 0, 'total': 5, 'label': ''}

    @staticmethod
    def _kill_proc(proc):
        if proc is None:
            return
        try:
            if os.name == 'nt':
                subprocess.run(
                    ['taskkill', '/T', '/F', '/PID', str(proc.pid)],
                    capture_output=True, timeout=5,
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                )
        except Exception:
            pass
        try:
            if proc.poll() is None:
                proc.kill()
        except Exception:
            pass

    def poke(self):
        prog_snap = None
        with self.lock:
            if self.busy:
                self.again = True
                self.cancelled = False
                return
            self.busy = True
            self.again = False
            self.cancelled = False
            self.progress = {'busy': True, 'step': 0, 'total': 5, 'label': '准备重渲'}
            prog_snap = dict(self.progress)
        if prog_snap is not None and self.bus is not None:
            self.bus.publish('progress', prog_snap)
        threading.Thread(target=self.run, daemon=True).start()

    def cancel(self):
        prog_snap = None
        with self.lock:
            was_busy = self.busy
            self.cancelled = True
            self.again = False
            proc = self.proc
            if was_busy:
                self.progress = {'busy': False, 'cancelled': True, 'step': 0, 'total': 5, 'label': '已取消重渲'}
                prog_snap = dict(self.progress)
        if proc is not None:
            self._kill_proc(proc)
        if prog_snap is not None and self.bus is not None:
            self.bus.publish('progress', prog_snap)
        return was_busy

    def run(self):
        while True:
            with self.lock:
                if self.cancelled:
                    if self.again:
                        self.again = False
                        self.cancelled = False
                        self.progress = {'busy': True, 'step': 0, 'total': 5, 'label': '准备重渲'}
                        prog_snap = dict(self.progress)
                    else:
                        self.proc = None
                        self.busy = False
                        return
                else:
                    prog_snap = None
            if prog_snap is not None and self.bus is not None:
                self.bus.publish('progress', prog_snap)

            rc = 0
            stdout_chunks = []
            stderr_lines = []
            run_exc = None
            proc = None
            try:
                d = json.loads(self.score.read_text(encoding='utf-8-sig'))
                upto = 5 if d.get('段落') else 1
                env = {**os.environ, 'PYTHONUTF8': '1', 'PYTHONUNBUFFERED': '1'}
                proc = subprocess.Popen(
                    [str(PY), str(HERE / '编曲.py'), '做', str(self.score), '--到', str(upto)],
                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                    text=True, encoding='utf-8', errors='replace', bufsize=1,
                    env=env, creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
                )
                kill_early = False
                with self.lock:
                    if self.cancelled:
                        kill_early = True
                    else:
                        self.proc = proc
                if kill_early:
                    self._kill_proc(proc)
                t_err = threading.Thread(target=lambda: stderr_lines.extend(proc.stderr), daemon=True)
                t_err.start()
                try:
                    for line in proc.stdout:
                        stdout_chunks.append(line)
                        s = line.strip()
                        if s.startswith('@@PROGRESS '):
                            try:
                                p = json.loads(s[len('@@PROGRESS '):])
                            except ValueError:
                                continue
                            snap = None
                            with self.lock:
                                if not self.cancelled:
                                    self.progress = {
                                        'busy': True,
                                        'step': int(p.get('step', 0)),
                                        'total': int(p.get('total', 5)),
                                        'label': str(p.get('label', '')),
                                    }
                                    snap = dict(self.progress)
                            if snap is not None and self.bus is not None:
                                self.bus.publish('progress', snap)
                finally:
                    try:
                        proc.stdout.close()
                    except Exception:
                        pass
                    rc = proc.wait()
                    t_err.join(timeout=2.0)
                    try:
                        proc.stderr.close()
                    except Exception:
                        pass
            except Exception as e:
                run_exc = e

            publish_snap = None
            with self.lock:
                self.proc = None
                if self.again:
                    self.again = False
                    self.cancelled = False
                    self.progress = {'busy': True, 'step': 0, 'total': 5, 'label': '准备重渲'}
                    publish_snap = dict(self.progress)
                    keep_going = True
                else:
                    keep_going = False
                    was_cancelled = self.cancelled
                    if not was_cancelled:
                        self.log = ''.join(stdout_chunks)[-4000:]
                        if run_exc is not None:
                            self.err = str(run_exc)[:300]
                        else:
                            err_txt = ''.join(stderr_lines).strip()
                            self.err = (err_txt.splitlines() or ['没说原因'])[-1][:300] if rc else ''
                        self.progress = {
                            'busy': False, 'step': 5, 'total': 5,
                            'label': '完成', 'done': True, 'err': self.err,
                        }
                        publish_snap = dict(self.progress)
                    self.busy = False
            if publish_snap is not None and self.bus is not None:
                self.bus.publish('progress', publish_snap)
            if not keep_going:
                return

    def sound(self):
        """谱里和声音有关的部分（留言不算：只留言不用重新出声）"""
        try:
            d = json.loads(self.score.read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            return None
        d.pop('留言', None)
        return json.dumps(d, sort_keys=True, ensure_ascii=False)

    def watch(self, changed=lambda: None):
        """谱改了（窗口点的、AI 改的都算）：停 1 秒，没再变就出声。changed：每次变了先叫它"""
        last, was = None, self.sound()
        while True:
            try:
                m = self.score.stat().st_mtime_ns
            except OSError:
                m = last
            if m != last:
                if last is not None:
                    time.sleep(1)
                    try:
                        if self.score.stat().st_mtime_ns != m:
                            continue
                    except OSError:
                        continue
                    changed()
                    now = self.sound()
                    if now is not None and now != was:
                        self.poke()
                    was = now if now is not None else was
                last = m
            time.sleep(.5)


def view(score):
    """谱读成窗口好画的样子"""
    d = json.loads(score.read_text(encoding='utf-8-sig'))
    sc = B.Score(score)
    mix = d.get('混音', {})
    layers = []
    for L in sc.layers:
        ins = L['乐器']
        layers.append({'名': L['名'], '类': L['kind'], '乐器': ins if isinstance(ins, str) else '、'.join(dict.fromkeys(ins.values())),
                       '乐器表': dict(ins) if isinstance(ins, dict) else None,
                       '说': Y.INST[ins][2] if isinstance(ins, str) else '鼓：' + '、'.join(f'{k}用{v}' for k, v in ins.items()),
                       '道': list(ins) if isinstance(ins, dict) else None, '主旋律': bool(L.get('主旋律')), '贝斯': bool(L.get('贝斯')),
                       '响': float(mix.get(L['名'], B.DEFAULT_DB[L['kind']])), '默认响': B.DEFAULT_DB[L['kind']]})
    secs, b, chords = [], 0, []
    chord_layers = [L for L in sc.layers if L['kind'] == '和弦']
    def bar_chords(use_map, nbars, start_b):
        for L in chord_layers:
            raw_pid = use_map.get(L['名'])
            if raw_pid is None:
                continue
            pid_s = str(raw_pid)
            pid, off = (pid_s.split('@', 1)[0], int(pid_s.split('@', 1)[1]) - 1) if '@' in pid_s else (pid_s, 0)
            prog = (L.get('和弦') or {}).get(pid)
            if not prog:
                continue
            bars_ = [x.split() for x in str(prog).split('|') if x.strip()]
            if not bars_:
                continue
            for bi in range(nbars):
                syms = bars_[(off + bi) % len(bars_)]
                chords.append({'小节': start_b + bi, '和弦': ' '.join(syms)})
            return
    for i, s in enumerate(sc.sections):
        n = int(s['小节'])
        use_map = {k: v for k, v in s.get('用', {}).items() if v is not None}
        secs.append({'名': s.get('名', ''), '从': b, '小节': n, '用': use_map, '响': float(s.get('响', 0))})
        bar_chords(use_map, n, b)
        b += n
    loop = d.get('循环') or {}
    if not secs and loop.get('小节'):
        bar_chords({k: v for k, v in loop.get('用', {}).items() if v is not None}, int(loop['小节']), 0)
    pts = d.get('对点')
    if isinstance(pts, str):
        try:
            pts = json.loads((score.parent / pts).read_text(encoding='utf-8-sig'))
        except (OSError, ValueError):
            pts = []
    marks = [{'秒': float(p['秒']) if '秒' in p else sc.at(p['在']), '轻重': p.get('轻重', ''), '动作': p.get('动作', '')} for p in pts or []]
    notes = [{**n, '秒': sc.at(n['在']), **({'止秒': sc.at(n['到'])} if n.get('到') else {})} for n in d.get('留言', []) if '在' in n]
    raw_title = next((str(d[k]).strip() for k in ('名', '曲名', '标题') if isinstance(d.get(k), str) and str(d[k]).strip()), '')
    if not raw_title:
        raw_title = '未命名编曲'
    return {'名': raw_title, '目录名': score.parent.name, '速度': sc.bpm, '每小节拍': sc.beats, '每拍格': sc.per_bar // sc.beats, '小节秒': sc.bar, '开头空': sc.t0,
            **{k: d[k] for k in ('拍号', '拍号分母', '分母') if d.get(k) is not None},
            '层': layers, '段': secs, '和弦条': chords,
            '循环': {'小节': int(loop.get('小节', 0)), '用': {k: v for k, v in loop.get('用', {}).items() if v is not None}},
            '对点': marks, '留言': notes, '画面': d.get('画面'),
            '点缀': {'下': len(d.get('点缀', [])), '乐器': list(dict.fromkeys(a.get('乐器') for a in d.get('点缀', []))),
                   '响': float(mix.get('点缀', B.DEFAULT_DB['鼓'])), '默认响': B.DEFAULT_DB['鼓']}}


def main():
    score = J.given('编曲谱（编曲.json）')
    work = Work(score)
    hist = work.out / '改动'
    score_lock = threading.Lock()

    def load():
        return json.loads(score.read_text(encoding='utf-8-sig'))

    def write_score(d):
        tmp = score.with_suffix(f'.{os.getpid()}.{threading.get_ident()}.tmp')
        try:
            tmp.write_text(json.dumps(d, ensure_ascii=False, indent=1), encoding='utf-8')
            命令.swap(tmp, score)
        except BaseException:
            tmp.unlink(missing_ok=True)
            raise
        known['谱'] = score.read_bytes()

    def keep(raw):
        """存一份，好撤销（只存音乐与混音改动）"""
        hist.mkdir(parents=True, exist_ok=True)
        (hist / f'{time.strftime("%m%d-%H%M%S")}-{time.time_ns() % 10 ** 9:09d}.json').write_bytes(raw)
        for old in sorted(hist.glob('*.json'))[:-50]:
            命令.drop(old)

    def music(raw):
        """谱里除了留言的部分；写坏了是 None"""
        try:
            d = json.loads(raw.decode('utf-8-sig')); d.pop('留言', None); return d
        except (ValueError, AttributeError):
            return None

    known = {'谱': score.read_bytes()}                                  # 窗口最后见到的谱

    def outside():
        """谱在窗口外面变了（AI 改的）：把变之前的也存进撤销，不然人点一次撤销会退到更早，AI 改的全没了"""
        raw = score.read_bytes()
        if raw == known['谱']:
            return
        now, was = music(raw), music(known['谱'])
        if now is None:                                                  # 正写到一半或写坏了：等它好了再算
            return
        if was is not None and now != was:
            keep(known['谱'])
        with 留言.hold(score):
            留言.sync(score)                                             # 整份重写盖掉了人留的话：放回去
        known['谱'] = score.read_bytes()

    def save(d):
        """先把改之前的那份存起来，好撤销"""
        outside(); keep(score.read_bytes())
        write_score(d)

    def edit_notes(mutator):
        """只改留言并直接写回，不进撤销栈；写前重读最新谱面避免覆盖并发修改。mutator 返回 False（不用改）或删掉的那几条"""
        with score_lock, 留言.hold(score):
            for attempt in range(3):
                st0 = score.stat()
                d = load()
                gone = mutator(d)
                if gone is False:
                    return
                if attempt < 2:
                    st1 = score.stat()
                    if (st1.st_mtime_ns, st1.st_size) != (st0.st_mtime_ns, st0.st_size):
                        continue
                write_score(d)
                if 留言.sync(score, gone):
                    known['谱'] = score.read_bytes()
                return

    checked = {'版': None, '错': ''}

    def wrong(ver):
        """谱现在有没有错，哪个字段：和命令行"查"同一套话。谱没变就不重查"""
        if checked['版'] != ver:
            try:
                d, bad = 查谱.read(score)
                bad = bad or [x for x in 查谱.check(d, Y.INST, B.Q, score.parent, 5 if d.get('段落') else 1) if x['级'] == '错']
                checked.update(版=ver, 错=(查谱.line(bad[0]).split('  ', 1)[1] + (f'（共 {len(bad)} 处）' if len(bad) > 1 else '')) if bad else '')
            except Exception as e:                                        # 正好写到一半：下次再查
                return f'谱读不了：{e}'
        return checked['错']

    def state(body, q):
        try:
            v, bad_ = view(score), ''
        except (SystemExit, Exception) as e:
            v, bad_ = None, str(e)
        got = work.out / '结果.json'
        res = json.loads(got.read_text(encoding='utf-8')) if got.exists() else None
        if res is not None:
            raw_ting = res.get('听') or {}
            live_ting = {k: v for k, v in raw_ting.items() if (work.out / v).is_file()}
            res['听'] = live_ting
            if live_ting and not res.get('声部'):
                res['声部'] = [{'名': k, '层': k.split('·', 1)[0], '乐器': k.split('·', 1)[1] if '·' in k else None, '送': 0.0, '有': True} for k in live_ting]
            elif res.get('声部'):
                res['声部'] = [p for p in res['声部'] if p['名'] in live_ting]
            res['缺分轨'] = not bool(live_ting)
            steps = res.get('步') or {}
            master_rel = next((steps.get(k) for k in ('5', '4', '3', '2') if isinstance(steps.get(k), str)), None)
            if master_rel and (work.out / master_rel).is_file():
                try:
                    import soundfile as _sf
                    res['成品秒'] = round(float(_sf.info(str(work.out / master_rel)).duration), 2)
                except Exception:
                    pass
        return {'谱': v, '结果': res, '音色库': instrument_catalog(), **status(body, q), **({'错': bad_} if bad_ else {})}

    def status(body, q):
        stamp = lambda p: p.stat().st_mtime_ns if p.exists() else 0
        ver = stamp(score)
        return {'谱版': ver, '谱错': wrong(ver), '出版': stamp(work.out / '结果.json'), '正在': work.busy, '错': work.err, '记录': work.log, '进度': work.progress}

    def toggle(body, q):
        """点一格：这段开着这层就关掉；关着就开，用这层离得最近的那段用的型（都没用过就用循环里的）"""
        x = json.loads(body); k = x['层']
        with score_lock:
            d = load()
            if x.get('段') is None:                                      # 还没排段落：开关的是循环
                use = d.setdefault('循环', {}).setdefault('用', {})
                if use.get(k) is not None:
                    use.pop(k)
                else:
                    use[k] = first_pattern(d, k)
            else:
                secs = d['段落']; i = int(x['段']); use = secs[i].setdefault('用', {})
                if use.get(k) is not None:
                    use.pop(k)
                else:
                    near = sorted((abs(j - i), s['用'][k]) for j, s in enumerate(secs) if s.get('用', {}).get(k) is not None)
                    pid = near[0][1] if near else d.get('循环', {}).get('用', {}).get(k) or first_pattern(d, k)
                    use[k] = str(pid).split('@')[0]                       # 别段的"从第几小节接着铺"搬到这段不对，从头铺
            save(d)
        return {'好': True}

    def first_pattern(d, k):
        L = next(L for L in d['层'] if L['名'] == k)
        for key in ('型', '音', '和弦'):
            if L.get(key):
                return next(iter(L[key]))
        raise SystemExit(f'层"{k}"一个型也没写')

    def mix(body, q):
        x = json.loads(body)
        with score_lock:
            d = load()
            m = d.setdefault('混音', {})
            if isinstance(x.get('混音'), dict):
                for k, v in x['混音'].items():
                    m[k] = round(float(v), 1)
            else:
                m[x['层']] = round(float(x['响']), 1)
            save(d)
        return {'好': True}

    def note(body, q):
        """留言给 AI：在哪（小节.拍）、可选到哪（区间留言）、哪层（可不写）、说什么。AI 改完会删掉"""
        x = json.loads(body)
        words = str(x.get('话', '')).strip()[:500]
        if not words:
            raise SystemExit('留言是空的')
        item = {'在': x['在'], **({'到': x['到']} if x.get('到') else {}), **({'层': x['层']} if x.get('层') else {}), '话': words, '时': time.strftime('%m-%d %H:%M')}
        def add(d):
            d.setdefault('留言', []).append(item)
            return []
        edit_notes(add)
        return {'好': True}

    def unnote(body, q):
        x = json.loads(body); i = int(x['第'])
        def remove(d):
            notes = d.get('留言', [])
            if '话' in x and not (0 <= i < len(notes) and notes[i].get('话') == x['话'] and notes[i].get('在') == x['在']):
                i_ = next((j for j, n in enumerate(notes) if n.get('话') == x['话'] and n.get('在') == x['在']), -1)      # 点之前 AI 删过别的，位置挪了
            else:
                i_ = i
            if not (0 <= i_ < len(notes)):
                return False
            gone = [notes.pop(i_)]
            if not notes:
                d.pop('留言', None)
            return gone
        edit_notes(remove)
        return {'好': True}

    def undo(body, q):
        with score_lock:
            outside()
            old = sorted(hist.glob('*.json')) if hist.exists() else []
            if not old:
                return {'好': False, '说': '没有可以撤销的'}
            snap = old[-1]
            raw = snap.read_bytes()
            try:
                prev = json.loads(raw.decode('utf-8-sig'))
                cur = load()
                if cur.get('留言'):
                    prev['留言'] = cur['留言']
                else:
                    prev.pop('留言', None)
                write_score(prev)
            except (UnicodeDecodeError, ValueError, OSError):
                tmp = score.with_suffix(f'.{os.getpid()}.{threading.get_ident()}.tmp')
                try:
                    tmp.write_bytes(raw)
                    命令.swap(tmp, score)
                    known['谱'] = raw
                except BaseException:
                    tmp.unlink(missing_ok=True)
                    raise
            snap.unlink()
        return {'好': True}

    def listen(body, q):
        """单听：挑几个（层或层里的乐器）加起来，带混响，峰值拉到 0.9。同一组挑法、同一次出声只算一次"""
        import hashlib
        import numpy as np, soundfile as sf
        pick = list(dict.fromkeys(json.loads(body)['选']))
        res = json.loads((work.out / '结果.json').read_text(encoding='utf-8'))
        meta = {p['名']: p for p in res.get('声部', [])}
        pick = [k for k in pick if k in meta]
        if not pick:
            raise SystemExit('没挑要听的')
        d = work.out / '听' / '挑'; d.mkdir(parents=True, exist_ok=True)
        f = d / (hashlib.sha1(('|'.join(sorted(pick)) + str(res['做于'])).encode()).hexdigest()[:16] + '.wav')
        if not f.exists():
            dry = send = None
            for k in pick:
                x, _ = sf.read(work.out / res['听'][k], dtype='float32')
                dry = x.copy() if dry is None else dry + x
                send = x * meta[k]['送'] if send is None else send + x * meta[k]['送']
            sc = B.Score(score)
            y = dry + B.hall(sc, send.astype(np.float64))
            pk = float(np.abs(y).max())
            tmp = f.with_suffix('.tmp')
            sf.write(tmp, (y / pk * .9 if pk > 0 else y).astype(np.float32), Y.SR, subtype='PCM_16', format='WAV'); 命令.swap(tmp, f)
            for old in sorted(d.glob('*.wav'), key=lambda p: p.stat().st_mtime)[:-12]:
                命令.drop(old)
        return {'路径': f'听/挑/{f.name}'}

    def again(body, q):
        work.poke()
        return {'好': True}

    def cancel(body, q):
        was_busy = work.cancel()
        return {'好': True, '已取消': was_busy}

    def tempo(body, q):
        x = json.loads(body)
        bpm = round(float(x['速度']), 1)
        if not (20.0 <= bpm <= 320.0):
            raise SystemExit('速度要在 20 到 320 BPM 之间')
        with score_lock:
            d = load()
            d['速度'] = bpm
            save(d)
        return {'好': True, '速度': bpm}

    def instrument(body, q):
        x = json.loads(body)
        layer_name = str(x.get('层', ''))
        inst_name = str(x.get('乐器', ''))
        lane = x.get('道')
        if inst_name not in Y.INST:
            raise SystemExit(f'没有音色"{inst_name}"')
        inst_kind = Y.INST[inst_name][0]
        with score_lock:
            d = load()
            L = next((item for item in d.get('层', []) if item.get('名') == layer_name), None)
            if L is None:
                raise SystemExit(f'找不到层"{layer_name}"')
            cur_ins = L.get('乐器')
            if isinstance(cur_ins, dict):
                if not lane or lane not in cur_ins:
                    raise SystemExit(f'层"{layer_name}"是鼓层，需要指定有效的道名')
                if inst_kind != '鼓':
                    raise SystemExit(f'鼓道"{lane}"只能换用鼓类音色')
                cur_ins[lane] = inst_name
            else:
                cur_kind = Y.INST.get(cur_ins, (None,))[0]
                if cur_kind and inst_kind != cur_kind:
                    raise SystemExit(f'层"{layer_name}"是「{cur_kind}」层，不能换为「{inst_kind}」音色"{inst_name}"')
                L['乐器'] = inst_name
            save(d)
        return {'好': True, '层': layer_name, '道': lane, '乐器': inst_name}

    def send_jsoncut(body, q):
        with score_lock:
            return send_to_jsoncut(score, work.out)

    res = work.out / '结果.json'
    work.out.mkdir(exist_ok=True)
    with 留言.hold(score):
        if 留言.sync(score): known['谱'] = score.read_bytes()
    try:
        fresh = res.stat().st_mtime_ns >= score.stat().st_mtime_ns and not json.loads(res.read_text(encoding='utf-8')).get('旧')
    except (OSError, ValueError):
        fresh = False
    if not fresh:
        work.poke()
    def changed():
        try:
            with score_lock: outside()
        except OSError:
            pass
    threading.Thread(target=work.watch, args=(changed,), daemon=True).start()
    base, st = J.serve({'GET /state': state, 'GET /status': status, 'PUT /toggle': toggle, 'PUT /mix': mix, 'PUT /tempo': tempo,
                        'PUT /instrument': instrument, 'POST /send_jsoncut': send_jsoncut, 'POST /note': note,
                        'PUT /unnote': unnote, 'POST /undo': undo, 'POST /again': again, 'POST /cancel': cancel, 'POST /listen': listen},
                       {'/出/': work.out.resolve(), '/画/': score.parent.resolve(), '/共用/': (HERE.parent / '听音/页面').resolve(), '/': (HERE / '页面').resolve()},
                       bus=sse_bus)
    J.stay_open(f'{base}/编曲.html?k={J.KEY}', st)


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    main()
