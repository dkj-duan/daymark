import { useCallback, useEffect, useRef } from 'react';

// 每组泛音为 [频率、相对强度、衰减时间]。短噪声模拟接触，低频共鸣模拟台面。
const voices = {
  flip:   { noise: .14, modes: [[2150,.31,.105], [3365,.19,.075], [4980,.09,.035]] },
  silver: { noise: .4, modes: [[180,.3,.032], [1380,.24,.078], [2572,.2,.064], [3921,.12,.042]] },
  roll:   { noise: .38, modes: [[350,.22,.035], [960,.14,.03]] },
  ivory:  { noise: .64, modes: [[192,.43,.026], [550,.29,.018], [1165,.23,.012], [2270,.16,.009]] },
  wind:   { noise: .12, modes: [[270,.28,.067], [540,.12,.037]] },
  click:  { noise: .23, modes: [[705,.24,.012], [1510,.27,.009], [2820,.12,.006]] },
  chime:  { noise: .015, modes: [[660,.23,.116], [990,.12,.135], [1320,.07,.083]] },
};

function sample(ctx, { noise, modes }) {
  const rate = ctx.sampleRate;
  const length = Math.ceil(Math.max(...modes.map(([, , decay]) => decay)) * 7 * rate);
  const buffer = ctx.createBuffer(1, length, rate);
  const data = buffer.getChannelData(0);
  let last = 0;
  for (let i = 0; i < length; i++) {
    const t = i / rate;
    const white = Math.random() - .5;
    last += .46 * (white - last);
    let value = noise * last * Math.exp(-t * 180);
    for (const [freq, weight, decay] of modes) {
      value += Math.sin(2 * Math.PI * freq * t) * weight * Math.exp(-t / decay);
    }
    data[i] = Math.min(1, t * 1200) * value;
  }
  return buffer;
}

function createEngine(volume) {
  const Audio = window.AudioContext || window.webkitAudioContext;
  const ctx = new Audio({ latencyHint: 'interactive' });
  const output = ctx.createGain();
  output.gain.value = volume;
  output.connect(ctx.destination);
  return { ctx, output, buffers: new Map() };
}

export default function useSound(volume) {
  const engine = useRef(null);
  const level = useRef(volume);
  useEffect(() => {
    level.current = volume;
    const bus = engine.current;
    if (bus) bus.output.gain.setTargetAtTime(volume, bus.ctx.currentTime, .008);
  }, [volume]);
  useEffect(() => () => {
    engine.current?.ctx.close().catch(() => {});
    engine.current = null;
  }, []);

  return useCallback((name, strength = 1, pitch = 1, pan = 0, preview = false) => {
    if ((!level.current && !preview) || document.hidden) return;
    try {
      const { ctx, output, buffers } = engine.current ||= createEngine(level.current || .45);
      if (ctx.state === 'suspended') ctx.resume().catch(() => {});
      if (!buffers.has(name)) buffers.set(name, sample(ctx, voices[name]));
      const src = ctx.createBufferSource();
      const gain = ctx.createGain();
      src.buffer = buffers.get(name);
      src.playbackRate.value = pitch;
      gain.gain.value = strength;
      src.connect(gain);
      if (pan && ctx.createStereoPanner) {
        const position = ctx.createStereoPanner();
        position.pan.value = pan;
        gain.connect(position).connect(output);
      } else gain.connect(output);
      src.start();
    } catch { /* WebView 禁用音频时仍能完成决策 */ }
  }, []);
}
