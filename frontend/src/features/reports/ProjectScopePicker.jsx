import React, { useMemo, useState } from 'react';
import { Button, Checkbox, Popover } from 'antd';
import { FolderOpenOutlined, TeamOutlined, UserOutlined } from '@ant-design/icons';

function sameSet(a, b) {
  if (a.size !== b.size) return false;
  for (const v of a) if (!b.has(v)) return false;
  return true;
}

function resolveSelected(value, projects) {
  const mode = value?.mode || 'work';
  if (mode === 'custom') {
    return new Set((value?.project_ids || []).map(Number).filter((x) => !Number.isNaN(x)));
  }
  if (mode === 'all') return new Set(projects.map((p) => p.id));
  return new Set(projects.filter((p) => (p.category || 'work') !== 'personal').map((p) => p.id));
}

function modeFor(selected, projects) {
  const all = new Set(projects.map((p) => p.id));
  const work = new Set(projects.filter((p) => (p.category || 'work') !== 'personal').map((p) => p.id));
  if (sameSet(selected, all)) return { mode: 'all', project_ids: [...selected].sort((a, b) => a - b) };
  if (sameSet(selected, work)) return { mode: 'work', project_ids: [] };
  return { mode: 'custom', project_ids: [...selected].sort((a, b) => a - b) };
}

export default function ProjectScopePicker({ projects = [], value, onChange, dirty = false }) {
  const [open, setOpen] = useState(false);
  const work = useMemo(
    () => projects.filter((p) => (p.category || 'work') !== 'personal'),
    [projects]);
  const personal = useMemo(
    () => projects.filter((p) => (p.category || 'work') === 'personal'),
    [projects]);
  const selected = useMemo(() => resolveSelected(value, projects), [value, projects]);

  const personalSelected = personal.some((p) => selected.has(p.id));
  const mode = value?.mode || 'work';
  let label;
  if (!projects.length) label = '仅手动记录';
  else if (mode === 'all') label = `全部项目（${projects.length}，含个人）`;
  else if (mode === 'custom') {
    label = `自选 ${selected.size} 项${personalSelected ? ' · 含个人' : ''}`;
  } else label = `全部工作项目（${work.length}）`;

  const apply = (next) => onChange?.(next);

  const toggle = (pid, checked) => {
    const next = new Set(selected);
    if (checked) next.add(pid);
    else next.delete(pid);
    apply(modeFor(next, projects));
  };

  const content = (
    <div className="scope-pop">
      <div className="scope-pop-head">
        <span>生成范围</span>
        <span className="scope-pop-hint">个人项目仅手动可选</span>
      </div>
      {!projects.length ? (
        <div className="scope-pop-empty">
          还没有 Git 项目。自动报告只会包含手动记录。
          <button type="button" className="card-link" onClick={() => { setOpen(false); location.hash = '#/git'; }}>
            去 Git 页添加
          </button>
        </div>
      ) : (
        <div className="scope-pop-list">
          {work.length > 0 && <div className="scope-pop-sec">工作项目</div>}
          {work.map((p) => (
            <label key={p.id} className="scope-pop-row">
              <Checkbox
                checked={selected.has(p.id)}
                onChange={(e) => toggle(p.id, e.target.checked)}
              />
              <span className="scope-pop-name" title={p.path}>{p.name}</span>
            </label>
          ))}
          {personal.length > 0 && <div className="scope-pop-sec">个人项目</div>}
          {personal.map((p) => (
            <label key={p.id} className="scope-pop-row">
              <Checkbox
                checked={selected.has(p.id)}
                onChange={(e) => toggle(p.id, e.target.checked)}
              />
              <span className="scope-pop-name" title={p.path}>{p.name}</span>
              <span className="scope-personal-tag">个人</span>
            </label>
          ))}
        </div>
      )}
      <div className="scope-pop-note">未归属项目的手动记录始终计入。</div>
      <div className="scope-pop-foot">
        <Button size="small" type="text" icon={<FolderOpenOutlined />}
                onClick={() => apply({ mode: 'work', project_ids: [] })}>
          全选工作
        </Button>
        <Button size="small" type="text" icon={<TeamOutlined />}
                onClick={() => apply({ mode: 'all', project_ids: [] })}>
          全选
        </Button>
        <Button size="small" type="text"
                onClick={() => apply({ mode: 'custom', project_ids: [] })}>
          清空
        </Button>
        <span className="scope-pop-gap" />
        <Button size="small" type="primary" onClick={() => setOpen(false)}>完成</Button>
      </div>
    </div>
  );

  return (
    <Popover
      open={open}
      onOpenChange={setOpen}
      trigger="click"
      placement="bottomLeft"
      content={content}
      overlayClassName="scope-popover"
    >
      <button type="button" className={`report-scope${dirty ? ' dirty' : ''}`}
              title={dirty ? '范围已改动，重新生成后生效' : '设置本次生成包含哪些项目'}>
        {personalSelected ? <UserOutlined /> : <FolderOpenOutlined />}
        <span>{label}</span>
        <span className="report-scope-caret">▾</span>
        {dirty && <i className="report-scope-dot" aria-hidden="true" />}
      </button>
    </Popover>
  );
}
