import React, { useEffect, useRef, useState } from 'react';
import { Button, Tooltip } from 'antd';
import { ClearOutlined, ThunderboltOutlined } from '@ant-design/icons';

const MOD_KEYS = {
  Control: 'ctrl',
  Ctrl: 'ctrl',
  Shift: 'shift',
  Alt: 'alt',
  Meta: 'win',
  OS: 'win',
};

/* 浏览器/系统 → 存储用的热键片段 */
function keyToken(e) {
  const code = e.code || '';
  const key = e.key || '';

  if (code.startsWith('Key') && code.length === 4) return code.slice(3).toLowerCase();
  if (code.startsWith('Digit') && code.length === 6) return code.slice(5);
  if (code.startsWith('Numpad') && /\d/.test(key)) return key;
  if (/^F([1-9]|1[0-9]|2[0-4])$/.test(key)) return key.toLowerCase();

  const k = key.toLowerCase();
  if (k === ' ' || k === 'spacebar' || code === 'Space') return 'space';
  if (k === 'enter' || k === 'return') return 'enter';
  if (k === 'escape' || k === 'esc') return 'esc';
  if (k === 'tab') return 'tab';
  if (k === 'backspace') return 'backspace';
  if (k === 'delete' || k === 'del') return 'delete';
  if (k === 'insert' || k === 'ins') return 'insert';
  if (k === 'home') return 'home';
  if (k === 'end') return 'end';
  if (k === 'pageup') return 'pageup';
  if (k === 'pagedown') return 'pagedown';
  if (k === 'arrowleft') return 'left';
  if (k === 'arrowright') return 'right';
  if (k === 'arrowup') return 'up';
  if (k === 'arrowdown') return 'down';
  if (k === '-' || k === '-') return '-';
  if (k === '=' || k === '=') return '=';
  if (k === '[' || k === '[') return '[';
  if (k === ']' || k === ']') return ']';
  if (k === '\\' || k === '\\') return '\\';
  if (k === ';' || k === ';') return ';';
  if (k === "'" || k === "'") return "'";
  if (k === ',' || k === ',') return ',';
  if (k === '.' || k === '.') return '.';
  if (k === '/' || k === '/') return '/';
  if (k === '`' || k === '`') return '`';
  if (/^[a-z0-9]$/i.test(k)) return k;
  return null;
}

function currentMods(e) {
  const m = [];
  if (e.ctrlKey || e.controlKey) m.push('ctrl');
  if (e.altKey) m.push('alt');
  if (e.shiftKey) m.push('shift');
  if (e.metaKey) m.push('win');
  return m;
}

function modsFromToken(token) {
  return MOD_KEYS[token] || null;
}

export function prettyHotkey(combo) {
  if (!combo) return '';
  const parts = String(combo).split('+').filter(Boolean);
  const labels = { ctrl: 'Ctrl', alt: 'Alt', shift: 'Shift', win: 'Win' };
  return parts.map((p) => labels[p] || p.toUpperCase()).join(' + ');
}

function isModifierOnly(e) {
  return MOD_KEYS[e.key] || MOD_KEYS[e.code] || ['Control', 'Shift', 'Alt', 'Meta'].includes(e.key);
}

/**
 * 热键录入：点击后监听键盘，支持 Ctrl+Alt+D 等组合键，也支持 F9 / A 等单键。
 * 值格式与后端一致：小写 + 号连接，如 ctrl+alt+d / f9 / a
 */
export default function HotkeyInput({ value, onChange, disabled, width = 220 }) {
  const [recording, setRecording] = useState(false);
  const [draft, setDraft] = useState(null); // { mods: [], key: null }
  const boxRef = useRef(null);

  useEffect(() => {
    if (!recording) return undefined;
    const onDown = (e) => {
      e.preventDefault();
      e.stopPropagation();
      if (e.repeat) return;

      // 只按修饰键：继续等待主键
      if (isModifierOnly(e)) {
        setDraft({ mods: currentMods(e), key: null });
        return;
      }

      const token = keyToken(e);
      if (!token) return;

      const mods = currentMods(e);
      // 主键落下即完成（单键也可）
      const combo = [...mods, token].join('+');
      setRecording(false);
      setDraft(null);
      onChange?.(combo);
      boxRef.current?.blur();
    };

    const onUp = (e) => {
      // 修饰键抬起时若正在录且只有修饰键，不提交
      e.preventDefault?.();
    };

    const onBlur = () => {
      // 窗口失焦时结束录制，避免卡在录制态
      setRecording(false);
      setDraft(null);
    };

    window.addEventListener('keydown', onDown, true);
    window.addEventListener('keyup', onUp, true);
    window.addEventListener('blur', onBlur);
    return () => {
      window.removeEventListener('keydown', onDown, true);
      window.removeEventListener('keyup', onUp, true);
      window.removeEventListener('blur', onBlur);
    };
  }, [recording, onChange]);

  const start = () => {
    if (disabled) return;
    setRecording(true);
    setDraft({ mods: [], key: null });
    boxRef.current?.focus();
  };

  const stop = () => {
    setRecording(false);
    setDraft(null);
  };

  const clear = (e) => {
    e.stopPropagation();
    stop();
    onChange?.('');
  };

  const display = recording
    ? (draft?.key
      ? prettyHotkey([...(draft.mods || []), draft.key].join('+'))
      : (draft?.mods?.length
        ? `${prettyHotkey(draft.mods.join('+'))} + …`
        : '请按下按键…'))
    : (value ? prettyHotkey(value) : '未设置');

  return (
    <div className="hotkey-field" style={{ width }}>
      <div
        ref={boxRef}
        role="textbox"
        tabIndex={recording ? -1 : 0}
        aria-label="热键录制"
        className={`hotkey-capture${recording ? ' recording' : ''}${disabled ? ' disabled' : ''}`}
        onClick={start}
        onKeyDown={(e) => {
          if (recording) e.preventDefault();
          // 键盘用户：Enter/空格也可进入录制
          if (!recording && !disabled && (e.key === 'Enter' || e.key === ' ')) {
            e.preventDefault();
            start();
          }
        }}
        title={disabled ? '请先启用全局热键' : '点击后按下键盘设置热键'}
      >
        <ThunderboltOutlined className="hotkey-ico" />
        <span className="hotkey-value">{display}</span>
        {recording && <span className="hotkey-dot" aria-hidden="true" />}
      </div>

      <div className="hotkey-actions">
        {recording ? (
          <Button size="small" onClick={stop}>取消录制</Button>
        ) : (
          <Tooltip title="清除热键">
            <Button
              size="small"
              type="text"
              icon={<ClearOutlined />}
              disabled={disabled || !value}
              onClick={(e) => { e.stopPropagation(); stop(); onChange?.(''); }}
              aria-label="清除热键"
            />
          </Tooltip>
        )}
      </div>

      <div className="hotkey-hint">
        {recording
          ? '按组合键（Ctrl+Alt+D）或单键（F9），松开前会自动生效'
          : (value ? `当前 ${prettyHotkey(value)} · 点击重新录制` : '点击方框录入，支持组合键或单键')}
      </div>
    </div>
  );
}
