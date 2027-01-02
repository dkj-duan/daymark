import React, { useEffect, useMemo, useState } from 'react';
import {
  Button, Input, InputNumber, Segmented, Select, Space, Tag, Tooltip,
} from 'antd';
import dayjs from 'dayjs';
import {
  AppstoreOutlined, CloudServerOutlined, ControlOutlined, EyeInvisibleOutlined,
  FireOutlined, HistoryOutlined, ReloadOutlined, RobotOutlined, SearchOutlined,
  SwapOutlined, ThunderboltOutlined, ToolOutlined,
} from '@ant-design/icons';

const AI_IDEAS = [
  { key: 'self', icon: <CloudServerOutlined />, title: '自托管', items: ['自托管网盘', '类似 Synology Photos 的相册'] },
  { key: 'agent', icon: <RobotOutlined />, title: 'AI & Agent', items: ['AI 代码审查 TypeScript', '本地大模型桌面客户端'] },
  { key: 'dev', icon: <ToolOutlined />, title: '开发运维', items: ['Rust 终端文件管理器', 'Docker 容器监控面板'] },
  { key: 'app', icon: <AppstoreOutlined />, title: '开源替代', items: ['类似 Notion 的离线笔记', '自托管 RSS 阅读器'] },
];

export const AI_MODE_OPTIONS = [
  { value: 'balanced', label: '综合推荐' },
  { value: 'rising', label: '新锐潜力' },
  { value: 'active', label: '近期活跃' },
  { value: 'alternative', label: '找替代品' },
];

const LANG_PRESETS = [
  '', 'Python', 'TypeScript', 'JavaScript', 'Go', 'Rust', 'Java', 'C++', 'C#', 'Swift', 'Kotlin', 'PHP', 'Vue', 'Shell',
];

function AiSearchEmpty({ onPick, recent, onClearRecent, hasToken }) {
  return (
    <div className="trend-ai-empty">
      <div className="trend-ai-lead">
        <span className="trend-ai-lead-ico"><RobotOutlined /></span>
        <div>
          <h3>不用先想关键词，一句话多路找项目</h3>
          <p>
            AI 会自动拆解成 2~3 路互补检索式并发召回、命中偏少时自动放宽条件，再结合需求做语义精排并给出一句话推荐理由。
            {hasToken
              ? ' 已检测到 GitHub 授权，默认启用 GraphQL 富信息检索引擎（含活跃推送、Release 与开源协议）。'
              : ' 右上角授权 GitHub 后可解锁 GraphQL 富信息检索与更高查询配额。'}
          </p>
        </div>
      </div>
      <div className="trend-ai-ideas">
        {AI_IDEAS.map((g) => (
          <div className="trend-ai-idea" key={g.key}>
            <span className="trend-ai-idea-t">{g.icon}{g.title}</span>
            {g.items.map((q) => (
              <button
                type="button"
                key={q}
                className="trend-ai-pick"
                onClick={() => onPick(q, g.key === 'app' || q.startsWith('类似') ? 'alternative' : undefined)}
              >
                {q}
              </button>
            ))}
          </div>
        ))}
      </div>
      {recent.length > 0 && (
        <div className="trend-ai-recent">
          <span className="trend-ai-recent-t"><HistoryOutlined /> 最近搜索</span>
          <div className="trend-ai-recent-list">
            {recent.map((q) => (
              <button type="button" key={q} className="trend-ai-pick recent" onClick={() => onPick(q)}>{q}</button>
            ))}
          </div>
          <Button type="text" size="small" onClick={onClearRecent}>清空</Button>
        </div>
      )}
      <p className="trend-ai-foot">
        支持「综合推荐 / 新锐潜力 / 近期活跃 / 找替代品」四种模式；未配置 AI 时自动降级为原文关键词直搜。
      </p>
    </div>
  );
}

