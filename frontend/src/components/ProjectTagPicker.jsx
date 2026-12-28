import React, { useEffect, useState } from 'react';
import { App as AntApp, Checkbox, Popover, Select, Tooltip } from 'antd';
import { CloseOutlined, FolderOutlined, PlusOutlined } from '@ant-design/icons';
import { api } from '../lib/api.js';
import './ProjectTagPicker.css';

let _projectsCache = null;
let _projectsFetchedAt = 0;
let _projectsPromise = null;

/** 拉取项目列表（带 30 秒短缓存，避免切条时重复打接口）。 */
export async function fetchProjectsList(force = false) {
  const now = Date.now();
  if (!force && _projectsCache && now - _projectsFetchedAt < 30_000) {
    return _projectsCache;
  }
  if (!force && _projectsPromise) return _projectsPromise;
  _projectsPromise = api('GET', '/api/report/projects')
    .then((d) => {
      _projectsCache = (d?.projects || []).map((p) => ({
        id: p.id,
        name: p.name,
        category: p.category || 'work',
      }));
      _projectsFetchedAt = Date.now();
      return _projectsCache;
    })
    .catch(() => _projectsCache || [])
    .finally(() => { _projectsPromise = null; });
  return _projectsPromise;
}

export async function fetchEntityProjectIds(kind, entityId) {
  if (!kind || entityId == null || entityId === '') return [];
  const q = new URLSearchParams({ kind, id: String(entityId) });
  const d = await api('GET', `/api/projects/entity-links?${q.toString()}`);
  return d?.project_ids || [];
}

export async function saveEntityProjects(kind, entityId, projectIds) {
  if (!kind || entityId == null || entityId === '') return [];
  const d = await api('PUT', '/api/projects/entity-links', {
    kind,
    id: entityId,
    project_ids: (projectIds || []).map((x) => Number(x)).filter((n) => Number.isFinite(n) && n > 0),
  });
  return d?.project_ids || [];
}

/**
 * 全站通用项目标签选择器：
 * - mode="pills"（默认，适合笔记元信息条 / 开发日志顶栏）：展示已打项目胶囊（点击直达项目视图）+ 「+ 项目」勾选浮层；
 * - mode="select"（适合待办详情面板 / 各类新建与编辑弹窗）：AntD 多选下拉，支持受控 value/onChange 或自动读写 entityId。
 */
