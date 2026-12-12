"""听音的页面，和改片共用的本机小服务：只听 127.0.0.1，要带钥匙才答应；窗口关了几秒后自己退出。
    界面.py 歌 或 歌.谱.json    打印网址；窗口由 ../程序/听音.exe 开
"""
import atexit, hashlib, json, os, secrets, shutil, subprocess, sys, tempfile, threading, time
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
HEARD = Path(os.environ['LOCALAPPDATA']) / '听音改片/听过'   # 听过的歌，再开不用重听；删了也没事，会重新听


class Once:
    """要算一会儿的东西：第一个来要的人算，别人等着，算完大家用同一份"""
    def __init__(self, make):
        self.make, self.lock, self.got = make, threading.Lock(), None

    def __call__(self):
        with self.lock:
            if self.got is None:
                self.got = self.make()
            return self.got


def song_wav(src, start=0, length=None):
    """和"听音"用同一种解法解出来的声音，时间才对得上；放临时文件里，退出时删掉"""
    out = Path(tempfile.mkdtemp(prefix='tingyin-')) / 'song.wav'
    atexit.register(shutil.rmtree, out.parent, ignore_errors=True)
    cut = f',atrim=start={start}:duration={length},asetpts=PTS-STARTPTS' if length else ''
    r = subprocess.run([ting.FFMPEG, '-v', 'error', '-nostdin', '-i', str(src), '-vn', '-af', f'aresample=48000:async=1:first_pts=0{cut}', '-ac', '2', '-c:a', 'pcm_s16le', str(out)], capture_output=True)
    if r.returncode:
        ting.die(r.stderr.decode('utf-8', 'replace')[-300:])
    return out


def serve(routes, folders, watch=None, stay=8):
    """routes：{'GET /x': f(请求体, 参数) → Path | (类型, bytes) | 能变 json 的}；folders：{'/前缀/': 文件夹}，能直接取的文件；watch：它变了就告诉页面"""
    state = {'open': 0, 'left': time.time() + 60}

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
                return self.reply(200, kind, p.read_bytes(), [('accept-ranges', 'bytes')])
            a, b = (want[6:].split('-') + [''])[:2]
            a = int(a) if a else max(0, size - int(b or 0))
            b = min(int(b), size - 1) if b and want[6] != '-' else size - 1
            with open(p, 'rb') as f:
                f.seek(a)
                self.reply(206, kind, f.read(b - a + 1), [('accept-ranges', 'bytes'), ('content-range', f'bytes {a}-{b}/{size}')])

        def alive(self):
            self.send_response(200)
            self.send_header('content-type', 'text/event-stream')
            self.end_headers()
            state['open'] += 1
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


def main():
    src = given('歌')
    if src.suffix == '.json':
        src = Path(ting.load(src)['歌'])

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
        sheet, unit, (B, freq, ts), net = ting.hear(src)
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
    splitting = Once(lambda: split(True))   # 连按两下也只拆一次
    heard, wav, parts = Once(analyse), Once(cached_wav), Once(lambda: ting.sections(src))
    threading.Thread(target=lambda: (heard(), parts()), daemon=True).start()
    threading.Thread(target=wav, daemon=True).start()
    base, state = serve({'GET /state': lambda b, q: {**heard()[0], '高潮': ting.marks(src)[1]}, 'PUT /marks': mark, 'GET /sections': lambda b, q: parts(), 'GET /data': lambda b, q: ('application/octet-stream', heard()[1]), 'GET /song': lambda b, q: wav(),
                         'GET /layers': lambda b, q: split(False), 'POST /layers': lambda b, q: splitting(), 'GET /layer': lambda b, q: Path(ting.layers(src)[int(q['n'])]['文件']),
                         'GET /hits': lambda b, q: get_hits()}, {'/': HERE / '页面'})
    stay_open(f'{base}/听音.html?k={KEY}', state)


if __name__ == '__main__':
    main()