function AiPlanPanel({ res, searching, onApplyOverrides }) {
  const plan = res?.plan;
  const [editing, setEditing] = useState(false);
  const [draftQ, setDraftQ] = useState('');
  const [draftLang, setDraftLang] = useState('');
  const [draftMinStars, setDraftMinStars] = useState(0);
  const [draftSort, setDraftSort] = useState('stars');
  const [draftPushed, setDraftPushed] = useState('');
  const [draftCreated, setDraftCreated] = useState('');

  useEffect(() => {
    if (!plan) return;
    setDraftQ(plan.q || '');
    setDraftLang(plan.language || '');
    setDraftMinStars(Number(plan.min_stars || 0));
    setDraftSort(plan.sort === 'updated' ? 'updated' : 'stars');
    setDraftPushed(plan.pushed_after || '');
    setDraftCreated(plan.created_after || '');
  }, [plan]);

  if (!res) return null;

  const routes = Array.isArray(plan?.queries) ? plan.queries : [];
  const submitOverride = () => {
    const qVal = draftQ.trim();
    if (!qVal) return;
    onApplyOverrides({
      q: qVal,
      language: draftLang.trim(),
      min_stars: Math.max(0, Number(draftMinStars) || 0),
      sort: draftSort,
      pushed_after: draftPushed.trim(),
      created_after: draftCreated.trim(),
      note: `自定义检索：${qVal}`,
    });
    setEditing(false);
  };

  return (
    <div className="trend-ai-plan card">
      <div className="trend-ai-plan-top">
        <div className="trend-ai-plan-note">
          <RobotOutlined className="trend-ai-plan-ico" />
          <span>{plan?.note || (res.error ? `搜索失败：${res.error}` : '已完成检索')}</span>
        </div>
        <div className="trend-ai-plan-badges">
          {res.engine === 'graphql' ? (
            <Tooltip title="已使用 GitHub Token 解锁 GraphQL 富信息检索引擎（单次请求获取活跃时间、Release、开源协议与关注数）">
              <Tag color="green" className="trend-mini-tag"><ThunderboltOutlined /> GraphQL 增强</Tag>
            </Tooltip>
          ) : (
            <Tag className="trend-mini-tag">REST 检索</Tag>
          )}
          {res.reranked && (
            <Tooltip title="AI 已根据你的具体需求重排结果并生成推荐理由">
              <Tag color="geekblue" className="trend-mini-tag">AI 精排</Tag>
            </Tooltip>
          )}
          {res.relaxed && (
            <Tooltip title="原检索条件命中偏少，已自动放宽门槛补充结果">
              <Tag color="orange" className="trend-mini-tag">已自动放宽</Tag>
            </Tooltip>
          )}
          {res.ok && (
            <span className="trend-ai-plan-stat">
              {routes.length > 1 ? `${routes.length} 路召回 · 候选 ${res.candidate_count || res.items?.length || 0} → ` : ''}
              展示 {res.items?.length || 0} / 总计 {Number(res.total || 0).toLocaleString()}
            </span>
          )}
          {plan && (
            <Button
              size="small"
              type={editing ? 'primary' : 'default'}
              ghost={editing}
              icon={<ControlOutlined />}
              onClick={() => setEditing((v) => !v)}
            >
              {editing ? '收起条件' : '微调条件'}
            </Button>
          )}
        </div>
      </div>

      {routes.length > 0 && (
        <div className="trend-ai-routes">
          <span className="trend-ai-routes-label">实际检索式：</span>
          {routes.map((r, i) => (
            <Tooltip
              key={`${r.q}-${i}`}
              title={`点击填入微调 · 实际查询：${r.effective_q || r.q}`}
            >
              <button
                type="button"
                className="trend-ai-route-chip"
                onClick={() => {
                  setDraftQ(r.q || '');
                  setEditing(true);
                }}
              >
                <b>{r.label || `路 ${i + 1}`}</b>
                <span>{r.q}</span>
                {typeof r.count === 'number' && <em>{r.count}</em>}
              </button>
            </Tooltip>
          ))}
          {plan?.language && <Tag className="trend-mini-tag">语言: {plan.language}</Tag>}
          {Number(plan?.min_stars || 0) > 0 && <Tag className="trend-mini-tag">Star &gt; {plan.min_stars}</Tag>}
          {plan?.pushed_after && <Tag className="trend-mini-tag">活跃 ≥ {plan.pushed_after}</Tag>}
          {plan?.created_after && <Tag className="trend-mini-tag">创建 ≥ {plan.created_after}</Tag>}
          {plan?.sort === 'updated' && <Tag className="trend-mini-tag">按近期更新</Tag>}
        </div>
      )}

      {res.error && (
        <div className="trend-ai-plan-err">{res.error}</div>
      )}

      {editing && (
        <div className="trend-ai-editor">
          <div className="trend-ai-editor-grid">
            <label className="trend-ai-field is-wide">
              <span>检索关键词（英文 / topic:xxx）</span>
              <Input
                size="small"
                value={draftQ}
                onChange={(e) => setDraftQ(e.target.value)}
                onPressEnter={submitOverride}
                placeholder="如 self-hosted cloud drive 或 topic:self-hosted"
              />
            </label>
            <label className="trend-ai-field">
              <span>编程语言</span>
              <Select
                size="small"
                showSearch
                allowClear
                value={draftLang || undefined}
                onChange={(v) => setDraftLang(v || '')}
                placeholder="不限"
                options={LANG_PRESETS.filter(Boolean).map((l) => ({ value: l, label: l }))}
              />
            </label>
            <label className="trend-ai-field">
              <span>最低 Star</span>
              <InputNumber
                size="small"
                min={0}
                max={500000}
                step={50}
                value={draftMinStars}
                onChange={(v) => setDraftMinStars(v ?? 0)}
                style={{ width: '100%' }}
              />
            </label>
            <label className="trend-ai-field">
              <span>排序方式</span>
              <Select
                size="small"
                value={draftSort}
                onChange={setDraftSort}
                options={[
                  { value: 'stars', label: '按星标数' },
                  { value: 'updated', label: '按最近更新' },
                ]}
              />
            </label>
            <label className="trend-ai-field">
              <span>活跃晚于（YYYY-MM-DD）</span>
              <Input
                size="small"
                value={draftPushed}
                onChange={(e) => setDraftPushed(e.target.value)}
                placeholder="如 2025-12-01"
                allowClear
              />
            </label>
            <label className="trend-ai-field">
              <span>创建晚于（YYYY-MM-DD）</span>
              <Input
                size="small"
                value={draftCreated}
                onChange={(e) => setDraftCreated(e.target.value)}
                placeholder="如 2025-01-01"
                allowClear
              />
            </label>
          </div>
          <div className="trend-ai-editor-acts">
            <span className="trend-ai-editor-hint">手动微调将直接执行检索，无需重新规划关键词</span>
            <Space size={8}>
              <Button size="small" onClick={() => setEditing(false)}>取消</Button>
              <Button
                size="small"
                type="primary"
                icon={<ReloadOutlined />}
                loading={searching}
                onClick={submitOverride}
              >
                按此条件重搜
              </Button>
            </Space>
          </div>
        </div>
      )}
    </div>
  );
}

