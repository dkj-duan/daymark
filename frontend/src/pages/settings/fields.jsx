import React from 'react';
import { Switch } from 'antd';
import HotkeyInput from '../../components/HotkeyInput.jsx';

/* 标签在上、控件在下 —— 适合模板等复杂块；普通选项用 SettingRow */
function Field({ label, hint, children, wide }) {
  return (
    <div className={`set-field${wide ? ' wide' : ''}`}>
      <div className="sf-label">{label}</div>
      {hint && <div className="sf-hint">{hint}</div>}
      <div className="sf-control">{children}</div>
    </div>
  );
}

/**
 * 紧凑设置行：左标签 + 右控件（说明跟在控件下）。
 * 表单类选项统一用它，避免两列参差、提示抢整行。
 */
function SettingRow({ label, hint, children, htmlFor }) {
  return (
    <div className="set-row">
      <label className="sr-label" htmlFor={htmlFor}>{label}</label>
      <div className="sr-main">
        <div className="sr-control">{children}</div>
        {hint && <div className="sr-hint">{hint}</div>}
      </div>
    </div>
  );
}

function SettingRows({ children }) {
  return <div className="set-rows">{children}</div>;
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

/** 预设 chips：点选填入，统一视觉 */
function PresetChips({ items, onPick, activeKey }) {
  return (
    <div className="set-preset-row" role="list">
      {(items || []).map((it) => {
        const key = it.key || it.value || it.label;
        return (
          <button
            type="button"
            key={key}
            role="listitem"
            title={it.desc || it.label}
            className={`set-preset-chip${activeKey === key ? ' on' : ''}`}
            onClick={() => onPick(it)}
          >
            {it.label}
          </button>
        );
      })}
    </div>
  );
}

/**
 * 模板编辑块：标题 + 预设 chips + 等宽编辑区 + 操作行。
 * 记录类模板统一用它，避免每块自己拼控件导致布局乱。
 */
function TemplateBlock({
  title, hint, items, onPick, activeKey,
  value, onChange, placeholder, rows = 7,
  maxLength, actions, extra,
}) {
  return (
    <section className="set-block wide">
      <header className="set-block-head">
        <div className="sb-title">{title}</div>
        {hint && <div className="sb-hint">{hint}</div>}
      </header>
      {items && items.length > 0 && (
        <PresetChips items={items} onPick={onPick} activeKey={activeKey} />
      )}
      <textarea
        className="set-block-area tpl-textarea"
        rows={rows}
        maxLength={maxLength}
        value={value ?? ''}
        placeholder={placeholder}
        onChange={(e) => onChange && onChange(e.target.value)}
      />
      {(actions || extra) && (
        <footer className="set-block-foot">
          {actions}
          {extra}
        </footer>
      )}
    </section>
  );
}

export {
  Field, FieldSwitch, PanelHead, GroupHead, HotkeyRow,
  PresetChips, TemplateBlock, SettingRow, SettingRows,
};
