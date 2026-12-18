# -*- coding: utf-8 -*-
"""Silent black-box acceptance tests for JsonSound M3:
1. Content-hash dry stem cache & fast mix (<5s, 0 Y.INST calls on fader/toggle/reverb edits)
2. Selective cache invalidation on layer pattern/instrument edits
3. Release tail ('收') preservation across section boundaries
4. @@PROGRESS stdout protocol + /alive SSE progress streaming + POST /cancel safety
"""
import argparse
import contextlib
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import unittest
import urllib.request
from pathlib import Path

import numpy as np
import soundfile as sf

ROOT = Path(__file__).resolve().parent.parent
BIANQU_DIR = ROOT / '编曲'
FIXTURE_SCORE = Path(__file__).resolve().parent / '编曲.json'
PY = sys.executable

sys.path.insert(0, str(BIANQU_DIR))
import 编曲 as B  # noqa: E402
import 音色 as Y  # noqa: E402


def _write_json(path: Path, data: dict) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=1), encoding='utf-8')


def _kill_tree(proc: subprocess.Popen) -> None:
    if proc.poll() is not None:
        return
    if os.name == 'nt':
        subprocess.run(
            ['taskkill', '/T', '/F', '/PID', str(proc.pid)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
    else:
        proc.kill()
    try:
        proc.wait(timeout=5)
    except subprocess.TimeoutExpired:
        pass


class _SseReader:
    """Minimal non-blocking SSE client reading `event:` / `data:` frames from /alive."""

    def __init__(self, url: str):
        self.url = url
        self.events: list[tuple[str, dict]] = []
        self._cond = threading.Condition()
        self._stop = False
        self._resp = None
        self._thread = threading.Thread(target=self._run, daemon=True)
        self._thread.start()

    def _run(self) -> None:
        try:
            req = urllib.request.Request(self.url, headers={'Accept': 'text/event-stream'})
            with urllib.request.urlopen(req, timeout=30) as resp:
                self._resp = resp
                ev_name = 'message'
                data_lines: list[str] = []
                while not self._stop:
                    raw = resp.readline()
                    if not raw:
                        break
                    line = raw.decode('utf-8', 'replace').rstrip('\r\n')
                    if line == '':
                        if data_lines:
                            payload_str = '\n'.join(data_lines)
                            try:
                                payload = json.loads(payload_str)
                            except ValueError:
                                payload = {'raw': payload_str}
                            with self._cond:
                                self.events.append((ev_name, payload))
                                self._cond.notify_all()
                        ev_name = 'message'
                        data_lines = []
                    elif line.startswith(':'):
                        continue
                    elif line.startswith('event:'):
                        ev_name = line[6:].strip()
                    elif line.startswith('data:'):
                        data_lines.append(line[5:].strip())
        except Exception:
            with self._cond:
                self._cond.notify_all()

    def wait_for(self, pred, timeout: float = 20.0):
        deadline = time.monotonic() + timeout
        with self._cond:
            while True:
                for ev, data in self.events:
                    if pred(ev, data):
                        return ev, data
                rem = deadline - time.monotonic()
                if rem <= 0:
                    return None
                self._cond.wait(timeout=min(0.25, rem))

    def close(self) -> None:
        self._stop = True
        try:
            if self._resp is not None:
                self._resp.close()
        except Exception:
            pass
        self._thread.join(timeout=2)


class TestFastMixCache(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix='jsonsound_test_')
        self.work_dir = Path(self._tmp.name)
        self.score_path = self.work_dir / '编曲.json'
        data = json.loads(FIXTURE_SCORE.read_text(encoding='utf-8'))
        data['出'] = '出'
        _write_json(self.score_path, data)
        self.out_dir = self.work_dir / '出'
        self._orig_inst = dict(Y.INST)

    def tearDown(self) -> None:
        Y.INST.clear()
        Y.INST.update(self._orig_inst)
        self._tmp.cleanup()

    @contextlib.contextmanager
    def _count_inst_calls(self):
        counts: dict[str, int] = {}
        saved = dict(Y.INST)
        for name, (kind, fn, desc) in saved.items():
            def _make_wrapped(inst_name, orig_fn):
                def _wrapped(*args, **kwargs):
                    counts[inst_name] = counts.get(inst_name, 0) + 1
                    return orig_fn(*args, **kwargs)
                return _wrapped
            Y.INST[name] = (kind, _make_wrapped(name, fn), desc)
        try:
            yield counts
        finally:
            Y.INST.clear()
            Y.INST.update(saved)

    def _run_do(self, upto: int = 5) -> float:
        t0 = time.perf_counter()
        B.do(argparse.Namespace(谱=str(self.score_path), 到=upto))
        return time.perf_counter() - t0

    def test_warm_cache_zero_synthesis_on_fader_toggle_reverb_and_selective_invalidation(self):
        # 1. Cold run populates .cache/ and outputs
        self._run_do(5)
        cache_dir = self.out_dir / '.cache'
        self.assertTrue(cache_dir.is_dir(), '.cache directory should be created on cold render')
        self.assertTrue(any(cache_dir.iterdir()), '.cache directory should contain cached stems')
        master_wav = self.out_dir / '成品.wav'
        result_json = self.out_dir / '结果.json'
        self.assertTrue(master_wav.is_file())
        self.assertTrue(result_json.is_file())

        # 2. Fader ('混音') change -> 0 Y.INST calls, fast remix (< 5s)
        d = json.loads(self.score_path.read_text(encoding='utf-8'))
        d.setdefault('混音', {})['鼓'] = -6.0
        _write_json(self.score_path, d)
        with self._count_inst_calls() as counts:
            dt = self._run_do(5)
        self.assertEqual(sum(counts.values()), 0, f'Expected 0 Y.INST calls on fader edit, got {counts}')
        self.assertLess(dt, 5.0, f'Warm fader remix took {dt:.2f}s (expected < 5s)')

        # 3. Section cell toggle ('段落[].用') -> 0 Y.INST calls, updates 结果.json 事件
        d['段落'][1]['用']['钩子'] = 'A'  # Enable 钩子 in 主歌 (was off)
        _write_json(self.score_path, d)
        with self._count_inst_calls() as counts:
            dt = self._run_do(5)
        self.assertEqual(sum(counts.values()), 0, f'Expected 0 Y.INST calls on cell toggle, got {counts}')
        self.assertLess(dt, 5.0, f'Warm cell toggle remix took {dt:.2f}s (expected < 5s)')
        res_on = json.loads(result_json.read_text(encoding='utf-8'))
        hook_events_on = len(res_on['事件']['钩子'])

        d['段落'][1]['用'].pop('钩子', None)  # Toggle back off
        _write_json(self.score_path, d)
        with self._count_inst_calls() as counts:
            self._run_do(5)
        self.assertEqual(sum(counts.values()), 0)
        res_off = json.loads(result_json.read_text(encoding='utf-8'))
        self.assertGreater(hook_events_on, len(res_off['事件']['钩子']))

        # 4. Reverb ('混响秒') change -> 0 Y.INST calls, updates 结果.json['混响秒']
        d['混响秒'] = 0.65
        _write_json(self.score_path, d)
        with self._count_inst_calls() as counts:
            dt = self._run_do(5)
        self.assertEqual(sum(counts.values()), 0, f'Expected 0 Y.INST calls on reverb edit, got {counts}')
        self.assertLess(dt, 5.0, f'Warm reverb remix took {dt:.2f}s (expected < 5s)')
        res_rev = json.loads(result_json.read_text(encoding='utf-8'))
        self.assertAlmostEqual(res_rev['混响秒'], 0.65, places=2)

        # 5. Selective invalidation: changing '钩子' note pattern invalidates ONLY '马林巴'
        hook_layer = next(L for L in d['层'] if L['名'] == '钩子')
        hook_layer['音']['A'] = 'G5 . . E5 . F5 G5 - . . C5 . G5 . F5 .'
        _write_json(self.score_path, d)
        with self._count_inst_calls() as counts:
            self._run_do(5)
        self.assertGreater(counts.get('马林巴', 0), 0, 'Edited layer instrument should re-synthesize')
        for unaffected in ('底鼓', '拍手', '踩镲', '短切和弦', '橡皮低音'):
            self.assertEqual(
                counts.get(unaffected, 0),
                0,
                f'Unaffected instrument {unaffected} should hit cache (got {counts})',
            )

    def test_release_tail_preserved_across_section_boundary(self):
        # Short 2-section score where layer '铃' has long release '收': 1.2s at end of section 1
        score = {
            '速度': 120,
            '每小节拍': 4,
            '每拍格': 4,
            '开头空': 0.0,
            '层': [
                {
                    '名': '铃',
                    '乐器': '马林巴',
                    '主旋律': True,
                    '收': 1.2,
                    '音': {'A': '. . . . . . . . . . . . E5 - - -'},
                }
            ],
            '循环': {'小节': 1, '用': {'铃': 'A'}},
            '段落': [
                {'名': '第一段', '小节': 1, '用': {'铃': 'A'}},
                {'名': '第二段', '小节': 1, '用': {}},
            ],
            '响度': -14,
            '尾巴秒': 0.5,
            '出': '出',
        }
        _write_json(self.score_path, score)

        # Cold run -> captures uncached stem in 分轨/铃.wav
        self._run_do(5)
        stem_path = self.out_dir / '分轨' / '铃.wav'
        uncached_audio, sr = sf.read(stem_path, dtype='float32')

        # Confirm tail actually rings past section 1 boundary (1 bar at 120 BPM = 2.0s)
        sec1_end_idx = int(2.0 * sr)
        tail_energy = float(np.max(np.abs(uncached_audio[sec1_end_idx : sec1_end_idx + int(0.8 * sr)])))
        self.assertGreater(tail_energy, 1e-3, 'Fixture should produce audible release tail into section 2')

        # Force warm stem cache hit via fader remix (no synthesis) and compare stem audio
        score['混音'] = {'铃': -2.0}
        _write_json(self.score_path, score)
        with self._count_inst_calls() as counts:
            self._run_do(5)
        self.assertEqual(sum(counts.values()), 0)

        cached_audio, _ = sf.read(stem_path, dtype='float32')
        self.assertEqual(cached_audio.shape, uncached_audio.shape)
        self.assertTrue(
            np.allclose(cached_audio, uncached_audio, atol=1e-4),
            'Cached dry stem must preserve full release tail across section boundary',
        )


class TestProgressSseAndCancel(unittest.TestCase):
    def setUp(self) -> None:
        self._tmp = tempfile.TemporaryDirectory(prefix='jsonsound_sse_')
        self.work_dir = Path(self._tmp.name)
        self.score_path = self.work_dir / '编曲.json'
        data = json.loads(FIXTURE_SCORE.read_text(encoding='utf-8'))
        data['出'] = '出'
        _write_json(self.score_path, data)
        self.out_dir = self.work_dir / '出'

    def tearDown(self) -> None:
        self._tmp.cleanup()

    def test_cli_progress_markers_and_server_sse_cancel(self):
        # 1. Verify CLI stdout emits @@PROGRESS 1/5 .. 5/5 markers cleanly
        proc = subprocess.run(
            [PY, str(BIANQU_DIR / '编曲.py'), '做', str(self.score_path), '--到', '5'],
            capture_output=True,
            text=True,
            encoding='utf-8',
            errors='replace',
            env={**os.environ, 'PYTHONUTF8': '1', 'PYTHONUNBUFFERED': '1'},
            timeout=60,
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        progress_steps = []
        for line in proc.stdout.splitlines():
            if line.startswith('@@PROGRESS '):
                progress_steps.append(json.loads(line[len('@@PROGRESS '):]))
        self.assertEqual([p['step'] for p in progress_steps], [1, 2, 3, 4, 5])
        self.assertEqual(progress_steps[0]['label'], '1/5 循环')
        self.assertEqual(progress_steps[-1]['label'], '5/5 母带')

        baseline_wav_bytes = (self.out_dir / '成品.wav').read_bytes()
        baseline_result = json.loads((self.out_dir / '结果.json').read_text(encoding='utf-8'))
        self.assertEqual(baseline_result['到'], 5)

        # 2. Spawn 编曲/界面.py HTTP/SSE server and verify /alive SSE progress + POST /cancel
        srv_proc = subprocess.Popen(
            [PY, str(BIANQU_DIR / '界面.py'), str(self.score_path)],
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
            encoding='utf-8',
            errors='replace',
            env={**os.environ, 'PYTHONUTF8': '1', 'PYTHONUNBUFFERED': '1'},
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        sse: _SseReader | None = None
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
            self.assertIsNotNone(m, f'Unexpected URL format: {url_line}')
            base_url, key = m.group(1), m.group(2)

            sse = _SseReader(f'{base_url}/alive?k={key}')

            # Clear cache so the first SSE-observed render takes long enough to stream stages 1..5
            shutil.rmtree(self.out_dir / '.cache', ignore_errors=True)
            req_again = urllib.request.Request(f'{base_url}/again?k={key}', method='POST', data=b'')
            with urllib.request.urlopen(req_again, timeout=5) as r:
                self.assertEqual(r.status, 200)

            done_ev = sse.wait_for(
                lambda ev, d: ev == 'progress' and d.get('done') is True and d.get('busy') is False,
                timeout=30.0,
            )
            self.assertIsNotNone(done_ev, 'Did not receive SSE progress completion event')
            seen_steps = {
                d.get('step')
                for ev, d in sse.events
                if ev == 'progress' and isinstance(d.get('step'), int) and d.get('step') > 0
            }
            self.assertTrue({1, 5}.issubset(seen_steps), f'Expected SSE stages 1..5, saw {seen_steps}')

            # Snapshot intact baseline before testing cancel
            intact_wav = (self.out_dir / '成品.wav').read_bytes()
            intact_res = json.loads((self.out_dir / '结果.json').read_text(encoding='utf-8'))
            self.assertGreater(len(intact_wav), 1000)
            self.assertEqual(intact_res['到'], 5)

            # Force a cold render and cancel it mid-flight via POST /cancel
            shutil.rmtree(self.out_dir / '.cache', ignore_errors=True)
            sse.events.clear()
            req_again2 = urllib.request.Request(f'{base_url}/again?k={key}', method='POST', data=b'')
            with urllib.request.urlopen(req_again2, timeout=5) as r:
                self.assertEqual(r.status, 200)

            started = sse.wait_for(lambda ev, d: ev == 'progress' and d.get('busy') is True, timeout=10.0)
            self.assertIsNotNone(started, 'Expected busy=True progress event before cancel')

            req_cancel = urllib.request.Request(f'{base_url}/cancel?k={key}', method='POST', data=b'')
            with urllib.request.urlopen(req_cancel, timeout=5) as r:
                cancel_resp = json.loads(r.read().decode('utf-8'))
            self.assertTrue(cancel_resp.get('好'))

            cancelled_ev = sse.wait_for(
                lambda ev, d: ev == 'progress' and d.get('cancelled') is True and d.get('busy') is False,
                timeout=10.0,
            )
            self.assertIsNotNone(cancelled_ev, 'Expected cancelled SSE progress event after POST /cancel')

            # Wait briefly for Work.run() to settle busy=False and verify previous outputs remain valid/readable
            for _ in range(25):
                with urllib.request.urlopen(f'{base_url}/status?k={key}', timeout=5) as r:
                    st = json.loads(r.read().decode('utf-8'))
                if not st.get('正在'):
                    break
                time.sleep(0.1)
            self.assertFalse(st.get('正在'), 'Work.busy should clear after cancelled subprocess exits')

            # Previous 成品.wav and 结果.json must still be valid and readable (not corrupted/truncated)
            wav_data, sr = sf.read(self.out_dir / '成品.wav', dtype='float32')
            self.assertEqual(sr, Y.SR)
            self.assertGreater(len(wav_data), Y.SR)
            after_res = json.loads((self.out_dir / '结果.json').read_text(encoding='utf-8'))
            self.assertEqual(after_res['到'], 5)
            self.assertGreater(len(baseline_wav_bytes), 1000)
        finally:
            if sse is not None:
                sse.close()
            _kill_tree(srv_proc)
            for pipe in (srv_proc.stdout, srv_proc.stderr):
                if pipe is not None:
                    try:
                        pipe.close()
                    except Exception:
                        pass


if __name__ == '__main__':
    unittest.main()
