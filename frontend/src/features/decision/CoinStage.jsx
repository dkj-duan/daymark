import React, { useId, useImperativeHandle, useRef } from 'react';
import { COIN_HITS, DUR, coinNextRotation, coinPose, flipCoin } from './roll.js';
import { ring } from './svgBits.js';
import useMotion from './useMotion.js';

const R = 112;
const flutes = ring(64, (a) => ({
  width: 2 * R * Math.tan(Math.PI / 64) + .5,
  transform: `translate(-50%, -50%) rotate(${a}deg) translateY(-${R-.25}px) rotateX(90deg)`,
  opacity: .8 + .2 * Math.cos(a * Math.PI / 90),
}));

export function FaceMark({ back }) {
  return (
    <svg viewBox="0 0 32 32" fill="currentColor" aria-hidden="true">
      {back ? <>
        <path d="M22 22A12 12 0 0 1 10 5a12.2 12.2 0 1 0 17 16 11 11 0 0 1-5 1Z" />
        <path d="m21 4 1.5 5.5L28 11l-5.5 1.5L21 18l-1.5-5.5L14 11l5.5-1.5Z" />
      </> : <>
        <circle cx="16" cy="16" r="7" />
        {ring(12, (a, i) => <path key={a} transform={`rotate(${a} 16 16)`}
          d={`M16 6V${i % 3 ? 3 : 1.5}`} stroke="currentColor" strokeLinecap="round" strokeWidth="2" />)}
      </>}
    </svg>
  );
}

function CoinFace({ back, label }) {
  const id = useId().replace(/[^a-z0-9]/gi, '');
  const metal = `url(#${id}metal)`;
  const ink = back ? '#284d93' : '#f3f8ff';
  const count = Array.from(label).length;
  const size = Math.min(48, 133 / Math.max(1, count));
  return (
    <svg viewBox="0 0 224 224" className="dc-face-art" aria-hidden>
      <defs>
        <linearGradient id={id+'metal'} x1="12%" y1="4%" x2="90%" y2="95%">
          {['#768aa9','#f9fdff','#b4c6de','#fbfdff','#8ba2c4','#f4f9ff','#6980a5'].map((color,i) =>
            <stop key={i} offset={i/6} stopColor={color} />)}
        </linearGradient>
        <radialGradient id={id+'body'} cx=".34" cy=".18" r=".87">
          <stop stopColor={back ? '#ffffff' : '#518ffb'} />
          <stop offset=".65" stopColor={back ? '#e6efff' : '#2563e0'} />
          <stop offset="1" stopColor={back ? '#b1c7e9' : '#153d9b'} />
        </radialGradient>
      </defs>
      <circle cx="112" cy="112" r="111.5" fill={metal} stroke="#839bc1" />
      <circle cx="112" cy="112" r="109" fill="none" stroke="white" strokeOpacity=".8" />
      <circle cx="112" cy="112" r="105" stroke="#748db5" fill="none" />
      <circle cx="112" cy="112" r="101.5" fill={`url(#${id}body)`} stroke="#3d5886" strokeWidth="2" />
      {ring(100, (a, i) => <path key={i} transform={`rotate(${a} 112 112)`}
        d={i%5 ? 'M112 15v3' : 'M112 14v7'} stroke={ink} strokeOpacity=".8" strokeWidth={i%5 ? 1 : 1.6} />)}
      <circle cx="112" cy="112" r="87.5" stroke={ink} strokeWidth=".9" strokeOpacity=".62" fill="none" />
      <circle cx="112" cy="112" r="84" stroke={ink} strokeWidth=".45" strokeOpacity=".45" fill="none" />
      {[1,-1].map((sign) => <g key={sign} transform={`translate(112 112) scale(${sign} 1)`} fill={ink} opacity=".87">
        <path d="M-7 70Q-47 63-61 26" stroke={ink} strokeWidth="1" fill="none" />
        {Array.from({ length: 6 }, (_,i) =>
          <path key={i} transform={`rotate(${13+i*9})`} d="M0 69Q-6 64-12 65Q-9 70 0 69 M0 69Q-4 75-12 75Q-8 69 0 69" />)}
        <path d="M-58-46h33M-49-41h16" stroke={ink} strokeWidth=".9" />
      </g>)}
      <svg x="94" y="47" width="36" height="36" color={ink}><FaceMark back={back} /></svg>
      <path d="M112 169l3 7 7 3-7 3-3 7-3-7-7-3 7-3Z" fill={ink} />
      <g fontSize={size} fontWeight="800" textAnchor="middle" dominantBaseline="central">
        <text x="112" y="115" fill={back ? 'white' : '#103985'}>{label}</text>
        <text x="112" y="112.5" fill={ink}>{label}</text>
      </g>
    </svg>
  );
}

export default function CoinStage({ faces, trigger, onStart, onResult, play }) {
  const model = useRef(null);
  const shadow = useRef(null);
  const angle = useRef(0);
  const motion = useMotion(onStart);
  useImperativeHandle(trigger, () => () => {
    if (motion.active.current) return;
    const face = flipCoin();
    const from = angle.current;
    const to = coinNextRotation(from, face, { turns: 2 });
    let hit = 0;
    motion.start({
      duration: DUR.coin,
      launch: instant => play(instant ? 'silver' : 'flip'),
      frame(u, instant) {
        const p = coinPose(u, from, to);
        const lift = -p.h * 46 + p.press * 4;
        model.current.style.transform = `translate(${p.drift}px, ${lift}%) rotateZ(${p.bank}deg) rotateX(${p.spin-14}deg) rotateY(${p.rock}deg)`;
        model.current.style.setProperty('--shine', `${50 + 44 * Math.sin(p.spin*Math.PI/180)}%`);
        shadow.current.style.transform = `scale(${1-.45*p.h})`;
        shadow.current.style.opacity = 1-.7*p.h;
        while (!instant && u >= COIN_HITS[hit]) {
          play('silver', [.85, .43, .21][hit], 1+.09*hit);
          hit++;
        }
      },
      done() {
        angle.current = face * 180;
        onResult({ kind: 'coin', face, label: faces[face] });
      },
    });
  });

  return (
    <div className="dc-coin-wrap">
      <i ref={shadow} className="dc-shadow" />
      <div className="dc-coin" ref={model}>
        {faces.map((label, i) => <div key={i} className={`dc-coin-face dc-coin-${i ? 'back' : 'front'}`}>
          <CoinFace back={!!i} label={label} />
        </div>)}
        {flutes.map((style, i) => <i className="dc-flute" key={i} style={style} />)}
      </div>
    </div>
  );
}
