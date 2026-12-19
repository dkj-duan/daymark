import React, { useId, useImperativeHandle, useRef } from 'react';
import { DUR, wheelAngle, wheelIndexOf, wheelSpin } from './roll.js';
import { ring, ringWedgePath } from './svgBits.js';
import useMotion from './useMotion.js';

const colors = ['#2557bf', '#edf5ff', '#3c81ed', '#d6e8ff'];
const shorten = (text, n) => {
  const chars = Array.from(text);
  return chars.length <= n ? text : chars.slice(0, n-1).join('')+'…';
};

export default function WheelStage({ items, winner, trigger, onStart, onResult, play }) {
  const motion = useMotion(onStart);
  const id = useId().replace(/[^a-z0-9]/gi,'');
  const rotation = useRef(0);
  const disc = useRef(null);
  const needle = useRef(null);
  const count = items.length;
  const usable = count >= 2;
  const labels = usable ? items : ['选项一', '选项二'];
  const seg = 360 / labels.length;
  useImperativeHandle(trigger, () => () => {
    if (motion.active.current || !usable) return;
    const { from, rotation: to, index } = wheelSpin(count, rotation.current, { turns: 4 });
    let previous = wheelIndexOf(from, count);
    let pulse = -1;
    let sounded = -1;
    const captions = count <= 6 ? disc.current.querySelectorAll('text') : [];
    motion.start({
      duration: DUR.wheel,
      launch: instant => { if (!instant) play('wind'); },
      frame(u, instant) {
        const angle = wheelAngle(u, from, to);
        const now = wheelIndexOf(angle, count);
        if (previous !== now && !instant) {
          pulse = u;
          previous = now;
          if ((u-sounded) * DUR.wheel > 34) {
            play('click', .59 + .32*u, 1.36-.45*u);
            sounded = u;
          }
        }
        const t = (u-pulse)*DUR.wheel/100;
        const kick = !instant && t < 1 ? -15*Math.sin(t*Math.PI)*(1-t) : 0;
        // 少量选项保持水平阅读，密集盘面沿半径排字。
        captions.forEach((node, i) => {
          node.setAttribute('transform', `rotate(${-angle-(i+.5)*seg} 200 94)`);
        });
        needle.current.setAttribute('transform', `rotate(${kick} 200 21)`);
        disc.current.setAttribute('transform', `rotate(${angle} 200 200)`);
      },
      done() {
        rotation.current = to % 360;
        play('chime', .82);
        onResult({ kind: 'wheel', index, label: items[index], count });
      },
    });
  });

  const metal = `url(#${id}ring)`;
  return (
    <svg viewBox="0 0 400 400" className="dc-wheel" aria-hidden style={{opacity: usable ? 1 : .55}}>
      <defs>
        <linearGradient id={id+'ring'} x1=".1" y1=".05" x2=".9" y2=".88">
          {['#899cb8','#fcfdff','#b0c3df','#fff','#9baeca','#e7f0ff'].map((color,i) =>
            <stop key={i} offset={i/5} stopColor={color} />)}
        </linearGradient>
        <radialGradient id={id+'shade'}>
          <stop offset=".18" stopColor="#092d78" stopOpacity=".23" />
          <stop offset=".36" stopColor="#fff" stopOpacity=".08" />
          <stop offset=".93" stopColor="#fff" stopOpacity="0" />
          <stop offset="1" stopColor="#113167" stopOpacity=".23" />
        </radialGradient>
      </defs>
      <circle cx="200" cy="204" r="188" fill="#7188ae" />
      <circle cx="200" cy="200" r="188" fill={metal} stroke="#a3b7d3" />
      <circle cx="200" cy="200" r="181" fill="#173873" stroke="#fff" />
      <g ref={disc}>
        {ring(72, (a, i) => <circle key={a} transform={`rotate(${a} 200 200)`} cx="200" cy="26"
          r={i%3 ? 1.2 : 2.5} fill={i%3 ? '#99bdfc' : 'white'} />)}
        <circle cx="200" cy="200" r="168" fill={metal} />
        {labels.map((label, i) => {
          const mid = (i+.5)*seg;
          const fill = count%2 && i === count-1 ? '#5087cc' : colors[i%4];
          const active = winner === i;
          const fontSize = count > 10 ? 15 : count <= 6 && Array.from(label).length >= 4 ? 16 : 18;
          return (
            <g key={i}>
              <title>{label}</title>
              <path d={ringWedgePath(200,200,32,165,i*seg,(i+1)*seg)}
                stroke="#fff" strokeWidth={active ? 3 : 1} fill={active ? '#174bc5' : fill} />
              <g transform={`rotate(${mid} 200 200)`}>
                <text x="200" y="94" textAnchor="middle" dominantBaseline="central"
                  fontSize={fontSize} fontWeight="650" fill={i%2 && !active ? '#204897' : '#fff'}
                  transform={count > 6 ? 'rotate(90 200 94)' : `rotate(${-mid-rotation.current} 200 94)`}>
                  {shorten(label, count > 10 ? 7 : count > 6 ? 6 : count <= 4 ? 5 : 4)}
                </text>
                <circle cx="200" cy="47" r={active ? 5 : 3.2} fill={active ? '#fff' : metal} />
              </g>
            </g>
          );
        })}
        <circle cx="200" cy="200" r="166" fill={`url(#${id}shade)`} />
      </g>
      <circle cx="200" cy="203" r="44" fill="#0d275f" fillOpacity=".26" />
      <circle cx="200" cy="200" r="43" fill={metal} stroke="#fff" />
      <circle cx="200" cy="200" r="35" fill="#fff" stroke="#9eb3d1" />
      <text x="200" y="200" textAnchor="middle" dominantBaseline="central" fill="#2557bf" fontSize="24" fontWeight="750">转</text>
      <g ref={needle}>
        <path d="M184 23a16 16 0 1 1 32 0q0 6-16 36-16-30-16-36Z" fill="#173873" stroke="#fff" strokeWidth="3" />
        <circle cx="200" cy="22" r="8" fill={metal} />
        <circle cx="200" cy="22" r="3" fill="#4468a3" />
      </g>
    </svg>
  );
}
