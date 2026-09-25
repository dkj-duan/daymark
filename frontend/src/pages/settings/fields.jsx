import React from 'react';
import { Switch } from 'antd';
import HotkeyInput from '../../HotkeyInput.jsx';

/* 标签在上、控件在下 —— 比左标签更适合复杂表单 */
function Field({ label, hint, children, wide }) {
  return (
    <div className={`set-field${wide ? ' wide' : ''}`}>
      <div className="sf-label">{label}</div>
      {hint && <div className="sf-hint">{hint}</div>}
      <div className="sf-control">{children}</div>
    </div>
  );
}

function FieldSwitch({ checked, onChange, disabled, note }) {
  return (
    <div className="sf-switch-row">
      <Switch checked={checked} onChange={onChange} disabled={disabled} />
      {note && <span className="sf-switch-note">{note}</span>}
    </div>
  );
}

function PanelHead({ icon, color, title, desc }) {
  return (
    <div className="set-panel-head">
      <span className={`ico ${color}`}>{icon}</span>
      <div>
        <div className="set-panel-title">{title}</div>
        <div className="set-panel-desc">{desc}</div>
      </div>
    </div>
  );
}

/* 合并后的分区内再用小标题切块，避免多个话题混成一张长列表 */
function GroupHead({ title, desc }) {
  return (
    <div className="set-group">
      <div className="sg-title">{title}</div>
      {desc && <div className="sg-desc">{desc}</div>}
    </div>
  );
}

function HotkeyRow({ label, hint, enabled, combo, defaultCombo, onEnabled, onCombo, width = 280, busy }) {
  return (
    <div className="hotkey-row">
      <div className="hotkey-row-label">
        <div className="hotkey-row-title">{label}</div>
        {hint && <div className="hotkey-row-hint">{hint}</div>}
      </div>
      <div className="hotkey-row-ctrl">
        <Switch
          size="small"
          checked={enabled !== false}
          disabled={busy}
          onChange={(v) => onEnabled(!!v)}
        />
        <HotkeyInput
          value={combo ?? defaultCombo}
          onChange={(v) => onCombo(v || defaultCombo)}
          disabled={enabled === false || busy}
          width={width}
        />
        {busy && <span style={{ fontSize: 12, color: 'var(--text3)' }}>保存中…</span>}
      </div>
    </div>
  );
}

export { Field, FieldSwitch, PanelHead, GroupHead, HotkeyRow };
