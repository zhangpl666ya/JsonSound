"""听音的页面，和改片共用的本机小服务：只听 127.0.0.1，要带钥匙才答应；窗口关了几秒后自己退出。
    界面.py 歌 或 歌.谱.json    打印网址；窗口由 ../程序/听音.exe 开
"""
import atexit, hashlib, json, os, queue, secrets, shutil, subprocess, sys, tempfile, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, quote, unquote, urlsplit

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import 听音 as ting

TYPES = {'.html': 'text/html; charset=utf-8', '.js': 'text/javascript; charset=utf-8', '.css': 'text/css; charset=utf-8', '.mp4': 'video/mp4', '.png': 'image/png',
         '.jpg': 'image/jpeg', '.wav': 'audio/wav', '.flac': 'audio/flac', '.ttf': 'font/ttf', '.otf': 'font/otf'}
CSP = "default-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; font-src 'self'; object-src 'none'; base-uri 'none'"
KEY = secrets.token_urlsafe(16)
HEARD = ting._data_root() / '听过'   # 听过的歌，再开不用重听；删了也没事，会重新听


class Once:
    """要算一会儿的东西：第一个来要的人算，别人等着，算完大家用同一份"""
    def __init__(self, make):
        self.make, self.lock, self.got = make, threading.Lock(), None

    def __call__(self):
        with self.lock:
            if self.got is None:
                self.got = self.make()
            return self.got

    def forget(self):
        """上次没成，忘掉，下次来要就重新算"""
        with self.lock:
            self.got = None


def song_wav(src, start=0, length=None):
    """和"听音"用同一种解法解出来的声音，时间才对得上；放临时文件里，退出时删掉"""
    out = Path(tempfile.mkdtemp(prefix='tingyin-')) / 'song.wav'
    atexit.register(shutil.rmtree, out.parent, ignore_errors=True)
    cut = f',atrim=start={start}:duration={length},asetpts=PTS-STARTPTS' if length else ''
    r = subprocess.run([ting.FFMPEG, '-v', 'error', '-nostdin', '-i', str(src), '-vn', '-af', f'aresample=48000:async=1:first_pts=0{cut}', '-ac', '2', '-c:a', 'pcm_s16le', str(out)], capture_output=True)
    if r.returncode:
        ting.die(r.stderr.decode('utf-8', 'replace')[-300:])
    return out


class SseBus:
    """线程安全的轻量 SSE 事件总线：支持即时推送与最新快照补发。"""
    def __init__(self):
        self._lock = threading.Lock()
        self._subs = set()
        self._latest = None

    def subscribe(self):
        q = queue.Queue(maxsize=64)
        with self._lock:
            self._subs.add(q)
        return q

    def unsubscribe(self, q):
        with self._lock:
            self._subs.discard(q)

    @property
    def latest(self):
        with self._lock:
            return self._latest

    def publish(self, event, data):
        payload = (str(event), json.dumps(data, ensure_ascii=False))
        with self._lock:
            self._latest = payload
            subs = list(self._subs)
        for q in subs:
            try:
                q.put_nowait(payload)
            except queue.Full:
                try:
                    q.get_nowait()
                except queue.Empty:
                    pass
                try:
                    q.put_nowait(payload)
                except queue.Full:
                    pass


class Steps:
    """分析走到哪一步。只记真的在做的步骤，一有变化就把整张表推给页面（后开的页面也能立刻拿到最新的一张）。
    每步的 态：等 / 正在 / 好 / 跳过 / 错；说：为什么跳过或没成；起：这步开始的时刻（毫秒）；底：没有它整页都看不了"""
    def __init__(self, bus, song, base, more):
        self.bus, self.song, self.lock = bus, song, threading.Lock()
        self.rows = [{'名': n, '态': '等', '底': n in base} for n in (*base, *more)]
        self._tell()

    def _tell(self):
        self.bus.publish('steps', {'歌': self.song, '步': [dict(r) for r in self.rows]})

    def set(self, name, how, why=''):
        with self.lock:
            r = next(r for r in self.rows if r['名'] == name)
            r.pop('说', None); r.pop('起', None)
            r['态'] = how
            if why:
                r['说'] = str(why)[:300]
            if how == '正在':
                r['起'] = int(time.time() * 1000)
            self._tell()

    def begin(self, name):
        """开始这一步；正在做的上一步就是做完了"""
        for r in list(self.rows):
            if r['态'] == '正在':
                self.set(r['名'], '好')
        self.set(name, '正在')

    def how(self, name):
        return next(r['态'] for r in self.rows if r['名'] == name)

    def of(self, how):
        return [r['名'] for r in self.rows if r['态'] == how]


