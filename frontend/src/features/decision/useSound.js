/** 决策器 · 音效（Web Audio 现场合成，零素材文件、零第三方依赖）。
 *
 *  为什么不用音频文件：为四声「叮/哒/咔」往仓库塞几十 KB~几 MB 的 mp3，
 *  还要管解码与路径，性价比远低于两个振荡器加一段噪声。
 *  AudioContext 必须在用户手势之后才能起（浏览器策略），所以它是**首次播放时**
 *  懒建的，并且每次播前都 resume 一次——被系统挂起的 ctx 会让声音「莫名哑掉」。
 *  开关关闭时整个 hook 退化成 no-op，调用点不需要各自判空。
 */
import { useCallback, useEffect, useRef } from 'react';

function tone(ctx, { freq, type = 'sine', at = 0, dur = 0.3, gain = 0.2, glide = 0 }) {
  const osc = ctx.createOscillator();
  const amp = ctx.createGain();
  osc.type = type;
  osc.frequency.setValueAtTime(freq, ctx.currentTime + at);
  if (glide) {
    osc.frequency.exponentialRampToValueAtTime(
      Math.max(20, freq + glide), ctx.currentTime + at + dur,
    );
  }
  amp.gain.setValueAtTime(0.0001, ctx.currentTime + at);
  amp.gain.exponentialRampToValueAtTime(gain, ctx.currentTime + at + 0.012);
  amp.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + at + dur);
  osc.connect(amp); amp.connect(ctx.destination);
  osc.start(ctx.currentTime + at);
  osc.stop(ctx.currentTime + at + dur + 0.05);
}

function noise(ctx, { at = 0, dur = 0.05, gain = 0.18, freq = 1400, q = 1.2, type = 'bandpass' }) {
  const n = Math.max(1, Math.floor(ctx.sampleRate * dur));
  const buf = ctx.createBuffer(1, n, ctx.sampleRate);
  const data = buf.getChannelData(0);
  for (let i = 0; i < n; i += 1) data[i] = (Math.random() * 2 - 1) * (1 - i / n);
  const src = ctx.createBufferSource();
  const filt = ctx.createBiquadFilter();
  const amp = ctx.createGain();
  src.buffer = buf;
  filt.type = type; filt.frequency.value = freq; filt.Q.value = q;
  amp.gain.setValueAtTime(gain, ctx.currentTime + at);
  amp.gain.exponentialRampToValueAtTime(0.0001, ctx.currentTime + at + dur);
  src.connect(filt); filt.connect(amp); amp.connect(ctx.destination);
  src.start(ctx.currentTime + at);
}

/** 每种声音都是几段振荡/噪声的组合：金属味靠两个不谐和泛音 + 极短衰减。 */
const VOICES = {
  coin: (ctx) => {
    tone(ctx, { freq: 2340, type: 'triangle', dur: 0.42, gain: 0.16 });
    tone(ctx, { freq: 3180, type: 'sine', dur: 0.3, gain: 0.1 });
    noise(ctx, { dur: 0.04, gain: 0.08, freq: 5200, type: 'highpass' });
  },
  land: (ctx) => {
    tone(ctx, { freq: 1420, type: 'triangle', dur: 0.22, gain: 0.12 });
    noise(ctx, { dur: 0.05, gain: 0.1, freq: 900 });
  },
  dice: (ctx) => {
    [0, 0.075, 0.16].forEach((at, i) => {
      noise(ctx, { at, dur: 0.04, gain: 0.13 - i * 0.03, freq: 1150 + i * 260 });
      tone(ctx, { at, freq: 210 - i * 22, type: 'square', dur: 0.05, gain: 0.05 });
    });
  },
  tick: (ctx) => {
    noise(ctx, { dur: 0.014, gain: 0.07, freq: 2600, q: 3 });
  },
  win: (ctx) => {
    [523.25, 659.25, 783.99].forEach((f, i) => {
      tone(ctx, { freq: f, type: 'sine', at: i * 0.085, dur: 0.34, gain: 0.13 });
    });
  },
};

export default function useSound(enabled) {
  const ctxRef = useRef(null);
  const onRef = useRef(enabled);
  onRef.current = enabled;

  useEffect(() => () => {
    // 离开页面时关掉上下文：留着会一直占一个音频设备句柄
    const ctx = ctxRef.current;
    ctxRef.current = null;
    if (ctx && typeof ctx.close === 'function') ctx.close().catch(() => { /* 已关闭 */ });
  }, []);

  return useCallback((kind) => {
    if (!onRef.current) return;
    const voice = VOICES[kind];
    if (!voice) return;                       // 名字打错不许静默炸页面，也不许出声
    try {
      const AC = window.AudioContext || window.webkitAudioContext;
      if (!AC) return;
      if (!ctxRef.current) ctxRef.current = new AC();
      const ctx = ctxRef.current;
      if (ctx.state === 'suspended') ctx.resume().catch(() => { /* 等下一次手势 */ });
      voice(ctx);
    } catch {
      // 音频不可用（无输出设备 / WebView 策略）只影响音效，不影响决策本身
    }
  }, []);
}
