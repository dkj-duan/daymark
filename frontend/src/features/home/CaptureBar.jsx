import React from 'react';
import {
  CheckSquareOutlined, InboxOutlined, SendOutlined,
} from '@ant-design/icons';

const MODES = [
  {
    key: 'manual',
    label: '随手记',
    icon: SendOutlined,
    placeholder: '随手记一笔今天的工作，回车写入日报…',
    btn: '记一笔',
  },
  {
    key: 'todo',
    label: '待办',
    icon: CheckSquareOutlined,
    placeholder: '快速创建待办（默认今天 18:00 截止），回车添加…',
    btn: '加待办',
  },
  {
    key: 'inbox',
    label: '收件',
    icon: InboxOutlined,
    placeholder: '暂存一条灵感或片段到收件箱，稍后再整理…',
    btn: '先收下',
  },
];

export default function CaptureBar({
  mode,
  onModeChange,
  value,
  onChange,
  onSubmit,
  saving,
  todayCount,
  inputRef,
  defaultDueLabel,
}) {
  const cur = MODES.find((m) => m.key === mode) || MODES[0];
  const hint = mode === 'manual'
    ? (todayCount > 0 ? `今日已记 ${todayCount} 条` : '今天还没记录')
    : mode === 'todo'
      ? `截止 ${defaultDueLabel}`
      : '统一收件箱';

  return (
    <div
      className={`hm-capture mode-${mode} hm-enter${value ? ' on' : ''}`}
      style={{ '--d': '45ms' }}
    >
      <div className="hm-cap-seg" role="tablist" aria-label="捕捉类型">
        {MODES.map((m) => {
          const MIcon = m.icon;
          const active = m.key === mode;
          return (
            <button
              key={m.key}
              type="button"
              role="tab"
              aria-selected={active}
              className={`hm-cap-tab mode-${m.key}${active ? ' active' : ''}`}
              onClick={() => {
                onModeChange(m.key);
                inputRef?.current?.focus();
              }}
            >
              <MIcon />
              <span>{m.label}</span>
            </button>
          );
        })}
      </div>

      <input
        ref={inputRef}
        className="hm-cap-input"
        value={value}
        onChange={(e) => {
          const next = e.target.value;
          if (/^\/(todo|待办)\s+/i.test(next)) {
            onModeChange('todo');
            onChange(next.replace(/^\/(todo|待办)\s+/i, ''));
            return;
          }
          if (/^\/(inbox|收件)\s+/i.test(next)) {
            onModeChange('inbox');
            onChange(next.replace(/^\/(inbox|收件)\s+/i, ''));
            return;
          }
          if (/^\/(daily|日报)\s+/i.test(next)) {
            onModeChange('manual');
            onChange(next.replace(/^\/(daily|日报)\s+/i, ''));
            return;
          }
          onChange(next);
        }}
        onKeyDown={(e) => {
          if (e.key === 'Enter' && !e.shiftKey && !e.nativeEvent.isComposing) {
            e.preventDefault();
            onSubmit();
          }
        }}
        placeholder={`${cur.placeholder}（支持 /todo /inbox 切换）`}
        maxLength={mode === 'todo' ? 200 : 2000}
      />

      <span className="hm-cap-hint">{hint}</span>
      <button
        type="button"
        className="hm-btn primary sm"
        disabled={!value.trim() || saving}
        onClick={onSubmit}
      >
        {saving ? '提交中…' : cur.btn}
      </button>
    </div>
  );
}