def serve(routes, folders, watch=None, stay=8, bus=None):
    """routes：{'GET /x': f(请求体, 参数) → Path | (类型, bytes) | 能变 json 的}；folders：{'/前缀/': 文件夹}，能直接取的文件；watch：它变了就告诉页面"""
    state = {'open': 0, 'left': time.time() + float(os.environ.get('JSONSOUND_WAIT') or 60)}      # 多久没人开就退；AI 把网址转给人时放长

    class H(BaseHTTPRequestHandler):
        protocol_version = 'HTTP/1.1'

        def log_message(self, *a): pass

        def reply(self, code, kind='text/plain; charset=utf-8', data=b'', extra=()):
            self.send_response(code)
            for k, v in [('content-type', kind), ('content-length', str(len(data))), ('cache-control', 'no-cache'), ('content-security-policy', CSP), *extra]:
                self.send_header(k, v)
            self.end_headers()
            self.wfile.write(data)

        def file(self, p):
            size, kind = p.stat().st_size, TYPES.get(p.suffix.lower(), 'application/octet-stream')
            want = self.headers.get('range', '')
            if not want.startswith('bytes='):
                a, b, code, extra = 0, size - 1, 200, [('accept-ranges', 'bytes')]
            else:
                ra, rb = (want[6:].split('-') + [''])[:2]
                a = int(ra) if ra else max(0, size - int(rb or 0))
                b = min(int(rb), size - 1) if rb and want[6] != '-' else size - 1
                code, extra = 206, [('accept-ranges', 'bytes'), ('content-range', f'bytes {a}-{b}/{size}')]
            length = max(0, b - a + 1)
            cache = 'private, max-age=3600' if kind.startswith(('audio/', 'video/')) else 'no-cache'
            self.send_response(code)
            for k, v in [('content-type', kind), ('content-length', str(length)), ('cache-control', cache), ('content-security-policy', CSP), *extra]:
                self.send_header(k, v)
            self.end_headers()
            with open(p, 'rb') as f:
                f.seek(a)
                rem = length
                while rem > 0:
                    chunk = f.read(min(262144, rem))
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    rem -= len(chunk)

        def alive(self):
            self.send_response(200)
            self.send_header('content-type', 'text/event-stream')
            self.send_header('cache-control', 'no-cache')
            self.end_headers()
            state['open'] += 1
            if bus is not None:
                q = bus.subscribe()
                try:
                    snap = bus.latest
                    if snap is not None:
                        ev, js = snap
                        self.wfile.write(f'event: {ev}\ndata: {js}\n\n'.encode('utf-8'))
                        self.wfile.flush()
                    while True:
                        try:
                            ev, js = q.get(timeout=1.0)
                            self.wfile.write(f'event: {ev}\ndata: {js}\n\n'.encode('utf-8'))
                        except queue.Empty:
                            self.wfile.write(b':\n\n')
                        self.wfile.flush()
                except OSError:
                    pass
                finally:
                    bus.unsubscribe(q)
                    state['open'] -= 1
                    state['left'] = time.time() + stay
                    self.close_connection = True
                return
            stamp = lambda: watch.stat().st_mtime_ns if watch and watch.exists() else 0
            seen = stamp()
            try:
                while True:
                    now = stamp()
                    self.wfile.write(b'data: changed\n\n' if now != seen else b':\n\n')
                    seen = now
                    self.wfile.flush()
                    time.sleep(1)
            except OSError:
                pass
            finally:
                state['open'] -= 1
                state['left'] = time.time() + stay
                self.close_connection = True

        def go(self):
            u = urlsplit(self.path)
            path, q = unquote(u.path), {k: v[0] for k, v in parse_qs(u.query).items()}
            body = self.rfile.read(int(self.headers.get('content-length') or 0))
            try:
                f = routes.get(f'{self.command} {path}')
                if f or path == '/alive':
                    if not secrets.compare_digest(q.get('k', '').encode(), KEY.encode()):
                        return self.reply(403)
                    if path == '/alive':
                        return self.alive()
                    got = f(body, q)
                    if isinstance(got, Path):
                        return self.file(got)
                    if isinstance(got, tuple):
                        return self.reply(200, *got)
                    return self.reply(200, 'application/json; charset=utf-8', json.dumps(got, ensure_ascii=False).encode())
                for head, folder in folders.items():
                    p = (folder / path[len(head):]).resolve()
                    if self.command == 'GET' and path.startswith(head) and p.is_relative_to(folder) and p.is_file() and p.suffix.lower() in TYPES:
                        return self.file(p)
                self.reply(404)
            except (ConnectionError, TimeoutError):
                pass
            except (Exception, SystemExit) as e:
                print(type(e).__name__, getattr(e, 'msg', e))
                self.reply(getattr(e, 'code', 0) if getattr(e, 'code', 0) in (400, 409) else 500, data=str(getattr(e, 'msg', e)).encode())

        do_GET = do_POST = do_PUT = go

    s = ThreadingHTTPServer(('127.0.0.1', 0), H)
    s.daemon_threads = True
    s.handle_error = lambda *a: None if isinstance(sys.exc_info()[1], ConnectionError) else ThreadingHTTPServer.handle_error(s, *a)   # 窗口关了，连接断掉很正常
    threading.Thread(target=s.serve_forever, daemon=True).start()
    return f'http://127.0.0.1:{s.server_address[1]}', state


