import React, { useEffect, useState } from 'react';
import { Button, Input, Modal, Select, Space, Switch, Tag, message } from 'antd';
import { PlusOutlined } from '@ant-design/icons';
import { api } from '../../lib/api.js';

function TagEditor({ title, desc, placeholder, items, onChange, color = 'default', templates = [] }) {
  const [draft, setDraft] = useState('');
  const add = (raw) => {
    const val = String(raw ?? draft).trim();
    if (!val) return;
    const parts = val.split(/[\s,，;\n]+/).map((x) => x.trim()).filter(Boolean);
    const next = [...items];
    for (const p of parts) {
      if (!next.some((x) => x.toLowerCase() === p.toLowerCase())) next.push(p);
    }
    onChange(next);
    if (raw === undefined) setDraft('');
  };
  return (
    <div className="tr-pref-card">
      <div className="tr-pref-title">{title}</div>
      <div className="tr-pref-desc">{desc}</div>
      <Space.Compact style={{ width: '100%' }}>
        <Input
          size="small"
          value={draft}
          onChange={(e) => setDraft(e.target.value)}
          onPressEnter={() => add()}
          placeholder={placeholder}
        />
        <Button size="small" type="primary" icon={<PlusOutlined />} onClick={() => add()}>添加</Button>
      </Space.Compact>
      <div className="tr-pref-tags">
        {items.length ? items.map((x) => (
          <Tag
            key={x}
            color={color}
            closable
            onClose={() => onChange(items.filter((k) => k !== x))}
            style={{ margin: 0 }}
          >
            {x}
          </Tag>
        )) : <span className="tr-pref-empty">暂无条目</span>}
      </div>
      {!!templates.length && (
        <div className="tr-pref-tpls">
          <span>快捷添加：</span>
          {templates.map((t) => (
            <button key={t} type="button" className="tr-pref-tpl" onClick={() => add(t)}>+ {t}</button>
          ))}
        </div>
      )}
    </div>
  );
}

export default function PrefsModal({ open, prefs, onClose, onSaved }) {
  const [blockedRepos, setBlockedRepos] = useState([]);
  const [blockedOwners, setBlockedOwners] = useState([]);
  const [blockedKeywords, setBlockedKeywords] = useState([]);
  const [subKeywords, setSubKeywords] = useState([]);
  const [subNotify, setSubNotify] = useState(true);
  const [watchOwnRepos, setWatchOwnRepos] = useState(false);
  const [staleMonths, setStaleMonths] = useState(12);
  const [saving, setSaving] = useState(false);

  useEffect(() => {
    if (!open || !prefs) return;
    setBlockedRepos(prefs.blocked_repos || []);
    setBlockedOwners(prefs.blocked_owners || []);
    setBlockedKeywords(prefs.blocked_keywords || []);
    setSubKeywords(prefs.sub_keywords || []);
    setSubNotify(prefs.sub_notify !== false);
    setWatchOwnRepos(Boolean(prefs.watch_own_repos));
    setStaleMonths(Number.isFinite(Number(prefs.stale_months)) ? Number(prefs.stale_months) : 12);
  }, [open, prefs]);

  const handleSave = async () => {
    setSaving(true);
    try {
      const res = await api('POST', '/api/trending/prefs', {
        blocked_repos: blockedRepos,
        blocked_owners: blockedOwners,
        blocked_keywords: blockedKeywords,
        sub_keywords: subKeywords,
        sub_notify: subNotify,
        watch_own_repos: watchOwnRepos,
        stale_months: staleMonths,
      });
      onSaved?.(res.prefs);
      message.success('屏蔽与订阅规则已保存');
      onClose?.();
    } catch (e) {
      message.error(e.message || '保存失败');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Modal
      open={open}
      onCancel={onClose}
      onOk={handleSave}
      confirmLoading={saving}
      width={600}
      title="订阅提醒与屏蔽规则"
      okText="保存规则"
    >
      <div className="tr-pref-stack">
        <div className="tr-pref-card">
          <div className="tr-pref-row">
            <div>
              <div className="tr-pref-title">过时项目自动折叠隐藏</div>
              <div className="tr-pref-desc">在热门榜单、AI 找项目与我的收藏中，超过设定时长未更新代码的项目自动折叠，减少筛选干扰（随时可一键展开）</div>
            </div>
            <Select
              size="small"
              value={staleMonths}
              onChange={setStaleMonths}
              style={{ width: 128 }}
              options={[
                { value: 0, label: '关闭（不隐藏）' },
                { value: 3, label: '超过 3 个月' },
                { value: 6, label: '超过 6 个月' },
                { value: 12, label: '超过 1 年' },
                { value: 18, label: '超过 18 个月' },
                { value: 24, label: '超过 2 年' },
                { value: 36, label: '超过 3 年' },
              ]}
            />
          </div>
        </div>
        <div className="tr-pref-card">
          <div className="tr-pref-row">
            <div>
              <div className="tr-pref-title">巡检个人仓库新 Issue / PR</div>
              <div className="tr-pref-desc">每 30 分钟低频检查一次，发现新动态时写入收件箱并弹出桌面提醒（需已授权 Token）</div>
            </div>
            <Switch checked={watchOwnRepos} onChange={setWatchOwnRepos} />
          </div>
        </div>
        <div className="tr-pref-card">
          <div className="tr-pref-row">
            <div>
              <div className="tr-pref-title">每日抓榜订阅提醒</div>
              <div className="tr-pref-desc">调度器每天抓完榜后，若新项目命中下方订阅词则推送桌面通知</div>
            </div>
            <Switch checked={subNotify} onChange={setSubNotify} />
          </div>
          <TagEditor
            title=""
            desc=""
            placeholder="输入订阅关键词回车，如 mcp、rust cli、local llm"
            items={subKeywords}
            onChange={setSubKeywords}
            color="blue"
            templates={['mcp', 'agent', 'rust', 'self-hosted', 'llm']}
          />
        </div>

        <TagEditor
          title="屏蔽关键词"
          desc="命中的项目会在榜单中默认折叠隐藏（可随时一键展开查看，绝不静默丢数据）"
          placeholder="如 awesome-、roadmap、interview"
          items={blockedKeywords}
          onChange={setBlockedKeywords}
          templates={['awesome-', 'interview', 'roadmap', 'tutorial']}
        />

        <TagEditor
          title="屏蔽作者 / 组织"
          desc="屏蔽特定账号名下的所有仓库"
          placeholder="如 owner-name"
          items={blockedOwners}
          onChange={setBlockedOwners}
        />

        <TagEditor
          title="屏蔽指定仓库"
          desc="精确屏蔽 owner/name（也可在榜单卡片上直接点屏蔽图标）"
          placeholder="如 owner/repo"
          items={blockedRepos}
          onChange={setBlockedRepos}
        />
      </div>
    </Modal>
  );
}
