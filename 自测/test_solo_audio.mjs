import assert from 'node:assert/strict';
import fs from 'node:fs';
import path from 'node:path';
import test from 'node:test';
import { fileURLToPath } from 'node:url';
import {
  BASE_SOLO_BUS_CALIBRATION,
  STEM_SCHEDULE_LEAD_SEC,
  computeBufferRms,
  computePartGain,
  computeSoloBusCompensation,
  computeStemClockTime,
  decodeStemsWithConcurrency,
  scheduleStemsPlayback,
  shouldStartStemAtOffset,
  stopStemsPlayback,
} from '../编曲/页面/混音引擎.js';

const __dirname = path.dirname(fileURLToPath(import.meta.url));
const ROOT = path.resolve(__dirname, '..');

function makeMockAudioContext(initialTime = 10.0) {
  let currentTime = initialTime;
  const startedSources = [];
  const connections = [];

  const makeAudioParam = (init = 1) => ({
    value: init,
    calls: [],
    setTargetAtTime(target, startTime, timeConstant) {
      this.calls.push({ target, startTime, timeConstant });
      this.value = target;
    },
  });

  const makeNode = (kind, extra = {}) => ({
    _kind: kind,
    _disconnected: false,
    ...extra,
    connect(dest) {
      connections.push([this, dest]);
      return dest;
    },
    disconnect() {
      this._disconnected = true;
    },
  });

  const ctx = {
    sampleRate: 48000,
    get currentTime() {
      return currentTime;
    },
    set currentTime(v) {
      currentTime = v;
    },
    destination: { _kind: 'destination' },
    createGain() {
      return makeNode('gain', { gain: makeAudioParam(1) });
    },
    createBuffer(channels, length, sampleRate) {
      const data = Array.from({ length: channels }, () => new Float32Array(length));
      return {
        numberOfChannels: channels,
        length,
        sampleRate,
        duration: length / sampleRate,
        getChannelData(ch) {
          return data[ch];
        },
      };
    },
    createBufferSource() {
      const src = makeNode('bufferSource', {
        buffer: null,
        started: null,
        stopped: false,
        start(when = 0, offset = 0) {
          if (this.buffer && offset >= this.buffer.duration) {
            throw new RangeError(`Offset ${offset} >= duration ${this.buffer.duration}`);
          }
          this.started = { when, offset };
          startedSources.push(this);
        },
        stop() {
          this.stopped = true;
        },
      });
      return src;
    },
    _inspect: {
      startedSources,
      connections,
    },
  };

  return ctx;
}

test('computeSoloBusCompensation applies bounded compensation ONLY when solo is active (no mute pumping)', () => {
  const partsMeta = [
    { 名: '鼓·底鼓', 层: '鼓', rms: 0.25 },
    { 名: '和弦', 层: '和弦', rms: 0.18 },
    { 名: '贝斯', 层: '贝斯', rms: 0.22 },
    { 名: '钩子', 层: '钩子', rms: 0.12 },
  ];

  assert.equal(BASE_SOLO_BUS_CALIBRATION, 1.25);

  // Mute / fader tweaks without solo: constant 1.25 calibration factor regardless of gains
  const mutedGains = new Map([
    ['鼓·底鼓', 0],
    ['和弦', 1],
    ['贝斯', 0],
    ['钩子', 0.5],
  ]);
  assert.equal(computeSoloBusCompensation(partsMeta, mutedGains, false), 1.25);
  assert.equal(
    computeSoloBusCompensation(
      partsMeta,
      new Map(partsMeta.map((p) => [p.名, 1])),
      false
    ),
    1.25
  );

  // Solo active on a quiet stem boosts within bounded [1.25*0.85, 1.25*2.2]
  const soloHookGains = new Map([
    ['鼓·底鼓', 0],
    ['和弦', 0],
    ['贝斯', 0],
    ['钩子', 1],
  ]);
  const fullEnergy = partsMeta.reduce((acc, p) => acc + p.rms ** 2, 0);
  const expectedRawRatio = Math.sqrt(fullEnergy / 0.12 ** 2);
  const expectedComp = 1.25 * Math.min(2.2, Math.max(0.85, Math.pow(expectedRawRatio, 0.5)));
  const actualComp = computeSoloBusCompensation(partsMeta, soloHookGains, true);
  assert.ok(Math.abs(actualComp - expectedComp) < 1e-6);
  assert.ok(actualComp > 1.25 && actualComp <= 1.25 * 2.2);

  // Extreme energy ratio is clamped at upper bound 1.25 * 2.2
  const tinySolo = new Map([
    ['鼓·底鼓', 0],
    ['和弦', 0],
    ['贝斯', 0],
    ['钩子', 0.001],
  ]);
  assert.ok(Math.abs(computeSoloBusCompensation(partsMeta, tinySolo, true) - 1.25 * 2.2) < 1e-6);

  // Zero active energy falls back safely to 1.25 (never Infinity/NaN)
  const silentSolo = new Map(partsMeta.map((p) => [p.名, 0]));
  assert.equal(computeSoloBusCompensation(partsMeta, silentSolo, true), 1.25);
});