def edge():
    return next(str(p) for p in (Path(os.environ.get(k, '')) / 'Microsoft/Edge/Application/msedge.exe' for k in ('ProgramFiles(x86)', 'ProgramFiles', 'LOCALAPPDATA')) if p.exists())


def stay_open(url, state):
    """告诉 exe 网址，等到窗口关掉"""
    print(url, flush=True)
    while state['open'] or time.time() < state['left']:
        time.sleep(1)


def given(what):
    if len(sys.argv) != 2 or not Path(sys.argv[1]).is_file():
        ting.die(f'要给一个{what}。平时从 ../程序 里的 exe 打开')
    return Path(sys.argv[1]).resolve()


def _load_saved_sheet(arg_path, song_path):
    """读取传入或同目录下的 歌.谱.json（如存在且指向同一首歌），用于即时展示已算好的歌词/风格/情绪/编曲表。"""
    candidates = []
    if arg_path.suffix.lower() == '.json':
        candidates.append(arg_path)
    sibling = song_path.with_name(f'{song_path.stem}.谱.json')
    if sibling.is_file() and sibling not in candidates:
        candidates.append(sibling)
    for cand in candidates:
        try:
            data = ting.load(cand)
            if isinstance(data, dict) and data.get('小节'):
                return data
        except (OSError, ValueError, SystemExit):
            pass
    return None


