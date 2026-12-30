/**
 * 全局 AI Copilot 写操作审批确认卡：
 * AI 提出的建待办 / 存笔记 / 存收件箱 / 记日报 / 完成待办均先在此展示，
 * 支持逐项勾选、按需微调标题/分组/截止日期，用户点击「确认执行」后才真正落库。
 */
import React, { useMemo, useState } from 'react';
import { App as AntApp, Button, Checkbox, Input } from 'antd';
import {
  ArrowRightOutlined, CheckCircleOutlined, CloseCircleOutlined,
  EditOutlined, SafetyCertificateOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';

const KIND_META = {
  create_todo: { label: '新建待办', tone: 'green' },
  create_note: { label: '新建笔记', tone: 'blue' },
  save_inbox: { label: '存入收件箱', tone: 'amber' },
  save_daily_entry: { label: '记入日报', tone: 'indigo' },
  complete_todo: { label: '完成待办', tone: 'teal' },
  create_countdown: { label: '新建倒数日', tone: 'purple' },
  trigger_auto_task: { label: '运行自动化', tone: 'rose' },
};

const PRIO_LABEL = { 0: '低优', 1: '中优', 2: '高优' };

export default function CopilotActionCard({
  proposals = [],
  proposalState = null,
  onUpdateState,
  onNavigate,
}) {
  const { message } = AntApp.useApp();
  const [drafts, setDrafts] = useState(() => proposals.map((p) => ({ ...p })));
  const [selected, setSelected] = useState(() => new Set(proposals.map((p) => p.id)));
  const [editingId, setEditingId] = useState(null);
  const [expandedBody, setExpandedBody] = useState({});
  const [running, setRunning] = useState(false);

  // 如果流式追加了新提案，合并进 drafts 和 selected
  const mergedDrafts = useMemo(() => {
    const byId = new Map(drafts.map((d) => [d.id, d]));
    return proposals.map((p) => byId.get(p.id) || p);
  }, [proposals, drafts]);

  const status = proposalState?.status || 'pending'; // 'pending' | 'done' | 'dismissed'
  const execResults = proposalState?.results || [];

  const selectedList = mergedDrafts.filter((item) => selected.has(item.id));

  const toggleItem = (id, checked) => {
    setSelected((prev) => {
      const next = new Set(prev);
      if (checked) next.add(id);
      else next.delete(id);
      return next;
    });
  };

  const patchDraft = (id, patch) => {
    setDrafts((prev) => {
      const exists = prev.some((d) => d.id === id);
      if (!exists) {
        const base = proposals.find((p) => p.id === id) || { id };
        return [...prev, { ...base, ...patch }];
      }
      return prev.map((d) => (d.id === id ? { ...d, ...patch } : d));
    });
  };

  const handleConfirm = async () => {
    if (!selectedList.length || running) return;
    setRunning(true);
    try {
      const res = await api('POST', '/api/ai/copilot/execute', { actions: selectedList });
      onUpdateState?.({
        status: 'done',
        executed: res.executed || 0,
        total: res.total || selectedList.length,
        results: res.results || [],
      });
      window.dispatchEvent(new Event('vigil-badges-refresh'));
      if (res.executed > 0) {
        message.success(`已确认执行 ${res.executed} 项操作`);
      } else {
        message.warning('操作未能完成，请查看卡片内错误提示');
      }
    } catch (err) {
      message.error(`执行失败：${err.message}`);
    } finally {
      setRunning(false);
    }
  };

  const handleDismiss = () => {
    onUpdateState?.({ status: 'dismissed', results: [] });
  };

  if (!proposals.length) return null;

  if (status === 'dismissed') {
    return (
      <div className="gchat-action-card is-dismissed">
        <span>已取消本次 {proposals.length} 项待确认操作（未写入数据）</span>
        <button
          type="button"
          className="gchat-inline-btn"
          onClick={() => onUpdateState?.({ status: 'pending', results: [] })}
        >
          恢复卡片
        </button>
      </div>
    );
  }

  if (status === 'done') {
    const okNum = execResults.filter((r) => r.ok).length;
    return (
      <div className="gchat-action-card is-done">
        <div className="gchat-ac-head">
          <span className="gchat-ac-title is-ok">
            <CheckCircleOutlined /> 已执行 {okNum} / {execResults.length} 项操作
          </span>
        </div>
        <div className="gchat-ac-list">
          {execResults.map((r) => {
            const meta = KIND_META[r.kind] || { label: r.kind, tone: 'blue' };
            return (
              <div key={r.id} className="gchat-ac-res-row">
                {r.ok
                  ? <CheckCircleOutlined className="gchat-ac-ico is-ok" />
                  : <CloseCircleOutlined className="gchat-ac-ico is-err" />}
                <span className={`gchat-cite-tag is-${meta.tone}`}>{meta.label}</span>
                <span className="gchat-ac-res-title">{r.title}</span>
                <span className="gchat-ac-res-detail">{r.ok ? r.detail : r.error}</span>
                {r.ok && r.href && (
                  <button
                    type="button"
                    className="gchat-ac-go"
                    onClick={() => onNavigate?.(r.href)}
                  >
                    查看 <ArrowRightOutlined />
                  </button>
                )}
              </div>
            );
          })}
        </div>
      </div>
    );
  }

  return (
    <div className="gchat-action-card">
      <div className="gchat-ac-head">
        <span className="gchat-ac-title">
          <SafetyCertificateOutlined /> 待确认操作（{mergedDrafts.length} 项）
        </span>
        <span className="gchat-ac-hint">勾选并确认后才会写入本机</span>
      </div>

      <div className="gchat-ac-list">
        {mergedDrafts.map((item) => {
          const meta = KIND_META[item.kind] || { label: item.label || item.kind, tone: 'blue' };
          const checked = selected.has(item.id);
          const isEditing = editingId === item.id;
          const bodyOpen = !!expandedBody[item.id];
          return (
            <div key={item.id} className={`gchat-ac-item${checked ? '' : ' is-unchecked'}`}>
              <div className="gchat-ac-row">
                <Checkbox
                  checked={checked}
                  onChange={(e) => toggleItem(item.id, e.target.checked)}
                />
                <span className={`gchat-cite-tag is-${meta.tone}`}>{meta.label}</span>
                <span className="gchat-ac-item-title">{item.title}</span>
                {item.kind !== 'complete_todo' && item.kind !== 'trigger_auto_task' && (
                  <button
                    type="button"
                    className="gchat-ac-edit-btn"
                    title="微调内容"
                    onClick={() => setEditingId(isEditing ? null : item.id)}
                  >
                    <EditOutlined />
                  </button>
                )}
              </div>

              <div className="gchat-ac-meta">
                {item.kind === 'create_todo' && (
                  <>
                    <span className={`gchat-ac-pill${item.priority === 2 ? ' is-high' : ''}`}>
                      {PRIO_LABEL[item.priority ?? 1] || '中优'}
                    </span>
                    {item.due_date && <span className="gchat-ac-pill">截止 {item.due_date}</span>}
                    {item.tags && <span className="gchat-ac-pill">#{item.tags}</span>}
                    {item.project_name && <span className="gchat-ac-pill">项目：{item.project_name}</span>}
                  </>
                )}
                {item.kind === 'create_note' && (
                  <>
                    <span className="gchat-ac-pill">分组：{item.folder || '未分组'}</span>
                    {item.tags && <span className="gchat-ac-pill">#{item.tags}</span>}
                    {item.project_name && <span className="gchat-ac-pill">项目：{item.project_name}</span>}
                    <button
                      type="button"
                      className="gchat-inline-btn"
                      onClick={() => setExpandedBody((p) => ({ ...p, [item.id]: !bodyOpen }))}
                    >
                      {bodyOpen ? '收起正文' : `预览正文 (${(item.body || '').length} 字)`}
                    </button>
                  </>
                )}
                {item.kind === 'save_daily_entry' && (
                  <>
                    <span className="gchat-ac-pill">日期：{item.day}</span>
                    {item.project_name && <span className="gchat-ac-pill">项目：{item.project_name}</span>}
                  </>
                )}
                {item.kind === 'complete_todo' && (
                  <span className="gchat-ac-pill">待办 #{item.todo_id}</span>
                )}
                {item.kind === 'create_countdown' && (
                  <>
                    <span className="gchat-ac-pill">目标日 {item.day}</span>
                    {item.repeat && item.repeat !== 'none' && (
                      <span className="gchat-ac-pill">{item.repeat === 'yearly' ? '每年重复' : '每月重复'}</span>
                    )}
                  </>
                )}
                {item.kind === 'trigger_auto_task' && (
                  <span className="gchat-ac-pill">任务 #{item.task_id} · 确认后立即在后台执行</span>
                )}
              </div>

              {item.kind === 'create_todo' && item.notes && !isEditing && (
                <div className="gchat-ac-snip">{item.notes}</div>
              )}
              {item.kind === 'create_countdown' && item.note && !isEditing && (
                <div className="gchat-ac-snip">{item.note}</div>
              )}
              {item.kind === 'trigger_auto_task' && item.reason && !isEditing && (
                <div className="gchat-ac-snip">{item.reason}</div>
              )}
              {item.kind === 'create_note' && bodyOpen && !isEditing && (
                <pre className="gchat-ac-body-preview">{item.body}</pre>
              )}
              {(item.kind === 'save_inbox' || item.kind === 'save_daily_entry') && !isEditing && (
                <div className="gchat-ac-snip">{item.content || item.text}</div>
              )}

              {isEditing && (
                <div className="gchat-ac-editor">
                  <Input
                    size="small"
                    value={item.title || ''}
                    onChange={(e) => patchDraft(item.id, { title: e.target.value })}
                    placeholder="标题"
                  />
                  {item.kind === 'create_todo' && (
                    <div className="gchat-ac-editor-row">
                      <Input
                        size="small"
                        value={item.due_date || ''}
                        onChange={(e) => patchDraft(item.id, { due_date: e.target.value })}
                        placeholder="截止 YYYY-MM-DD"
                      />
                      <Input
                        size="small"
                        value={item.tags || ''}
                        onChange={(e) => patchDraft(item.id, { tags: e.target.value })}
                        placeholder="标签（逗号分隔）"
                      />
                    </div>
                  )}
                  {item.kind === 'create_note' && (
                    <div className="gchat-ac-editor-row">
                      <Input
                        size="small"
                        value={item.folder || ''}
                        onChange={(e) => patchDraft(item.id, { folder: e.target.value })}
                        placeholder="分组名（留空=未分组）"
                      />
                      <Input
                        size="small"
                        value={item.tags || ''}
                        onChange={(e) => patchDraft(item.id, { tags: e.target.value })}
                        placeholder="标签（逗号分隔）"
                      />
                    </div>
                  )}
                  {item.kind === 'create_countdown' && (
                    <div className="gchat-ac-editor-row">
                      <Input
                        size="small"
                        value={item.day || ''}
                        onChange={(e) => patchDraft(item.id, { day: e.target.value })}
                        placeholder="目标日期 YYYY-MM-DD"
                      />
                      <Input
                        size="small"
                        value={item.note || ''}
                        onChange={(e) => patchDraft(item.id, { note: e.target.value })}
                        placeholder="备注（可选）"
                      />
                    </div>
                  )}
                </div>
              )}
            </div>
          );
        })}
      </div>

      <div className="gchat-ac-foot">
        <Button size="small" onClick={handleDismiss} disabled={running}>取消</Button>
        <Button
          size="small"
          type="primary"
          loading={running}
          disabled={!selectedList.length}
          onClick={handleConfirm}
        >
          确认执行（{selectedList.length} 项）
        </Button>
      </div>
    </div>
  );
}