test('scheduleStemsPlayback enforces 0ms identical startCtxTime/offset, guards short buffers, and stops cleanly', () => {
  const ctx = makeMockAudioContext(4.5);
  const bufLong = ctx.createBuffer(2, 48000 * 10, 48000); // 10s
  const bufShort = ctx.createBuffer(2, 48000 * 2, 48000); // 2s

  bufShort.getChannelData(0).fill(0.5);
  bufShort.getChannelData(1).fill(0.5);
  assert.ok(Math.abs(computeBufferRms(bufShort) - 0.5) < 1e-5);

  const entries = [
    { part: { 名: '鼓·底鼓', 层: '鼓', 送: 0 }, buffer: bufLong, gain: ctx.createGain(), sendGain: ctx.createGain(), srcNode: null },
    { part: { 名: '和弦', 层: '和弦', 送: 0.12 }, buffer: bufLong, gain: ctx.createGain(), sendGain: ctx.createGain(), srcNode: null },
    { part: { 名: '短点缀', 层: '点缀', 送: 0.12 }, buffer: bufShort, gain: ctx.createGain(), sendGain: ctx.createGain(), srcNode: null },
  ];

  // Start at offset 5.0s: bufLong stems start at identical (startCtxTime, 5.0), bufShort (2.0s) is safely skipped!
  const res = scheduleStemsPlayback({ ctx, entries, startAt: 5.0 });
  const started = ctx._inspect.startedSources;
  assert.equal(started.length, 2, 'Short buffer with offset >= duration - 0.005 must be skipped');
  assert.equal(res.startCtxTime, 4.5 + STEM_SCHEDULE_LEAD_SEC);
  assert.equal(res.startOffset, 5.0);
  assert.equal(started[0].started.when, res.startCtxTime);
  assert.equal(started[1].started.when, res.startCtxTime);
  assert.equal(started[0].started.offset, 5.0);
  assert.equal(started[1].started.offset, 5.0);

  // Sample-clock time calculation advances smoothly from startOffset
  assert.equal(computeStemClockTime(4.5, res.startCtxTime, res.startOffset, 10), 5.0);
  assert.ok(Math.abs(computeStemClockTime(res.startCtxTime + 1.25, res.startCtxTime, res.startOffset, 10) - 6.25) < 1e-9);

  // Stop stops and disconnects every active source node
  stopStemsPlayback(entries);
  assert.equal(started[0].stopped, true);
  assert.equal(started[0]._disconnected, true);
  assert.equal(started[1].stopped, true);
  assert.equal(entries[0].srcNode, null);

  // Edge boundary: offset >= buffer.duration - 0.005 returns false (prevents RangeError)
  assert.equal(shouldStartStemAtOffset(2.0, 1.996), false);
  assert.equal(shouldStartStemAtOffset(2.0, 1.994), true);
  assert.equal(shouldStartStemAtOffset(2.0, -0.1), false);
});

