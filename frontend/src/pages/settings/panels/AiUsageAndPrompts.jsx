import React, { useCallback, useEffect, useState } from 'react';
import { App as AntApp, Button, Empty, Input, Modal, Segmented, Select, Space, Tag } from 'antd';
import {
  CopyOutlined, DeleteOutlined, EditOutlined, PlusOutlined, ReloadOutlined, ThunderboltOutlined,
} from '@ant-design/icons';
import { api } from '../../../lib/api.js';
import { SettingsSection } from '../fields.jsx';

const CATEGORIES = ['通用', '报告', '运维', '开发', '效率', '写作'];

function fmtTokens(n) {
  const v = Number(n) || 0;
  if (v >= 1_000_000) return `${(v / 1_000_000).toFixed(2)}M`;
  if (v >= 1_000) return `${(v / 1_000).toFixed(1)}K`;
  return String(v);
}

function fmtMs(ms) {
  const v = Number(ms) || 0;
  if (!v) return '-';
  return v >= 1000 ? `${(v / 1000).toFixed(1)}s` : `${v}ms`;
}

export default function AiUsageAndPrompts() {
  const { message, modal } = AntApp.useApp();
  const [days, setDays] = useState(30);
  const [usage, setUsage] = useState(null);
  const [usageBusy, setUsageBusy] = useState(false);

  const [prompts, setPrompts] = useState([]);
  const [presets, setPresets] = useState([]);
  const [editOpen, setEditOpen] = useState(false);
  const [draft, setDraft] = useState({ id: '', title: '', category: '通用', content: '' });
  const [saving, setSaving] = useState(false);

  const loadUsage = useCallback(async (d = days) => {
    setUsageBusy(true);
    try {
      const res = await api('GET', `/api/ai/usage?days=${d}`);
      setUsage(res);
    } catch (e) {
      message.error(e.message || '读取 AI 用量统计失败');
    } finally {
      setUsageBusy(false);
    }
  }, [days, message]);

  const loadPrompts = useCallback(async () => {
    try {
      const res = await api('GET', '/api/ai/prompts');
      setPrompts(res.items || []);
      setPresets(res.presets || []);
    } catch (e) {
      message.error(e.message || '读取 Prompt 片段失败');
    }
  }, [message]);

  useEffect(() => { loadUsage(days); }, [days, loadUsage]);
  useEffect(() => { loadPrompts(); }, [loadPrompts]);

  const clearUsage = () => {
    modal.confirm({
      title: '清空全站 AI 调用统计？',
      content: '仅清空本地用量统计记录，不影响任何模型连接或对话历史。',
      okText: '确认清空',
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await api('POST', '/api/ai/usage/clear', {});
          message.success('已清空 AI 用量记录');
          loadUsage(days);
        } catch (e) {
          message.error(e.message || '清空失败');
        }
      },
    });
  };

  const openEditor = (item = null) => {
    setDraft(item
      ? { id: item.id, title: item.title, category: item.category || '通用', content: item.content }
      : { id: '', title: '', category: '通用', content: '' });
    setEditOpen(true);
  };

  const savePrompt = async () => {
    if (!draft.title.trim() || !draft.content.trim()) {
      message.warning('请填写标题和 Prompt 内容');
      return;
    }
    setSaving(true);
    try {
      const res = await api('POST', '/api/ai/prompts', draft);
      setPrompts(res.items || []);
      setEditOpen(false);
      message.success(draft.id ? '已更新 Prompt 片段' : '已新增 Prompt 片段');
      window.dispatchEvent(new Event('daymark-prompts-changed'));
    } catch (e) {
      message.error(e.message || '保存失败');
    } finally {
      setSaving(false);
    }
  };

  const importPresets = async () => {
    try {
      const res = await api('POST', '/api/ai/prompts', { import_presets: true });
      setPrompts(res.items || []);
      message.success(res.added ? `已导入 ${res.added} 条精选预设` : '精选预设已全部存在');
      window.dispatchEvent(new Event('daymark-prompts-changed'));
    } catch (e) {
      message.error(e.message || '导入失败');
    }
  };

  const deletePrompt = (item) => {
    modal.confirm({
      title: `删除片段「${item.title}」？`,
      okText: '删除',
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          const res = await api('DELETE', `/api/ai/prompts/${encodeURIComponent(item.id)}`);
          setPrompts(res.items || []);
          message.success('已删除');
          window.dispatchEvent(new Event('daymark-prompts-changed'));
        } catch (e) {
          message.error(e.message || '删除失败');
        }
      },
    });
  };

  const maxCalls = Math.max(1, ...(usage?.by_scene || []).map((s) => s.calls || 0));

  return (
    <>
      <SettingsSection
        title="全站 AI 用量统计"
        description="汇总报告、笔记、SSH、GitHub、收件箱与自动化等全部场景的本地调用记录"
      >
        <div className="st-ai-panel">
          <div className="st-ai-bar">
            <Segmented
              size="small"
              value={days}
              options={[
                { label: '近 7 天', value: 7 },
                { label: '近 30 天', value: 30 },
                { label: '近 90 天', value: 90 },
              ]}
              onChange={setDays}
            />
            <Space size={6}>
              <Button size="small" icon={<ReloadOutlined />} loading={usageBusy} onClick={() => loadUsage(days)}>
                刷新
              </Button>
              <Button size="small" danger type="text" disabled={!usage?.total_calls} onClick={clearUsage}>
                清空记录
              </Button>
            </Space>
          </div>

          <div className="st-ai-kpis">
            <div className="st-ai-kpi">
              <span>累计调用</span>
              <b>{usage?.total_calls ?? 0}</b>
            </div>
            <div className="st-ai-kpi">
              <span>成功率</span>
              <b>{usage?.total_calls ? `${usage.success_rate}%` : '-'}</b>
            </div>
            <div className="st-ai-kpi">
              <span>平均耗时</span>
              <b>{fmtMs(usage?.avg_ms)}</b>
            </div>
            <div className="st-ai-kpi">
              <span>累计 Token</span>
              <b>{fmtTokens(usage?.total_tokens)}</b>
            </div>
          </div>

          {(usage?.by_scene || []).length > 0 ? (
            <div className="st-ai-scenes">
              {usage.by_scene.map((sc) => (
                <div className="st-ai-scene-row" key={sc.scene}>
                  <span className="st-ai-scene-name">{sc.label}</span>
                  <div className="st-ai-scene-track">
                    <i style={{ width: `${Math.max(4, Math.round((sc.calls / maxCalls) * 100))}%` }} />
                  </div>
                  <span className="st-ai-scene-meta">
                    {sc.calls} 次 · {fmtTokens(sc.total_tokens)} · {fmtMs(sc.avg_ms)}
                  </span>
                </div>
              ))}
            </div>
          ) : (
            <div className="st-ai-empty">近 {days} 天暂无 AI 调用记录，使用任意 AI 功能后将自动汇总于此。</div>
          )}
        </div>
      </SettingsSection>

      <SettingsSection
        title="常用 Prompt 片段库"
        description="沉淀高频提示词模板，可在 SSH AI、报告精修、GitHub 仓库助手与笔记 AI 中一键插入"
      >
        <div className="st-ai-panel">
          <div className="st-ai-bar">
            <span className="st-ai-count">共 {prompts.length} 条可复用片段</span>
            <Space size={6}>
              {presets.length > 0 && (
                <Button size="small" icon={<ThunderboltOutlined />} onClick={importPresets}>
                  导入精选预设
                </Button>
              )}
              <Button size="small" type="primary" icon={<PlusOutlined />} onClick={() => openEditor(null)}>
                新建片段
              </Button>
            </Space>
          </div>

          {prompts.length > 0 ? (
            <div className="st-prompt-list">
              {prompts.map((item) => (
                <div className="st-prompt-row" key={item.id}>
                  <div className="st-prompt-main">
                    <div className="st-prompt-head">
                      <strong>{item.title}</strong>
                      <Tag bordered={false}>{item.category}</Tag>
                    </div>
                    <div className="st-prompt-body">{item.content}</div>
                  </div>
                  <div className="st-prompt-acts">
                    <Button
                      size="small"
                      type="text"
                      icon={<CopyOutlined />}
                      title="复制内容"
                      onClick={() => {
                        navigator.clipboard?.writeText(item.content).then(
                          () => message.success('已复制 Prompt 内容'),
                          () => message.warning('复制失败'),
                        );
                      }}
                    />
                    <Button size="small" type="text" icon={<EditOutlined />} title="编辑" onClick={() => openEditor(item)} />
                    <Button size="small" type="text" danger icon={<DeleteOutlined />} title="删除" onClick={() => deletePrompt(item)} />
                  </div>
                </div>
              ))}
            </div>
          ) : (
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description="还没有保存常用 Prompt 片段，可点击右上角「导入精选预设」或新建"
              style={{ margin: '12px 0' }}
            />
          )}
        </div>
      </SettingsSection>

      <Modal
        open={editOpen}
        title={draft.id ? '编辑 Prompt 片段' : '新建 Prompt 片段'}
        onCancel={() => setEditOpen(false)}
        onOk={savePrompt}
        confirmLoading={saving}
        okText="保存片段"
        width={520}
      >
        <Space direction="vertical" style={{ width: '100%' }} size={12}>
          <div style={{ display: 'flex', gap: 8 }}>
            <Input
              placeholder="片段标题（如：周报结论先行提炼）"
              maxLength={80}
              value={draft.title}
              onChange={(e) => setDraft((d) => ({ ...d, title: e.target.value }))}
              style={{ flex: 1 }}
            />
            <Select
              value={draft.category}
              onChange={(category) => setDraft((d) => ({ ...d, category }))}
              options={CATEGORIES.map((c) => ({ value: c, label: c }))}
              style={{ width: 108 }}
            />
          </div>
          <Input.TextArea
            rows={5}
            maxLength={4000}
            value={draft.content}
            onChange={(e) => setDraft((d) => ({ ...d, content: e.target.value }))}
            placeholder="输入可复用的提示词指令…"
          />
        </Space>
      </Modal>
    </>
  );
}
