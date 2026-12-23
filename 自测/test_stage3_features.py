# -*- coding: utf-8 -*-
"""Silent unit tests for JsonSound Stage 3 (P2) features:
1. Commercial-safe isolation of SongFormer / MuQ-MuLan via env & config.json
2. Arrangement template generation (4/4 & 3/4, sections & force fallback) + Score validation + recent registration
3. 编曲/界面.py direct micro-editing (PUT /tempo, PUT /instrument, GET /state catalog) & undo safety
4. JsonCut bridge (find_jsoncut_exe, read_jsoncut_recent, /api/jsonsound/import, exe launch, missing fallback)
5. Relative env / ffmpeg path resolution with env overrides
"""
import importlib.util
import json
import os
import re
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parent.parent
TINGYIN_DIR = ROOT / '听音'
BIANQU_DIR = ROOT / '编曲'
FIXTURE_SCORE = Path(__file__).resolve().parent / '编曲.json'
PY_EXE = sys.executable


def _load_module(name: str, path: Path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class TestCommercialSafeAndPaths(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix='jsonsound_p2_cfg_')
        self.tmp_dir = Path(self._tmp.name)
        self.ting = _load_module('tingyin_test', TINGYIN_DIR / '听音.py')

    def tearDown(self):
        self._tmp.cleanup()

    def test_commercial_safe_switch_env_and_config(self):
        # Default (unset env and pointing to non-existent config) -> False
        missing_cfg = self.tmp_dir / 'no_config.json'
        with mock.patch.dict(os.environ, {'JSONSOUND_CONFIG': str(missing_cfg)}, clear=False):
            os.environ.pop('JSONSOUND_COMMERCIAL_SAFE', None)
            self.assertFalse(self.ting.is_commercial_safe())

        # Env var JSONSOUND_COMMERCIAL_SAFE=1 -> True
        with mock.patch.dict(os.environ, {'JSONSOUND_COMMERCIAL_SAFE': '1', 'JSONSOUND_CONFIG': str(missing_cfg)}):
            self.assertTrue(self.ting.is_commercial_safe())

        # config.json commercial_safe: true -> True
        cfg_file = self.tmp_dir / 'config.json'
        cfg_file.write_text(json.dumps({'commercial_safe': True}), encoding='utf-8')
        with mock.patch.dict(os.environ, {'JSONSOUND_CONFIG': str(cfg_file)}, clear=False):
            os.environ.pop('JSONSOUND_COMMERCIAL_SAFE', None)
            self.assertTrue(self.ting.is_commercial_safe())

            # sections() skips 听段.py subprocess completely
            dummy_audio = self.tmp_dir / 'song.mp3'
            dummy_audio.write_bytes(b'ID3_DUMMY')
            with mock.patch.object(self.ting.subprocess, 'run') as m_run:
                res = self.ting.sections(dummy_audio)
            m_run.assert_not_called()
            self.assertTrue(res.get('跳过'))
            self.assertTrue(res.get('商业安全'))
            self.assertEqual(res.get('段'), [])
            self.assertEqual(res.get('风格'), [])

        # Direct execution of 听段.py under JSONSOUND_COMMERCIAL_SAFE=1 exits 0 & skips models
        proc = subprocess.run(
            [PY_EXE, str(TINGYIN_DIR / '听段.py'), str(self.tmp_dir / 'song.mp3')],
            capture_output=True,
            text=True,
            encoding='utf-8',
            env={**os.environ, 'JSONSOUND_COMMERCIAL_SAFE': '1', 'PYTHONUTF8': '1'},
            timeout=15,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        payload = json.loads(proc.stdout.strip().splitlines()[-1])
        self.assertTrue(payload.get('跳过'))
        self.assertTrue(payload.get('商业安全'))

    def test_relative_env_and_ffmpeg_resolution_with_overrides(self):
        # Default resolves relative to repo root
        with mock.patch.dict(os.environ, {}, clear=False):
            for k in ('JSONSOUND_ROOT', 'JSONSOUND_ENV_DIR', 'JSONSOUND_FFMPEG', 'FFMPEG_PATH'):
                os.environ.pop(k, None)
            self.assertEqual(self.ting._env_dir(), ROOT / '环境')
            self.assertEqual(self.ting._env_dir().resolve(), (ROOT / '环境').resolve())
            self.assertTrue(self.ting._resolve_ffmpeg().lower().endswith('ffmpeg.exe') or 'ffmpeg' in self.ting._resolve_ffmpeg().lower())

        # Env override works cleanly
        custom_env = self.tmp_dir / 'custom_env'
        custom_ff = self.tmp_dir / 'custom_ffmpeg.exe'
        custom_ff.write_bytes(b'')
        with mock.patch.dict(os.environ, {'JSONSOUND_ENV_DIR': str(custom_env), 'JSONSOUND_FFMPEG': str(custom_ff)}):
            self.assertEqual(self.ting._env_dir(), custom_env.resolve())
            self.assertEqual(Path(self.ting._resolve_ffmpeg()), custom_ff.resolve())


class TestTemplateGeneration(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix='jsonsound_p2_tpl_')
        self.tmp_dir = Path(self._tmp.name)
        self.ting = _load_module('tingyin_tpl', TINGYIN_DIR / '听音.py')
        sys.path.insert(0, str(BIANQU_DIR))
        self.bianqu = _load_module('bianqu_tpl', BIANQU_DIR / '编曲.py')

    def tearDown(self):
        self._tmp.cleanup()

    def _make_bars(self, count: int, meter: int, bpm: float):
        bar_sec = 60.0 / bpm * meter
        bars = []
        for i in range(count):
            a = round(0.2 + i * bar_sec, 3)
            b = round(a + bar_sec, 3)
            bars.append({'号': i + 1, '起': a, '止': b, '拍': [round(a + k * bar_sec / meter, 3) for k in range(meter)], '疑': '', '拍均分': False})
        return bars

    def test_generate_template_4_4_and_3_4_and_register_recent(self):
        data_dir = self.tmp_dir / 'data'
        song = self.tmp_dir / 'demo_song.mp3'
        song.write_bytes(b'FAKE_AUDIO')

        with mock.patch.dict(os.environ, {'JSONSOUND_DATA_DIR': str(data_dir)}):
            # Case A: 4/4 with detected sections
            bars4 = self._make_bars(16, 4, 128.0)
            sheet4 = {'速度': 128.0, '每小节拍': 4, '小节': bars4, '轻重': []}
            parts4 = {
                '段': [
                    {'名': '前奏', '起': bars4[0]['起'], '止': bars4[4]['起']},
                    {'名': '主歌', '起': bars4[4]['起'], '止': bars4[8]['起']},
                    {'名': '副歌', '起': bars4[8]['起'], '止': bars4[16 - 1]['止']},
                ]
            }
            p4, d4 = self.ting.generate_arrangement_template(song, sheet4, parts_data=parts4)
            self.assertTrue(p4.is_file())
            self.assertEqual(d4['速度'], 128.0)
            self.assertEqual(d4['每小节拍'], 4)
            self.assertEqual(sum(s['小节'] for s in d4['段落']), 16)
            sc4 = self.bianqu.Score(p4)
            self.assertEqual(sc4.total_bars, 16)
            # Validate all section patterns parse cleanly through events()
            for s in sc4.sections:
                for layer_name, pid in s['用'].items():
                    L = next(item for item in sc4.layers if item['名'] == layer_name)
                    evs = self.bianqu.events(sc4, L, pid, 0, s['小节'])
                    self.assertIsInstance(evs, list)

            # Verify recent registration
            recent_file = data_dir / '编曲.最近.json'
            self.assertTrue(recent_file.is_file())
            recent = json.loads(recent_file.read_text(encoding='utf-8'))
            self.assertEqual(Path(recent[0]['路径']).resolve(), p4.resolve())

            # Case B: 3/4 waltz meter with commercial-safe fallback (no parts_data -> uses 轻重)
            bars3 = self._make_bars(12, 3, 96.0)
            bars3[5]['高潮'] = True
            sheet3 = {
                '速度': 96.0,
                '每小节拍': 3,
                '小节': bars3,
                '轻重': [
                    {'从': 1, '到': 4, '力': 3.5},
                    {'从': 5, '到': 8, '力': 7.5},
                    {'从': 9, '到': 12, '力': 4.0},
                ],
            }
            p3, d3 = self.ting.generate_arrangement_template(song, sheet3, parts_data={'跳过': True, '段': []})
            self.assertNotEqual(p3, p4)  # must not overwrite existing template
            self.assertEqual(d3['每小节拍'], 3)
            self.assertEqual(sum(s['小节'] for s in d3['段落']), 12)
            sc3 = self.bianqu.Score(p3)
            self.assertEqual(sc3.per_bar, 12)
            for s in sc3.sections:
                for layer_name, pid in s['用'].items():
                    L = next(item for item in sc3.layers if item['名'] == layer_name)
                    self.bianqu.events(sc3, L, pid, 0, s['小节'])


class TestBianquMicroEditAndJsonCutBridge(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix='jsonsound_p2_bq_')
        self.tmp_dir = Path(self._tmp.name)
        self.score_path = self.tmp_dir / '编曲.json'
        data = json.loads(FIXTURE_SCORE.read_text(encoding='utf-8'))
        data['出'] = '出'
        self.score_path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')
        self.out_dir = self.tmp_dir / '出'
        self.out_dir.mkdir(parents=True, exist_ok=True)
        (self.out_dir / '成品.wav').write_bytes(b'RIFF_DUMMY_WAV')
        self.bq_ui = _load_module('bianqu_ui_test', BIANQU_DIR / '界面.py')

    def tearDown(self):
        self._tmp.cleanup()

    def test_instrument_catalog_and_jsoncut_bridge_modes(self):
        cat = self.bq_ui.instrument_catalog()
        names = {x['名']: x['类'] for x in cat}
        self.assertEqual(names.get('钢琴'), '音')
        self.assertEqual(names.get('钢琴和弦'), '和弦')
        self.assertEqual(names.get('底鼓'), '鼓')

        data_dir = self.tmp_dir / 'jsonsound_data'
        jc_data_dir = self.tmp_dir / 'jsoncut_data'
        jc_data_dir.mkdir(parents=True, exist_ok=True)
        proj = self.tmp_dir / 'demo_project.json'
        proj.write_text('{"meta":{"title":"Demo"}}', encoding='utf-8')
        (jc_data_dir / 'recent.json').write_text(json.dumps([{'path': str(proj), 'updatedAt': 1000}]), encoding='utf-8')

        # 1. Running JsonCut server -> calls /api/jsonsound/import
        received = {}

        class MockJsonCutHandler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def do_GET(self):
                if self.path == '/api/health':
                    body = json.dumps({'ok': True, 'projectPath': str(proj)}).encode('utf-8')
                    self.send_response(200)
                    self.send_header('Content-Type', 'application/json')
                    self.send_header('Content-Length', str(len(body)))
                    self.end_headers()
                    self.wfile.write(body)
                else:
                    self.send_response(404)
                    self.end_headers()

            def do_POST(self):
                n = int(self.headers.get('Content-Length') or 0)
                received['path'] = self.path
                received['body'] = json.loads(self.rfile.read(n).decode('utf-8'))
                body = json.dumps({'ok': True, 'clipId': 'clip_jsonsound_1'}).encode('utf-8')
                self.send_response(200)
                self.send_header('Content-Type', 'application/json')
                self.send_header('Content-Length', str(len(body)))
                self.end_headers()
                self.wfile.write(body)

        srv = HTTPServer(('127.0.0.1', 0), MockJsonCutHandler)
        t = threading.Thread(target=srv.serve_forever, daemon=True)
        t.start()
        try:
            url = f'http://127.0.0.1:{srv.server_address[1]}'
            with mock.patch.dict(os.environ, {
                'JSONSOUND_DATA_DIR': str(data_dir),
                'JSONCUT_DATA_DIR': str(jc_data_dir),
                'JSONCUT_URL': url,
            }):
                res = self.bq_ui.send_to_jsoncut(self.score_path, self.out_dir)
            self.assertTrue(res['好'])
            self.assertEqual(res['方式'], 'import')
            self.assertEqual(received['path'], '/api/jsonsound/import')
            self.assertEqual(Path(received['body']['sourcePath']).resolve(), self.score_path.resolve())
            self.assertEqual(Path(received['body']['audioPath']).resolve(), (self.out_dir / '成品.wav').resolve())
        finally:
            srv.shutdown()
            srv.server_close()

        # 2. No running server, JSONCUT_EXE exists -> launches JsonCut.exe with recent project
        fake_exe = self.tmp_dir / 'JsonCut.exe'
        fake_exe.write_bytes(b'MZ')
        with mock.patch.dict(os.environ, {
            'JSONSOUND_DATA_DIR': str(data_dir),
            'JSONCUT_DATA_DIR': str(jc_data_dir),
            'JSONCUT_EXE': str(fake_exe),
            'JSONCUT_URL': 'http://127.0.0.1:1',
        }):
            with mock.patch.object(self.bq_ui.subprocess, 'Popen') as m_popen:
                res = self.bq_ui.send_to_jsoncut(self.score_path, self.out_dir)
            self.assertTrue(res['好'])
            self.assertEqual(res['方式'], 'launch')
            m_popen.assert_called_once()
            launched_args = m_popen.call_args[0][0]
            self.assertEqual(Path(launched_args[0]).resolve(), fake_exe.resolve())
            self.assertEqual(Path(launched_args[1]).resolve(), proj.resolve())

        # 3. Missing JsonCut.exe -> clear user-friendly message
        with mock.patch.dict(os.environ, {
            'JSONSOUND_DATA_DIR': str(data_dir),
            'JSONCUT_DATA_DIR': str(jc_data_dir),
            'JSONCUT_EXE': str(self.tmp_dir / 'missing.exe'),
            'JSONCUT_URL': 'http://127.0.0.1:1',
            'JSONSOUND_ROOT': str(self.tmp_dir / 'isolated_root'),
        }):
            res = self.bq_ui.send_to_jsoncut(self.score_path, self.out_dir)
            self.assertFalse(res['好'])
            self.assertEqual(res['方式'], 'missing')
            self.assertIn('JsonCut', res['说'])

    def test_live_server_tempo_instrument_and_undo(self):
        # Touch 结果.json newer than 编曲.json so startup doesn't trigger cold render
        res_json = self.out_dir / '结果.json'
        res_json.write_text(json.dumps({'做于': 1000, '步': {}, '听': {}, '声部': []}, ensure_ascii=False), encoding='utf-8')
        t_now = time.time() + 5
        os.utime(res_json, (t_now, t_now))

        srv_proc = subprocess.Popen(
            [PY_EXE, str(BIANQU_DIR / '界面.py'), str(self.score_path)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8',
            errors='replace',
            env={**os.environ, 'PYTHONUTF8': '1', 'PYTHONUNBUFFERED': '1'},
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        try:
            url_line = ''
            deadline = time.monotonic() + 15.0
            while time.monotonic() < deadline:
                line = srv_proc.stdout.readline().strip()
                if line.startswith('http://127.0.0.1:'):
                    url_line = line
                    break
            self.assertTrue(url_line, '编曲/界面.py failed to print local server URL')
            m = re.match(r'^(http://127\.0\.0\.1:\d+)/.+\?k=(.+)$', url_line)
            self.assertIsNotNone(m)
            base_url, key = m.group(1), m.group(2)

            # GET /state includes 音色库 and drum 乐器表
            with urllib.request.urlopen(f'{base_url}/state?k={key}', timeout=5) as r:
                st = json.loads(r.read().decode('utf-8'))
            self.assertTrue(any(x['名'] == '钢琴' for x in st.get('音色库', [])))
            drum_layer = next(L for L in st['谱']['层'] if L['名'] == '鼓')
            self.assertIsInstance(drum_layer.get('乐器表'), dict)

            # PUT /tempo updates BPM and creates undo snapshot
            req_t = urllib.request.Request(
                f'{base_url}/tempo?k={key}',
                data=json.dumps({'速度': 134.5}).encode('utf-8'),
                method='PUT',
            )
            with urllib.request.urlopen(req_t, timeout=5) as r:
                res_t = json.loads(r.read().decode('utf-8'))
            self.assertTrue(res_t['好'])
            self.assertEqual(json.loads(self.score_path.read_text(encoding='utf-8'))['速度'], 134.5)

            # PUT /instrument updates melodic layer and drum lane
            req_i = urllib.request.Request(
                f'{base_url}/instrument?k={key}',
                data=json.dumps({'层': '钩子', '乐器': '钢琴'}).encode('utf-8'),
                method='PUT',
            )
            with urllib.request.urlopen(req_i, timeout=5) as r:
                res_i = json.loads(r.read().decode('utf-8'))
            self.assertTrue(res_i['好'])

            req_d = urllib.request.Request(
                f'{base_url}/instrument?k={key}',
                data=json.dumps({'层': '鼓', '道': '拍手', '乐器': '军鼓'}).encode('utf-8'),
                method='PUT',
            )
            with urllib.request.urlopen(req_d, timeout=5) as r:
                res_d = json.loads(r.read().decode('utf-8'))
            self.assertTrue(res_d['好'])

            cur = json.loads(self.score_path.read_text(encoding='utf-8'))
            self.assertEqual(next(L for L in cur['层'] if L['名'] == '钩子')['乐器'], '钢琴')
            self.assertEqual(next(L for L in cur['层'] if L['名'] == '鼓')['乐器']['拍手'], '军鼓')

            # Cancel any watch-triggered background render before teardown
            urllib.request.urlopen(urllib.request.Request(f'{base_url}/cancel?k={key}', method='POST', data=b''), timeout=5).read()

            # Undo restores previous instrument
            with urllib.request.urlopen(urllib.request.Request(f'{base_url}/undo?k={key}', method='POST', data=b''), timeout=5) as r:
                self.assertTrue(json.loads(r.read().decode('utf-8'))['好'])
            restored = json.loads(self.score_path.read_text(encoding='utf-8'))
            self.assertEqual(next(L for L in restored['层'] if L['名'] == '鼓')['乐器']['拍手'], '拍手')

            urllib.request.urlopen(urllib.request.Request(f'{base_url}/cancel?k={key}', method='POST', data=b''), timeout=5).read()
        finally:
            if srv_proc.poll() is None:
                if os.name == 'nt':
                    subprocess.run(['taskkill', '/T', '/F', '/PID', str(srv_proc.pid)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                else:
                    srv_proc.kill()
                try:
                    srv_proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    pass
            for pipe in (srv_proc.stdout, srv_proc.stderr):
                if pipe is not None:
                    try:
                        pipe.close()
                    except Exception:
                        pass


if __name__ == '__main__':
    unittest.main()