def main():
    arg_src = given('歌')
    if arg_src.suffix.lower() == '.json':
        loaded = ting.load(arg_src)
        raw_song = Path(loaded['歌'])
        src = (raw_song if raw_song.is_absolute() else (arg_src.parent / raw_song)).resolve()
    else:
        src = arg_src
    saved_sheet = _load_saved_sheet(arg_src, src)

    song_id = hashlib.sha256(src.read_bytes()).hexdigest()[:24]

    def cached_wav():
        d = HEARD / 'wav'
        f = d / f'{song_id}.wav'
        if f.is_file() and f.stat().st_size > 1024:
            try:
                os.utime(f)
            except OSError:
                pass
            return f
        d.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(f'.{os.getpid()}.wav')
        r = subprocess.run([ting.FFMPEG, '-v', 'error', '-nostdin', '-y', '-i', str(src), '-vn', '-af', 'aresample=48000:async=1:first_pts=0', '-ac', '2', '-c:a', 'pcm_s16le', str(tmp)], capture_output=True)
        if r.returncode:
            tmp.unlink(missing_ok=True)
            ting.die(r.stderr.decode('utf-8', 'replace')[-300:])
        os.replace(tmp, f)
        for old in sorted((p for p in d.glob('*.wav') if p.is_file()), key=lambda p: -p.stat().st_mtime)[12:]:
            old.unlink(missing_ok=True)
        return f

    def analyse():
        # 按歌的内容认，改名、挪地方都认得；用稳定版本号，不再每次哈希 77 MB 模型文件
        kept = HEARD / f'{song_id}-v2'
        try:
            head, _, data = kept.read_bytes().partition(b'\n')
            sheet = json.loads(head)
            os.utime(kept)
        except (OSError, ValueError):
            sheet, data = listen()
            HEARD.mkdir(parents=True, exist_ok=True)
            tmp = kept.with_suffix(f'.{os.getpid()}')
            tmp.write_bytes(json.dumps(sheet, ensure_ascii=False).encode() + b'\n' + data); os.replace(tmp, kept)
            for old in sorted((p for p in HEARD.iterdir() if p.is_file()), key=lambda p: -p.stat().st_mtime)[200:]:   # 只留最近 200 首，一首约 2 MB
                old.unlink(missing_ok=True)
        return {**sheet, '名': src.stem, '歌': str(src), '认': song_id}, data

    def listen():
        sheet, unit, (B, freq, ts), net = ting.hear(src, say=steps.begin)
        import numpy as np
        D = 10 * np.log10(B + 1e-9)
        top = np.percentile(D, 99.7)
        picture = np.clip((D - top + 60) / 60 * 255, 0, 255).astype(np.uint8)
        loud = np.sqrt(B.sum(0))
        sheet['重点'] = ting.lead(sheet['小节'], [{'名': '整首', '文件': str(src), '属于': None}], [])
        sheet.update(图=list(picture.shape), 图每秒=ting.SR / 256, 分每秒=50, 分长=int(net['分'].shape[1]), 听到拍=len(net['拍']), 听到重拍=len(net['重拍']),
                     响=np.round(np.minimum(loud / np.percentile(loud, 99.8), 1)[::4], 3).tolist(), 响每秒=ting.SR / 1024)
        return sheet, picture.T.tobytes() + (np.clip(net['分'], 0, 1) * 255).round().astype(np.uint8).tobytes()
    def mark(body, q):
        f, _ = ting.marks(src)
        got = sorted([round(float(a), 3), z if z is None else round(float(z), 3)] for a, z in json.loads(body))
        f.parent.mkdir(parents=True, exist_ok=True)
        tmp = f.with_suffix(f'.{os.getpid()}')
        tmp.write_text(json.dumps({'歌': src.name, '高潮': got}, ensure_ascii=False), encoding='utf-8'); os.replace(tmp, f)
        return got
    def split(make):
        got = ting.layers(src, make)
        if make and isinstance(got, dict):
            print('拆层：' + got['错'])
        return [{k: x[k] for k in ('名', '属于', '响')} for x in got] if isinstance(got, list) else got
    split_hits = {'k': None, 'v': None}
    band_cache = {'k': None, 'v': None}
    band_lock = threading.Lock()
    def get_hits():
        got = ting.layers(src, False)
        if not isinstance(got, list) or not got:
            return heard()[0].get('重点', [])
        key_id = tuple((x['名'], x['文件']) for x in got)
        if split_hits['k'] == key_id:
            return split_hits['v']
        sig = hashlib.sha256('|'.join(f'{a}:{b}' for a, b in key_id).encode()).hexdigest()[:12]
        cache_dir = HEARD / 'hits'
        cache_file = cache_dir / f'{song_id}-{sig}.json'
        try:
            res = json.loads(cache_file.read_text(encoding='utf-8'))
            os.utime(cache_file)
        except (OSError, ValueError):
            bars = heard()[0]['小节']
            res = ting.lead(bars, got, ting.by_layer(bars, got))
            cache_dir.mkdir(parents=True, exist_ok=True)
            tmp = cache_file.with_suffix(f'.{os.getpid()}')
            tmp.write_text(json.dumps(res, ensure_ascii=False), encoding='utf-8'); os.replace(tmp, cache_file)
            for old in sorted(cache_dir.glob('*.json'), key=lambda p: -p.stat().st_mtime)[100:]:
                old.unlink(missing_ok=True)
        split_hits['k'], split_hits['v'] = key_id, res
        return res
    def get_parts():
        if saved_sheet and (saved_sheet.get('风格') or saved_sheet.get('情绪') or any('段' in b for b in saved_sheet.get('小节', []))):
            sec_list = []
            bars_s = saved_sheet.get('小节', [])
            for idx, b in enumerate(bars_s):
                if b.get('段'):
                    if sec_list:
                        sec_list[-1]['止'] = b['起']
                    sec_list.append({'名': b['段'], '起': b['起'], '止': bars_s[-1]['止']})
            if sec_list:
                sec_list[-1]['止'] = bars_s[-1]['止']
            return {
                '段': sec_list,
                '风格': saved_sheet.get('风格', []),
                **({'情绪': saved_sheet['情绪']} if '情绪' in saved_sheet else {}),
                **({'跳过': True, '原因': saved_sheet.get('段落模型跳过', '')} if saved_sheet.get('商业安全') else {}),
            }
        return ting.sections(src)
    def get_lyrics():
        if saved_sheet and isinstance(saved_sheet.get('歌词'), list):
            return {'歌词': saved_sheet['歌词'], '来源': '谱'}
        words = ting.lyrics(src)
        if isinstance(words, dict) and '句' in words:
            bars = heard()[0]['小节']
            items = [{'位置': ting.where(bars, a), '秒': a, '止': b, '词': t} for a, b, t in words['句']]
            return {'歌词': items, '语言': words.get('语言', '')}
        return {'歌词': [], '错': words.get('错', '') if isinstance(words, dict) else '无法识别歌词'}
    def get_arrangement():
        if saved_sheet and isinstance(saved_sheet.get('编曲表'), dict):
            return {'编曲表': saved_sheet['编曲表']}
        got = ting.layers(src, False)
        if not isinstance(got, list) or not got:
            return {'编曲表': None}
        key_id = tuple((x['名'], x['文件']) for x in got)
        with band_lock:
            if band_cache['k'] == key_id:
                return {'编曲表': band_cache['v']}
            sig = hashlib.sha256('|'.join(f'{a}:{b}' for a, b in key_id).encode()).hexdigest()[:12]
            cache_dir = HEARD / 'band'
            cache_file = cache_dir / f'{song_id}-{sig}.json'
            try:
                res = json.loads(cache_file.read_text(encoding='utf-8'))
                os.utime(cache_file)
            except (OSError, ValueError):
                bars_copy = json.loads(json.dumps(heard()[0]['小节'], ensure_ascii=False))
                ting.by_layer(bars_copy, got)
                rows, table = ting.band_map(bars_copy, got, heard()[0]['每小节拍'])
                sec_info = parts()
                if isinstance(sec_info, dict) and sec_info.get('段'):
                    near = lambda t: min(bars_copy, key=lambda b: abs(b['起'] - t))['号']
                    for p in sec_info['段']:
                        bars_copy[near(p['起']) - 1]['段'] = p['名']
                res = {'行': rows, '每小节': table, '段': ting.sections_of(bars_copy, table)}
                if isinstance(sec_info, dict) and sec_info.get('错'):
                    return {'编曲表': res}   # 段落这次没认出来：先给看，不存，重试成了再带上段名
                cache_dir.mkdir(parents=True, exist_ok=True)
                tmp = cache_file.with_suffix(f'.{os.getpid()}')
                tmp.write_text(json.dumps(res, ensure_ascii=False), encoding='utf-8'); os.replace(tmp, cache_file)
                for old in sorted(cache_dir.glob('*.json'), key=lambda p: -p.stat().st_mtime)[100:]:
                    old.unlink(missing_ok=True)
            band_cache['k'], band_cache['v'] = key_id, res
            return {'编曲表': res}
    def make_template(body, q):
        sheet_now = json.loads(json.dumps(heard()[0], ensure_ascii=False))
        marks_list = ting.marks(src)[1]
        bars_copy = sheet_now.get('小节') or []
        if bars_copy and marks_list:
            unit = float(bars_copy[0]['止'] - bars_copy[0]['起'])
            near = lambda t: min(bars_copy, key=lambda b: abs(b['起'] - t))['号']
            for t, z in marks_list:
                i = near(t)
                j = near(z) - 1 if z is not None and z < bars_copy[-1]['止'] - .5 * unit else bars_copy[-1]['号'] if z is not None else None
                for b in bars_copy[i - 1:j or i]:
                    b['高潮'] = True
        p_data = parts()   # 还在认就等它，不另跑一遍模型
        req = {}
        if body:
            try:
                req = json.loads(body)
            except ValueError:
                req = {}
        out_dir = req.get('目录') if isinstance(req, dict) and req.get('目录') else None
        score_path, score_data = ting.generate_arrangement_template(src, sheet_now, parts_data=p_data, out_dir=out_dir, register=True)
        return {
            '好': True,
            '路径': str(score_path),
            '目录': score_path.parent.name,
            '速度': score_data['速度'],
            '每小节拍': score_data['每小节拍'],
            '小节数': sum(s['小节'] for s in score_data['段落']),
            '层数': len(score_data['层']),
        }
    def open_arrangement(body, q):
        req = json.loads(body) if body else {}
        target = Path(str(req.get('路径', ''))).resolve()
        if not target.is_file():
            return {'好': False, '说': f'找不到编曲文件：{target}'}
        exe = ting._repo_root() / '程序/JsonSound.exe'
        if not exe.is_file():
            return {'好': False, '说': f'未找到 JsonSound.exe，请手动打开：{target}'}
        flags = getattr(subprocess, 'DETACHED_PROCESS', 0) | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)
        subprocess.Popen([str(exe), str(target)], creationflags=flags)
        return {'好': True, '路径': str(target)}
    def state_payload(body, q):
        base_sheet = heard()[0]
        extra = {}
        if saved_sheet:
            for k in ('歌词', '风格', '情绪', '编曲表'):
                if k in saved_sheet:
                    extra[k] = saved_sheet[k]
        return {**base_sheet, **extra, '高潮': ting.marks(src)[1], '商业安全': ting.is_commercial_safe()}
    splitting = Once(lambda: split(True))   # 连按两下也只拆一次
    heard, wav, parts = Once(analyse), Once(cached_wav), Once(get_parts)
    lyrics_once = Once(get_lyrics)
    PARTS, WORDS = '认段落和风格', '认歌词'
    bus = SseBus()
    steps = Steps(bus, src.stem, ting.HEAR_STEPS, (PARTS, WORDS))
    walking = threading.Lock()

    def split_now(body, q):
        got = splitting()
        if isinstance(got, dict):
            splitting.forget()   # 没拆成的不留着，再点就真的再拆一次
        return got

    def extra(name, job):
        """段落、歌词：没成也不耽误别的。模型没装、没显卡是这台电脑做不了，算跳过；别的才算没成"""
        steps.begin(name)
        try:
            got = job()
            why = got.get('错') or ''
            skipped = got.get('原因', '商业安全模式') if got.get('跳过') else ''
        except (Exception, SystemExit) as e:
            why, skipped = str(getattr(e, 'msg', e)) or type(e).__name__, ''
        if why and not ting._env_python('听段').is_file():
            why, skipped = '', '这台电脑没装这个模型（环境/听段）'
        elif '英伟达' in why:
            why, skipped = '', why
        steps.set(name, '错' if why else '跳过' if skipped else '好', why or skipped)

    def walk():
        with walking:
            if any(steps.how(n) != '好' for n in ting.HEAR_STEPS):
                try:
                    heard()
                except (Exception, SystemExit) as e:
                    now = (steps.of('正在') or steps.of('等'))[0]
                    print(f'{now}：{getattr(e, "msg", e)}')
                    return steps.set(now, '错', getattr(e, 'msg', None) or e)
                for n in ting.HEAR_STEPS:   # 听过的歌直接读记录，不会一步步报
                    if steps.how(n) != '好':
                        steps.set(n, '好')
                time.sleep(1.5)   # 先让首屏与音频播放完全稳定，再在后台低优先级跑段落模型
            for name, job in ((PARTS, parts), (WORDS, lyrics_once)):
                if steps.how(name) == '等':
                    extra(name, job)

    def retry(body, q):
        """没成的那几步重来一遍"""
        bad = steps.of('错')
        for n in bad:
            if n in (PARTS, WORDS):
                (parts if n == PARTS else lyrics_once).forget()
            steps.set(n, '等')
        if bad:
            threading.Thread(target=walk, daemon=True).start()
        return {'重来': bad}

    threading.Thread(target=walk, daemon=True).start()

    def ready_wav():
        try:
            wav()
        except (Exception, SystemExit) as e:
            print(f'解声音：{getattr(e, "msg", e)}')
    threading.Thread(target=ready_wav, daemon=True).start()
    base, state = serve({'GET /state': state_payload, 'PUT /marks': mark, 'GET /sections': lambda b, q: parts(),
                         'GET /lyrics': lambda b, q: lyrics_once(), 'GET /arrangement': lambda b, q: get_arrangement(),
                         'POST /template': make_template, 'POST /open_arrangement': open_arrangement,
                         'GET /data': lambda b, q: ('application/octet-stream', heard()[1]), 'GET /song': lambda b, q: wav(),
                         'GET /layers': lambda b, q: split(False), 'POST /layers': split_now, 'POST /retry': retry, 'GET /layer': lambda b, q: Path(ting.layers(src)[int(q['n'])]['文件']),
                         'GET /hits': lambda b, q: get_hits()}, {'/': HERE / '页面'}, bus=bus)
    stay_open(f'{base}/听音.html?k={KEY}', state)


if __name__ == '__main__':
    main()