export default function ProjectTagPicker({
  kind,
  entityId,
  value,
  onChange,
  mode = 'pills',
  size = 'small',
  placeholder = '关联所属项目（可选）',
  go,
  onChanged,
}) {
  const { message } = AntApp.useApp();
  const controlled = Array.isArray(value) && typeof onChange === 'function';
  const [projects, setProjects] = useState(() => _projectsCache || []);
  const [ids, setIds] = useState(() => (controlled ? value : []));
  const [saving, setSaving] = useState(false);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    let alive = true;
    fetchProjectsList().then((list) => { if (alive) setProjects(list); });
    return () => { alive = false; };
  }, []);

  useEffect(() => {
    if (controlled) {
      setIds(value);
      return undefined;
    }
    if (!kind || entityId == null || entityId === '') {
      setIds([]);
      return undefined;
    }
    let alive = true;
    fetchEntityProjectIds(kind, entityId)
      .then((list) => { if (alive) setIds(list); })
      .catch(() => { if (alive) setIds([]); });
    return () => { alive = false; };
  }, [controlled, value, kind, entityId]);

  const commit = async (nextIds) => {
    const clean = [...new Set((nextIds || []).map((x) => Number(x)).filter((n) => Number.isFinite(n) && n > 0))];
    if (controlled) {
      onChange(clean);
      return;
    }
    if (!kind || entityId == null || entityId === '') return;
    const prev = ids;
    setIds(clean);
    setSaving(true);
    try {
      const saved = await saveEntityProjects(kind, entityId, clean);
      setIds(saved);
      onChanged?.(saved);
    } catch (e) {
      setIds(prev);
      message.error(e.message || '更新所属项目失败');
    } finally {
      setSaving(false);
    }
  };

  const selectedProjects = projects.filter((p) => ids.includes(p.id));
  const jumpToProject = (pid) => {
    const href = `#/git?view=project&project_id=${pid}`;
    if (typeof go === 'function') go(href);
    else window.location.hash = href;
  };

  const removeOne = (pid, e) => {
    e?.stopPropagation?.();
    commit(ids.filter((x) => Number(x) !== Number(pid)));
  };

  if (mode === 'select') {
    return (
      <div className="proj-tag-select-wrap">
        <Select
          mode="multiple"
          size={size}
          style={{ width: '100%' }}
          value={ids}
          loading={saving}
          allowClear
          showSearch
          optionFilterProp="label"
          placeholder={projects.length ? placeholder : '暂未添加 Git 项目'}
          disabled={!projects.length}
          options={projects.map((p) => ({ value: p.id, label: p.name }))}
          onChange={(next) => commit(next || [])}
          onClear={() => commit([])}
          maxTagCount={4}
        />
        {!controlled && selectedProjects.length > 0 && (
          <div className="proj-tag-jump-row">
            {selectedProjects.map((p) => (
              <span key={p.id} className="proj-tag-pill">
                <Tooltip title={`打开「${p.name}」项目视图`}>
                  <button type="button" className="proj-tag-pill-main" onClick={() => jumpToProject(p.id)}>
                    <FolderOutlined /><span>{p.name}</span>
                  </button>
                </Tooltip>
                <Tooltip title={`取消关联「${p.name}」`}>
                  <button type="button" className="proj-tag-pill-x" disabled={saving}
                    aria-label={`取消关联 ${p.name}`} onClick={(e) => removeOne(p.id, e)}>
                    <CloseOutlined />
                  </button>
                </Tooltip>
              </span>
            ))}
          </div>
        )}
      </div>
    );
  }

  const popContent = (
    <div className="proj-tag-pop">
      <div className="proj-tag-pop-head">
        <span>归属项目</span>
        {ids.length > 0 && <small style={{ color: 'var(--text3)' }}>已选 {ids.length}</small>}
      </div>
      {!projects.length ? (
        <div className="proj-tag-pop-empty">还没有 Git 项目，前往「仓库」添加后即可打标签。</div>
      ) : (
        <div className="proj-tag-pop-list">
          {projects.map((p) => {
            const checked = ids.includes(p.id);
            return (
              <Checkbox
                key={p.id}
                checked={checked}
                disabled={saving}
                onChange={(e) => {
                  const next = e.target.checked
                    ? [...ids, p.id]
                    : ids.filter((x) => x !== p.id);
                  commit(next);
                }}
              >
                {p.name}
              </Checkbox>
            );
          })}
        </div>
      )}
    </div>
  );

  return (
    <span className="proj-tag-picker">
      {selectedProjects.map((p) => (
        <span key={p.id} className="proj-tag-pill">
          <Tooltip title={`点击进入「${p.name}」项目视图`}>
            <button type="button" className="proj-tag-pill-main" onClick={() => jumpToProject(p.id)}>
              <FolderOutlined /><span>{p.name}</span>
            </button>
          </Tooltip>
          <Tooltip title={`取消关联「${p.name}」`}>
            <button type="button" className="proj-tag-pill-x" disabled={saving}
              aria-label={`取消关联 ${p.name}`} onClick={(e) => removeOne(p.id, e)}>
              <CloseOutlined />
            </button>
          </Tooltip>
        </span>
      ))}
      <Popover trigger="click" open={open} onOpenChange={(v) => {
        setOpen(v);
        if (v) fetchProjectsList(true).then(setProjects);
      }} content={popContent} placement="bottomLeft">
        <button type="button" className="proj-tag-add" title="标记所属项目">
          <PlusOutlined />{selectedProjects.length ? '项目' : '关联项目'}
        </button>
      </Popover>
    </span>
  );
}
