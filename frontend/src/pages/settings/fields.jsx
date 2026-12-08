import React, { useEffect, useState } from 'react';
import { Button, InputNumber, Select, Switch } from 'antd';
import { CheckOutlined, CloseOutlined } from '@ant-design/icons';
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

function SettingsSection({ title, description, children, className = '' }) {
  return (
    <section className={`settings-section${className ? ` ${className}` : ''}`}>
      {(title || description) && (
        <header className="settings-section-head">
          <div>
            {title && <h3>{title}</h3>}
            {description && <p>{description}</p>}
          </div>
        </header>
      )}
      <div className="settings-section-grid">{children}</div>
    </section>
  );
}

function SettingTile({ label, description, children, wide = false, className = '' }) {
  return (
    <article className={`settings-tile${wide ? ' wide' : ''}${className ? ` ${className}` : ''}`}>
      <header className="settings-tile-head">
        <b>{label}</b>
        {description && <span>{description}</span>}
      </header>
      <div className="settings-tile-control">{children}</div>
    </article>
  );
}

/** 固定范围优先选预设；只有选「自定义」后才展开数字编辑器。 */
function PresetNumber({ value, options, onChange, min, max, step = 1, suffix = '', disabled = false }) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState(Number(value) || min || 0);
  const numberValue = Number(value);
  const hasPreset = (options || []).some((option) => option.value === numberValue);

  useEffect(() => {
    if (!editing) setDraft(Number(value) || min || 0);
  }, [editing, min, value]);

  const startEditing = () => {
    setDraft(Number(value) || min || 0);
    setEditing(true);
  };
  const commit = () => {
    if (Number.isFinite(Number(draft))) onChange(Number(draft));
    setEditing(false);
  };

  if (editing || !hasPreset) {
    return (
      <div className="set-preset-number">
        {editing ? (
          <>
            <InputNumber size="small" className="set-preset-number-input" disabled={disabled}
              min={min} max={max} step={step} value={draft}
              onChange={(next) => setDraft(next)} />
            {suffix && <span className="sf-unit">{suffix}</span>}
            <Button size="small" type="text" icon={<CheckOutlined />} disabled={disabled}
              aria-label="应用自定义值" onClick={commit} />
            <Button size="small" type="text" icon={<CloseOutlined />} disabled={disabled}
              aria-label="取消自定义值" onClick={() => setEditing(false)} />
          </>
        ) : (
          <>
            <span className="set-preset-number-value">{numberValue}{suffix ? ` ${suffix}` : ''}</span>
            <Button size="small" type="link" disabled={disabled} onClick={startEditing}>编辑</Button>
          </>
        )}
      </div>
    );
  }

  return (
    <div className="set-preset-number">
      <Select size="small" className="set-preset-number-select"
        disabled={disabled}
        value={numberValue}
        options={[...(options || []), { value: '__custom_number__', label: '自定义…' }]}
        onChange={(next) => {
          if (next === '__custom_number__') startEditing();
          else onChange(next);
        }} />
      {suffix && <span className="sf-unit">{suffix}</span>}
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
          compact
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
  const [editing, setEditing] = useState(false);
  const currentText = value || placeholder || '';
  const matchedPreset = (items || []).find((item) => item.body === value);

  return (
    <section className="set-block wide">
      <header className="set-block-head">
        <div className="sb-title">{title}</div>
        {hint && <div className="sb-hint">{hint}</div>}
      </header>
      {editing ? (
        <>
          {items && items.length > 0 && (
            <PresetChips items={items} onPick={onPick} activeKey={activeKey} />
          )}
          <textarea
            autoFocus
            className="set-block-area tpl-textarea"
            rows={rows}
            maxLength={maxLength}
            value={value ?? ''}
            placeholder={placeholder}
            onChange={(e) => onChange && onChange(e.target.value)}
          />
          <footer className="set-block-foot">
            <div className="set-block-actions">{actions}{extra}</div>
            <Button size="small" type="primary" onClick={() => setEditing(false)}>完成</Button>
          </footer>
        </>
      ) : (
        <div className="set-template-summary">
          <div className="set-template-meta">
            <span>
              <b>{matchedPreset?.label || (value ? '自定义内容' : '使用内置模板')}</b>
              {matchedPreset?.desc && <small>{matchedPreset.desc}</small>}
            </span>
            <Button size="small" onClick={() => setEditing(true)}>编辑模板</Button>
          </div>
          <div className="set-template-preview">{currentText || '未设置内容'}</div>
        </div>
      )}
    </section>
  );
}

export {
  Field, FieldSwitch, PanelHead, GroupHead, HotkeyRow,
  PresetChips, PresetNumber, TemplateBlock, SettingRow, SettingRows,
  SettingsSection, SettingTile,
};
