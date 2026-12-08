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

const MOD_ORDER = ['ctrl', 'alt', 'shift', 'win'];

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
  if (k === 'arrowup') return 'up';
  if (k === 'arrowright') return 'right';
  if (k === 'arrowdown') return 'down';
  if (['-', '=', '[', ']', '\\', ';', "'", ',', '.', '/', '`'].includes(k)) return k;
  if (/^[a-z0-9]$/i.test(k)) return k;
  return null;
}

function currentMods(e) {
  const m = new Set();
  if (e.ctrlKey || e.controlKey) m.add('ctrl');
  if (e.altKey) m.add('alt');
  if (e.shiftKey) m.add('shift');
  if (e.metaKey) m.add('win');
  return m;
}

function orderMods(mods) {
  const set = mods instanceof Set ? mods : new Set(mods || []);
  return MOD_ORDER.filter((m) => set.has(m));
}

function modifierTokenFromEvent(e) {
  return MOD_KEYS[e.key] || MOD_KEYS[e.code]
    || (['Control', 'Shift', 'Alt', 'Meta'].includes(e.key) ? null : null);
}

export function prettyHotkey(combo) {
  if (!combo) return '';
  const dm = String(combo).trim().toLowerCase().match(/^double[-_](ctrl|alt|shift|win)$/);
  if (dm) {
    const labels = { ctrl: 'Ctrl', alt: 'Alt', shift: 'Shift', win: 'Win' };
    return `双击 ${labels[dm[1]]}`;
  }
  const parts = String(combo).split('+').filter(Boolean);
  const labels = { ctrl: 'Ctrl', alt: 'Alt', shift: 'Shift', win: 'Win' };
  return parts.map((p) => labels[p] || p.toUpperCase()).join(' + ');
}

function isModifierOnly(e) {
  return !!(MOD_KEYS[e.key] || MOD_KEYS[e.code]
    || ['Control', 'ControlLeft', 'ControlRight', 'Shift', 'Alt', 'Meta',
      'ShiftLeft', 'ShiftRight', 'AltLeft', 'AltRight', 'MetaLeft', 'MetaRight',
      'OSLeft', 'OSRight'].includes(e.code)
    || ['Control', 'Shift', 'Alt', 'Meta'].includes(e.key));
}

function resolveModifierToken(e) {
  const code = e.code || '';
  if (code.startsWith('Control') || e.key === 'Control' || MOD_KEYS[e.key] === 'ctrl') return 'ctrl';
  if (code.startsWith('Alt') || e.key === 'Alt' || MOD_KEYS[e.key] === 'alt') return 'alt';
  if (code.startsWith('Shift') || e.key === 'Shift' || MOD_KEYS[e.key] === 'shift') return 'shift';
  if (code.startsWith('Meta') || code.startsWith('OS') || e.key === 'Meta' || MOD_KEYS[e.key] === 'win') return 'win';
  return MOD_KEYS[e.key] || MOD_KEYS[e.code] || null;
}

/**
 * 热键录入：组合键可叠加修饰键（Ctrl 按住再按 Alt 不会顶掉 Ctrl），
 * 支持 Ctrl+Alt+D、F9 / A 单键，以及双击修饰键（double-ctrl 等）。
 * 值格式与后端一致：小写 + 号连接
 */

/* 双击录入窗口必须与运行时一致（后端 hotkey.DOUBLE_TAP_WINDOW_MS = 300）：
   录入给 600ms 会让用户用 ~500ms 的慢双击录出一个 double-*，而桌面端跑起来
   只认 300ms，于是「录了却按不出来」。两边同步改。 */
const DOUBLE_WINDOW_MS = 300;

export default function HotkeyInput({ value, onChange, disabled, width = 220, compact = false }) {
  const [recording, setRecording] = useState(false);
  const [draft, setDraft] = useState(null); // { mods: [], key: null }
  const boxRef = useRef(null);
  const heldModsRef = useRef(new Set());   // 当前按住的修饰键
  const tapRef = useRef(null);             // 双击检测 { token, downAt, released }

  useEffect(() => {
    if (!recording) return undefined;

    const finish = (combo) => {
      heldModsRef.current.clear();
      tapRef.current = null;
      setDraft(null);
      setRecording(false);
      onChange?.(combo);
      boxRef.current?.blur();
    };

    const onDown = (e) => {
      e.preventDefault();
      e.stopPropagation();
      if (e.repeat) return;

      if (isModifierOnly(e)) {
        const token = resolveModifierToken(e);
        if (!token) return;
        const now = Date.now();
        const held = heldModsRef.current;
        const tap = tapRef.current;

        // 双击：当前没有其它修饰键按住，且同一键「按下-抬起-再按下」
        if (held.size === 0 && tap && tap.token === token && tap.released
            && now - tap.downAt <= DOUBLE_WINDOW_MS) {
          finish(`double-${token}`);
          return;
        }

        // 叠加修饰键，不覆盖已按住的
        held.add(token);
        tapRef.current = { token, downAt: now, released: false };
        setDraft({ mods: orderMods(held), key: null });
        return;
      }

      // 非修饰键：主键落下即完成；修饰以事件 + 本地按住集合的并集为准
      tapRef.current = null;
      const token = keyToken(e);
      if (!token) return;
      const fromEvent = currentMods(e);
      const union = new Set([...fromEvent, ...heldModsRef.current]);
      const mods = orderMods(union);
      if (!mods.length) {
        // 单键（F9 / A 等）
        finish(token);
        return;
      }
      finish([...mods, token].join('+'));
    };

    const onUp = (e) => {
      const token = resolveModifierToken(e);
      if (!token) return;
      const tap = tapRef.current;
      if (tap && tap.token === token) tap.released = true;
      // 还按着别的修饰键时，不把这次抬起当成双击序列
      if (heldModsRef.current.size > 1) tapRef.current = null;
      heldModsRef.current.delete(token);
      // 松开后仍显示已录下的修饰键，便于继续按主键
      if (heldModsRef.current.size) {
        setDraft({ mods: orderMods(heldModsRef.current), key: null });
      }
    };

    const onBlur = () => {
      heldModsRef.current.clear();
      tapRef.current = null;
      setDraft(null);
      setRecording(false);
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
    heldModsRef.current = new Set();
    tapRef.current = null;
    setRecording(true);
    setDraft({ mods: [], key: null });
    boxRef.current?.focus();
  };

  const stop = () => {
    heldModsRef.current = new Set();
    tapRef.current = null;
    setRecording(false);
    setDraft(null);
  };

  const display = recording
    ? (draft?.mods?.length
      ? `${prettyHotkey(draft.mods.join('+'))} + …`
      : '请按下按键…')
    : (value ? prettyHotkey(value) : '未设置');

  return (
    <div className={`hotkey-field${compact ? ' compact' : ''}`} style={{ width }}>
      <div
        ref={boxRef}
        role="textbox"
        tabIndex={recording ? -1 : 0}
        aria-label="热键录制"
        className={`hotkey-capture${recording ? ' recording' : ''}${disabled ? ' disabled' : ''}`}
        onClick={start}
        onKeyDown={(e) => {
          if (recording) e.preventDefault();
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
          ? '按住 Ctrl 再按 Alt 再按字母（如 Ctrl+Alt+H）；也可单键 F9，或快速双击 Ctrl'
          : (value ? `当前 ${prettyHotkey(value)} · 点击重新录制` : '点击方框录入，支持组合键 / 单键 / 双击修饰键')}
      </div>
    </div>
  );
}