test('decodeStemsWithConcurrency caps concurrency at 4, deduplicates cache hits, and aborts stale playSessionId', async () => {
  const ctx = makeMockAudioContext(0);
  const cache = new Map();
  const inFlight = new Map();
  let activeFetches = 0;
  let maxConcurrent = 0;
  let abortFlag = false;

  const items = Array.from({ length: 7 }, (_, i) => ({
    key: `part-${i}`,
    url: `/out/听/0${i}.wav?v=1`,
    decoded: null,
    onDecoded(entry) {
      this.decoded = entry;
    },
  }));

  await decodeStemsWithConcurrency({
    items,
    cache,
    cacheVer: 1,
    inFlight,
    concurrency: 4,
    shouldAbort: () => abortFlag,
    fetchBuffer: async () => {
      activeFetches += 1;
      maxConcurrent = Math.max(maxConcurrent, activeFetches);
      await new Promise((r) => setTimeout(r, 10));
      activeFetches -= 1;
      return new ArrayBuffer(16);
    },
    decodeAudioData: async () => ctx.createBuffer(2, 4800, 48000),
  });

  assert.ok(maxConcurrent <= 4 && maxConcurrent >= 2, `Expected concurrency <= 4, saw ${maxConcurrent}`);
  assert.equal(cache.size, 7);
  assert.ok(items.every((it) => it.decoded?.buffer));

  // Verify shouldAbort skips writing decoded results from stale play sessions
  let currentSession = 1;
  const staleItems = [{ key: 'late', url: '/out/听/late.wav?v=2', decoded: null, onDecoded(e) { this.decoded = e; } }];
  await decodeStemsWithConcurrency({
    items: staleItems,
    cache,
    cacheVer: 2,
    inFlight,
    shouldAbort: () => currentSession !== 1,
    fetchBuffer: async () => {
      currentSession = 2; // Newer session supersedes while fetch is in flight
      return new ArrayBuffer(16);
    },
    decodeAudioData: async () => ctx.createBuffer(2, 4800, 48000),
  });
  assert.equal(staleItems[0].decoded, null);
  assert.equal(cache.has('late'), false);

  // Verify computePartGain respects partPick, soloed, muted, and liveDb dB delta
  assert.equal(computePartGain({ 名: '鼓·底鼓', 层: '鼓' }, { soloed: new Set(['和弦']), muted: new Set(), partPick: new Set() }), 0);
  assert.equal(computePartGain({ 名: '鼓·底鼓', 层: '鼓' }, { soloed: new Set(), muted: new Set(['鼓']), partPick: new Set() }), 0);
  assert.ok(
    Math.abs(
      computePartGain(
        { 名: '和弦', 层: '和弦' },
        { soloed: new Set(), muted: new Set(), partPick: new Set(), liveDb: { 和弦: 2 }, savedDb: { 和弦: -4 } }
      ) - Math.pow(10, 6 / 20)
    ) < 1e-6
  );
});

test('decodeStemsWithConcurrency cleans up inFlight without leaking unhandled rejections when fetch/decode fails', async () => {
  const ctx = makeMockAudioContext(0);
  const cache = new Map();
  const inFlight = new Map();

  await assert.rejects(
    () =>
      decodeStemsWithConcurrency({
        items: [{ key: 'missing', url: '/out/听/missing.wav?v=1' }],
        cache,
        cacheVer: 1,
        inFlight,
        fetchBuffer: async () => {
          throw new Error('HTTP 404');
        },
        decodeAudioData: async () => ctx.createBuffer(2, 4800, 48000),
      }),
    /HTTP 404/
  );
  assert.equal(inFlight.size, 0);
});

test('M3 structural invariants: AudioBufferSourceNode 0ms sync, playSessionId guard, revGain -> soloBusGain routing', () => {
  const arrJs = fs.readFileSync(path.join(ROOT, '编曲/页面/编曲.js'), 'utf8');
  const engineJs = fs.readFileSync(path.join(ROOT, '编曲/页面/混音引擎.js'), 'utf8');
  const combined = arrJs + '\n' + engineJs;

  // Legacy <audio> stem pooling + 50ms drift re-seeking removed
  assert.doesNotMatch(arrJs, /createMediaElementSource/);
  assert.doesNotMatch(arrJs, /Math\.abs\(n\.el\.currentTime\s*-\s*t\)\s*>\s*0\.05/);

  // New Web Audio decoded buffer + AudioBufferSourceNode + playSessionId + revGain -> soloBusGain -> safetyLimiter -> masterGain
  assert.match(combined, /decodeAudioData/);
  assert.match(combined, /createBufferSource/);
  assert.match(combined, /playSessionId/);
  assert.match(arrJs, /revGain\.connect\(soloBusGain\)/);
  assert.match(arrJs, /soloBusGain\.connect\(safetyLimiter\)/);
  assert.match(arrJs, /safetyLimiter\.connect\(masterGain\)/);
  assert.match(combined, /computeSoloBusCompensation/);
});
