// 纯 JS 混音引擎辅助模块：0ms AudioBufferSourceNode 同步调度、并发解码缓存与独奏总线响度补偿（零外部依赖，可在浏览器与 Node 中直接测试）

export const BASE_SOLO_BUS_CALIBRATION = 1.25;
export const STEM_SCHEDULE_LEAD_SEC = 0.015;
export const STEM_MIN_REMAIN_SEC = 0.005;

export const clamp = (v, lo, hi) => Math.max(lo, Math.min(hi, v));

/** 计算解码后 AudioBuffer 的全局 RMS 能量（每个分轨仅算一次） */
export function computeBufferRms(audioBuffer) {
  if (!audioBuffer || !audioBuffer.numberOfChannels || !audioBuffer.length) return 0;
  const chs = audioBuffer.numberOfChannels;
  const len = audioBuffer.length;
  let sumSq = 0;
  let count = 0;
  for (let ch = 0; ch < chs; ch++) {
    const data = audioBuffer.getChannelData(ch);
    for (let i = 0; i < len; i++) {
      const v = data[i];
      sumSq += v * v;
    }
    count += len;
  }
  return count > 0 ? Math.sqrt(sumSq / count) : 0;
}

/** 计算单个声部在当前 M / S / 鼓件单听 / 推子下的线性增益 */
export function computePartGain(part, { soloed, muted, partPick, liveDb = {}, savedDb = {} } = {}) {
  const layer = part.层;
  if (partPick?.size && !partPick.has(part.名)) return 0;
  if (soloed?.size && !soloed.has(layer)) return 0;
  if (muted?.has(layer)) return 0;
  const cur = liveDb[layer] ?? savedDb[layer] ?? 0;
  const base = savedDb[layer] ?? 0;
  return Math.pow(10, (cur - base) / 20);
}

/**
 * 独奏总线轻量响度补偿：
 * - 仅在激活独奏（soloed.size > 0 || partPick.size > 0）时启用，避免仅静音 M 或微调推子时其余轨发生抽吸跳变；
 * - 未激活独奏时恒定返回 BASE_SOLO_BUS_CALIBRATION (1.25)，配合安全限幅器与 -14 LUFS 成品齐平。
 */
export function computeSoloBusCompensation(partsMeta, gainsMap, isSoloActive) {
  if (!isSoloActive) return BASE_SOLO_BUS_CALIBRATION;
  let fullEnergy = 0;
  let activeEnergy = 0;
  const getGain = name => (gainsMap instanceof Map ? (gainsMap.get(name) ?? 0) : (gainsMap?.[name] ?? 0));
  for (const p of partsMeta || []) {
    const rms = Number(p?.rms);
    if (!Number.isFinite(rms) || rms <= 0) continue;
    fullEnergy += rms * rms;
    const g = Math.max(0, Number(getGain(p.名)) || 0);
    if (g > 0) {
      const ag = rms * g;
      activeEnergy += ag * ag;
    }
  }
  if (activeEnergy <= 1e-9 || fullEnergy <= 0) return BASE_SOLO_BUS_CALIBRATION;
  const rawRatio = Math.sqrt(fullEnergy / activeEnergy);
  return BASE_SOLO_BUS_CALIBRATION * clamp(Math.pow(rawRatio, 0.5), 0.85, 2.2);
}

/** 防止短音轨或尾部 seek 时把 >= duration 的偏移传给 AudioBufferSourceNode.start 引发 RangeError */
export function shouldStartStemAtOffset(bufferDuration, offsetSec, minRemainSec = STEM_MIN_REMAIN_SEC) {
  return Number.isFinite(bufferDuration) && Number.isFinite(offsetSec) && offsetSec >= 0 && offsetSec < bufferDuration - minRemainSec;
}

/** 基于 Web Audio 采样钟计算当前播放位置（0ms 漂移） */
export function computeStemClockTime(ctxCurrentTime, startCtxTime, startOffset, totalDuration) {
  const raw = startOffset + Math.max(0, ctxCurrentTime - startCtxTime);
  return clamp(raw, 0, Math.max(0, totalDuration));
}

/** 停止并断开当前全部活动 AudioBufferSourceNode */
export function stopStemsPlayback(entries) {
  for (const entry of entries) {
    const src = entry?.srcNode;
    if (!src) continue;
    entry.srcNode = null;
    try { src.onended = null; } catch { }
    try { src.stop(); } catch { }
    try { src.disconnect(); } catch { }
  }
}

/** 将全部有效声部同时调度到同一 (startCtxTime, offset)，实现采样级 0ms 对齐 */
export function scheduleStemsPlayback({ ctx, entries, startAt = 0, leadSec = STEM_SCHEDULE_LEAD_SEC }) {
  stopStemsPlayback(entries);
  const startCtxTime = ctx.currentTime + leadSec;
  const offset = Math.max(0, startAt);
  const activeSources = [];
  for (const entry of entries) {
    const buf = entry?.buffer;
    if (!buf || !shouldStartStemAtOffset(buf.duration, offset)) continue;
    const srcNode = ctx.createBufferSource();
    srcNode.buffer = buf;
    srcNode.connect(entry.gain);
    srcNode.connect(entry.sendGain);
    srcNode.start(startCtxTime, offset);
    entry.srcNode = srcNode;
    activeSources.push(srcNode);
  }
  return { startCtxTime, startOffset: offset, activeSources };
}

/** 按最大并发数（默认 4）拉取并解码尚未缓存的分轨音频，支持会话取消与版本去重 */
export async function decodeStemsWithConcurrency({
  items,
  cache,
  cacheVer,
  inFlight,
  fetchBuffer,
  decodeAudioData,
  concurrency = 4,
  shouldAbort,
}) {
  const pending = [];
  const seenKeys = new Set();
  for (const item of items) {
    const cached = cache.get(item.key);
    if (cached && cached.ver === cacheVer && cached.url === item.url && cached.buffer) {
      item.onDecoded?.(cached);
      continue;
    }
    if (seenKeys.has(item.key)) continue;
    seenKeys.add(item.key);
    pending.push(item);
  }
  if (!pending.length) return;

  let cursor = 0;
  const workerCount = Math.min(Math.max(1, concurrency), pending.length);
  const runOne = async item => {
    const dedupId = `${cacheVer}:${item.key}:${item.url}`;
    let p = inFlight?.get(dedupId);
    if (!p) {
      p = (async () => {
        const arrayBuf = await fetchBuffer(item.url);
        const audioBuf = await decodeAudioData(arrayBuf);
        const rms = computeBufferRms(audioBuf);
        return { ver: cacheVer, url: item.url, buffer: audioBuf, rms };
      })();
      if (inFlight) {
        inFlight.set(dedupId, p);
        const cleanup = () => {
          if (inFlight.get(dedupId) === p) inFlight.delete(dedupId);
        };
        p.then(cleanup, cleanup);
      }
    }
    const entry = await p;
    if (shouldAbort?.()) return;
    cache.set(item.key, entry);
    item.onDecoded?.(entry);
  };

  const workers = Array.from({ length: workerCount }, async () => {
    while (cursor < pending.length) {
      if (shouldAbort?.()) return;
      const idx = cursor++;
      await runOne(pending[idx]);
    }
  });
  await Promise.all(workers);
}
