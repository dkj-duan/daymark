/**
 * 极简模拟表盘 + 滚轮数字时钟（方案 B，Mac 桌面组件风，首页日期徽章用）。
 *
 * 左侧 38×38 SVG 模拟小表盘（时针/分针稳重，主色秒针带轻弹机械感，
 * 秒针角度单调累加，59→0 顺时针连续跨越，不倒转）；
 * 右侧 HH:mm 沿用双层竖向滚轮数字，仅在数值变化时平滑滚动。
 */
import React, { useEffect, useRef, useState } from 'react';
import dayjs from 'dayjs';

const pad = (n) => String(n).padStart(2, '0');
const TICKS = Array.from({ length: 12 }, (_, i) => i);

function RollDigit({ value }) {
  const prevRef = useRef(value);
  const [state, setState] = useState({ curr: value, prev: null, tick: 0 });

  useEffect(() => {
    if (value !== prevRef.current) {
      const old = prevRef.current;
      prevRef.current = value;
      setState((s) => ({ curr: value, prev: old, tick: s.tick + 1 }));
    }
  }, [value]);

  return (
    <span className="fc-reel fc-reel-lg" aria-hidden="true">
      {state.prev !== null && (
        <span className="fc-glyph fc-out" key={`o-${state.tick}`}>
          {state.prev}
        </span>
      )}
      <span
        className={`fc-glyph${state.tick > 0 ? ' fc-in' : ''}`}
        key={`i-${state.tick}`}
      >
        {state.curr}
      </span>
    </span>
  );
}

function RollPair({ value }) {
  const digits = pad(value).split('');
  return (
    <span className="fc-pair">
      <RollDigit value={digits[0]} />
      <RollDigit value={digits[1]} />
    </span>
  );
}

function AnalogDial({ hour, minute, second, secDeg }) {
  const minDeg = minute * 6 + second * 0.1;
  const hourDeg = (hour % 12) * 30 + minute * 0.5;
  return (
    <svg className="fc-dial" viewBox="0 0 40 40" width="38" height="38" aria-hidden="true">
      <circle className="fc-dial-face" cx="20" cy="20" r="18.5" />
      {TICKS.map((i) => {
        const major = i % 3 === 0;
        return (
          <line
            key={i}
            className={major ? 'fc-dial-tick is-major' : 'fc-dial-tick'}
            x1="20"
            y1={major ? '3.5' : '4.2'}
            x2="20"
            y2={major ? '6.6' : '5.9'}
            transform={`rotate(${i * 30} 20 20)`}
          />
        );
      })}
      <line
        className="fc-hand fc-hand-hr"
        x1="20"
        y1="20"
        x2="20"
        y2="11.2"
        style={{ transform: `rotate(${hourDeg}deg)` }}
      />
      <line
        className="fc-hand fc-hand-min"
        x1="20"
        y1="20"
        x2="20"
        y2="7.8"
        style={{ transform: `rotate(${minDeg}deg)` }}
      />
      <line
        className="fc-hand fc-hand-sec"
        x1="20"
        y1="24"
        x2="20"
        y2="6.2"
        style={{ transform: `rotate(${secDeg}deg)` }}
      />
      <circle className="fc-dial-hub" cx="20" cy="20" r="1.9" />
      <circle className="fc-dial-pin" cx="20" cy="20" r="0.9" />
    </svg>
  );
}

export default function FlipClock({ className = '' }) {
  const [now, setNow] = useState(() => dayjs());
  // 累积角度，确保 59→0 秒针顺时针跨过 12 点而不倒转 354°
  const secDegRef = useRef(now.second() * 6);
  const lastSecRef = useRef(now.second());

  useEffect(() => {
    const t = setInterval(() => {
      const next = dayjs();
      const s = next.second();
      const delta = (s - lastSecRef.current + 60) % 60;
      if (delta > 0) {
        secDegRef.current += delta * 6;
        lastSecRef.current = s;
      }
      setNow(next);
    }, 1000);
    return () => clearInterval(t);
  }, []);

  const h = now.hour();
  const m = now.minute();
  const s = now.second();
  const text = `${pad(h)}:${pad(m)}:${pad(s)}`;

  return (
    <div className={`fc fc-dial-mode${className ? ` ${className}` : ''}`} role="timer" aria-label={`当前时间 ${text}`}>
      <AnalogDial hour={h} minute={m} second={s} secDeg={secDegRef.current} />
      <div className="fc-digital">
        <RollPair value={h} />
        <span className="fc-colon" aria-hidden="true">:</span>
        <RollPair value={m} />
      </div>
    </div>
  );
}