export default function AiSearchPanel({
  query,
  onQueryChange,
  mode,
  onModeChange,
  rerank,
  onToggleRerank,
  excludeArchived,
  onToggleArchived,
  excludeAwesome,
  onToggleAwesome,
  excludeStarred,
  onToggleStarred,
  excludeStale,
  onToggleStale,
  staleMonths = 12,
  starredCount,
  limit,
  onLimitChange,
  hasToken,
  searching,
  res,
  recent,
  onClearRecent,
  onSearch,
  onApplyOverrides,
  bodyRef,
  viewMode,
  skeleton,
  renderCard,
}) {
  const [resultSort, setResultSort] = useState('default');
  const [resultLang, setResultLang] = useState('');
  const [showStaleResults, setShowStaleResults] = useState(false);

  useEffect(() => {
    setResultSort('default');
    setResultLang('');
    setShowStaleResults(false);
  }, [res]);

  const rawItems = res?.items || [];
  const availableLangs = useMemo(() => {
    const s = new Set();
    rawItems.forEach((it) => { if (it.lang) s.add(it.lang); });
    return Array.from(s).sort();
  }, [rawItems]);

  const { filteredItems, staleFoldedCount } = useMemo(() => {
    const cutoff = staleMonths > 0 ? dayjs().subtract(staleMonths, 'month').format('YYYY-MM-DD') : '';
    let staleCount = 0;
    const out = [];
    for (const it of rawItems) {
      if (resultLang && (it.lang || '') !== resultLang) continue;
      const actDate = String(it.pushed_at || it.updated_at || it.created_at || '').slice(0, 10);
      const isStale = Boolean(cutoff && actDate && actDate < cutoff);
      if (isStale) {
        staleCount += 1;
        if (excludeStale && !showStaleResults) continue;
      }
      out.push(it);
    }
    if (resultSort === 'pushed') {
      out.sort((a, b) => String(b.pushed_at || b.updated_at || '').localeCompare(String(a.pushed_at || a.updated_at || '')));
    } else if (resultSort === 'stars') {
      out.sort((a, b) => Number(b.stars || 0) - Number(a.stars || 0));
    } else if (resultSort === 'created') {
      out.sort((a, b) => String(b.created_at || '').localeCompare(String(a.created_at || '')));
    }
    return { filteredItems: out, staleFoldedCount: staleCount };
  }, [rawItems, resultLang, resultSort, staleMonths, excludeStale, showStaleResults]);

  return (
    <>
      <div className="trend-ai-shell card">
        <div className="trend-ai-bar">
          <SearchOutlined className="trend-ai-ico" />
          <Input
            className="trend-ai-input"
            value={query}
            placeholder="用一句话找项目：如「自托管网盘」「类似 Notion 的离线笔记」「Rust 终端文件管理」"
            maxLength={140}
            onChange={(e) => onQueryChange(e.target.value)}
            onPressEnter={() => onSearch()}
            allowClear
          />
          <Button
            type="primary"
            icon={<RobotOutlined />}
            loading={searching}
            onClick={() => onSearch()}
          >
            AI 找项目
          </Button>
        </div>

        <div className="trend-ai-controls">
          <Segmented
            size="small"
            value={mode}
            onChange={onModeChange}
            options={AI_MODE_OPTIONS.map((m) => ({
              value: m.value,
              label: (
                <span className="trend-ai-mode-opt">
                  {m.value === 'rising' && <FireOutlined />}
                  {m.value === 'active' && <ThunderboltOutlined />}
                  {m.value === 'alternative' && <SwapOutlined />}
                  <span>{m.label}</span>
                </span>
              ),
            }))}
          />
          <div className="trend-filter-chips">
            <Tooltip title="开启后由 AI 按需求贴合度重排并写一句中文推荐理由；关闭则极速出候选">
              <button
                type="button"
                className={`trend-fchip${rerank ? ' active' : ''}`}
                onClick={onToggleRerank}
              >
                AI 精排
              </button>
            </Tooltip>
            <button
              type="button"
              className={`trend-fchip${excludeArchived ? ' active' : ''}`}
              onClick={onToggleArchived}
            >
              排除归档
            </button>
            <button
              type="button"
              className={`trend-fchip${excludeAwesome ? ' active' : ''}`}
              onClick={onToggleAwesome}
            >
              排除 Awesome
            </button>
            <Tooltip title={starredCount > 0 ? `隐藏你已 Star 的 ${starredCount} 个仓库` : '先点击顶部「Star 同步」可过滤已 Star 仓库'}>
              <button
                type="button"
                className={`trend-fchip${excludeStarred ? ' active' : ''}`}
                onClick={onToggleStarred}
              >
                隐藏已 Star{starredCount > 0 ? ` (${starredCount})` : ''}
              </button>
            </Tooltip>
            {staleMonths > 0 && (
              <Tooltip title={`自动过滤超过 ${staleMonths} 个月未更新代码的过时仓库（可在右上角「订阅/屏蔽」调整时长）`}>
                <button
                  type="button"
                  className={`trend-fchip${excludeStale ? ' active' : ''}`}
                  onClick={onToggleStale}
                >
                  排除超 {staleMonths} 月未更
                </button>
              </Tooltip>
            )}
          </div>
          <Select
            size="small"
            value={limit}
            onChange={onLimitChange}
            style={{ width: 92, marginLeft: 'auto' }}
            options={[
              { value: 15, label: '前 15 项' },
              { value: 20, label: '前 20 项' },
              { value: 30, label: '前 30 项' },
            ]}
          />
        </div>
      </div>

      {searching ? skeleton : (
        <div className="trend-body switch-enter" ref={bodyRef}>
          {res && (
            <AiPlanPanel
              res={res}
              searching={searching}
              onApplyOverrides={onApplyOverrides}
            />
          )}
          {rawItems.length > 0 && (
            <div className="trend-toolbar card" style={{ marginBottom: 10 }}>
              <div className="trend-toolbar-row sub">
                <Select
                  size="small"
                  value={resultSort}
                  onChange={setResultSort}
                  style={{ width: 128 }}
                  options={[
                    { value: 'default', label: 'AI 推荐排序' },
                    { value: 'pushed', label: '最近活跃 ↓' },
                    { value: 'stars', label: '总星标 ↓' },
                    { value: 'created', label: '最新创建 ↓' },
                  ]}
                />
                {availableLangs.length > 1 && (
                  <Select
                    size="small"
                    allowClear
                    placeholder="全部语言"
                    value={resultLang || undefined}
                    onChange={(v) => setResultLang(v || '')}
                    style={{ width: 120 }}
                    options={availableLangs.map((l) => ({ value: l, label: l }))}
                  />
                )}
                <span style={{ fontSize: 12, color: 'var(--text3)' }}>
                  展示 {filteredItems.length} / {rawItems.length} 项
                  {Number(res?.stale_hidden_count || 0) > 0 && ` · 检索阶段已过滤 ${res.stale_hidden_count} 个过时项目`}
                </span>
                {staleFoldedCount > 0 && excludeStale && (
                  <button
                    type="button"
                    className="trend-blocked-toggle"
                    style={{ marginLeft: 'auto' }}
                    onClick={() => setShowStaleResults((v) => !v)}
                  >
                    <EyeInvisibleOutlined />
                    <span>{showStaleResults ? `折叠过时 (${staleFoldedCount})` : `已折叠过时 ${staleFoldedCount} 条`}</span>
                  </button>
                )}
              </div>
            </div>
          )}
          {filteredItems.length ? (
            <section className={`trend-list${viewMode === 'compact' ? ' is-compact card' : ''}`}>
              {filteredItems.map((it) => renderCard(it, { showRank: false, isAiView: true }))}
            </section>
          ) : rawItems.length ? (
            <div className="trend-empty-wrap">
              <p style={{ color: 'var(--text3)', marginBottom: 8 }}>当前筛选条件下无匹配结果</p>
              <Button size="small" onClick={() => { setResultLang(''); setShowStaleResults(true); }}>显示全部结果</Button>
            </div>
          ) : (
            <AiSearchEmpty
              onPick={(q, pickedMode) => onSearch(q, pickedMode ? { mode: pickedMode } : undefined)}
              recent={recent}
              onClearRecent={onClearRecent}
              hasToken={hasToken}
            />
          )}
        </div>
      )}
    </>
  );
}
