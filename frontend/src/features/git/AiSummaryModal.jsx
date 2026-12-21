import React, { useEffect, useMemo, useState } from 'react';
import {
  App as AntApp, Button, Checkbox, DatePicker, Input, Modal, Select, Skeleton, Space,
} from 'antd';
import {
  CheckSquareOutlined, CopyOutlined, FileMarkdownOutlined,
  FileTextOutlined, ReloadOutlined, RobotOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../../lib/api.js';
import { Markdown } from '../../lib/markdown.jsx';
import AiModelControl from '../../components/AiModelControl.jsx';
import { QUICK_RANGES, matchQuickRangeKey } from './gitUtils.js';

const MODES = [
  { key: 'changelog', title: '版本变更 Changelog', desc: '按新增 / 修复 / 优化归类，适合发版说明' },
  { key: 'standup', title: '站会 / 进度播报', desc: '精炼 5~8 条重点，直接发群同步' },
  { key: 'summary', title: '阶段工作总结', desc: '提炼整体进展、核心成果与后续关注' },
  { key: 'qa', title: '提测回归清单', desc: '生成可勾选验证项，防止遗漏边界' },
];

export default function AiSummaryModal({
  open,
  onClose,
  projects,
  authors,
  initialRepo,
  initialAuthor,
  initialRange,
  initialDay,
  initialType,
  initialHideMerges,
  initialQ,
  go,
}) {
  const { message } = AntApp.useApp();
  const [mode, setMode] = useState('changelog');
  const [projectIds, setProjectIds] = useState([]);
  const [range, setRange] = useState(null);
  const [author, setAuthor] = useState(null);
  const [hideMerges, setHideMerges] = useState(true);
  const [instruction, setInstruction] = useState('');
  const [matchCount, setMatchCount] = useState(null);
  const [counting, setCounting] = useState(false);

  const [loading, setLoading] = useState(false);
  const [result, setResult] = useState(null);
  const [err, setErr] = useState('');
  const [saving, setSaving] = useState('');

  const list = projects || [];
  const workIds = useMemo(
    () => list.filter((p) => (p.category || 'work') === 'work').map((p) => p.id),
    [list],
  );

  /* 每次打开时继承页面当前筛选（若页面未选时间范围，默认「本周」更贴合日常总结） */
  useEffect(() => {
    if (!open) {
      setResult(null);
      setErr('');
      return;
    }
    setProjectIds(initialRepo ? [initialRepo] : []);
    setAuthor(initialAuthor || null);
    setHideMerges(initialHideMerges ?? true);
    if (initialDay) {
      const d = dayjs(initialDay);
      setRange([d, d]);
    } else if (initialRange?.[0] && initialRange?.[1]) {
      setRange(initialRange);
    } else {
      setRange(QUICK_RANGES.find((r) => r.key === 'week')?.get() || null);
    }
  }, [open, initialRepo, initialAuthor, initialRange, initialDay, initialHideMerges]);

  /* 实时统计当前所选范围的提交条数 */
  useEffect(() => {
    if (!open) return undefined;
    let cancelled = false;
    setCounting(true);
    const params = new URLSearchParams({ source: 'git', page_size: '1' });
    if (projectIds.length) params.set('project_ids', projectIds.join(','));
    if (author) params.set('author', author);
    if (initialType && initialType !== 'all') params.set('commit_type', initialType);
    if (initialQ && initialQ.trim()) params.set('q', initialQ.trim());
    if (hideMerges) params.set('hide_merges', '1');
    if (range?.[0]) params.set('start_day', range[0].format('YYYY-MM-DD'));
    if (range?.[1]) params.set('end_day', range[1].format('YYYY-MM-DD'));

    api('GET', `/api/report/entries?${params}`)
      .then((d) => { if (!cancelled) setMatchCount(d.total ?? 0); })
      .catch(() => { if (!cancelled) setMatchCount(null); })
      .finally(() => { if (!cancelled) setCounting(false); });
    return () => { cancelled = true; };
  }, [open, projectIds, author, range, hideMerges, initialType, initialQ]);

  const generate = async (targetMode = mode) => {
    setMode(targetMode);
    setLoading(true);
    setErr('');
    try {
      const res = await api('POST', '/api/git/summarize', {
        project_ids: projectIds.length ? projectIds : undefined,
        author: author || undefined,
        q: initialQ?.trim() || undefined,
        commit_type: initialType && initialType !== 'all' ? initialType : undefined,
        hide_merges: hideMerges,
        start_day: range?.[0] ? range[0].format('YYYY-MM-DD') : undefined,
        end_day: range?.[1] ? range[1].format('YYYY-MM-DD') : undefined,
        instruction: instruction.trim() || undefined,
        mode: targetMode,
      });
      setResult(res);
    } catch (e) {
      setErr(e.message || 'AI 总结失败');
    }
    setLoading(false);
  };

  const copyMd = async () => {
    if (!result?.markdown) return;
    try {
      await navigator.clipboard.writeText(result.markdown);
      message.success('已复制 Markdown');
    } catch { message.warning('复制失败'); }
  };

  const saveToNotes = async () => {
    if (!result?.markdown) return;
    setSaving('note');
    try {
      const title = `${result.mode_label || 'Git 总结'} · ${result.scope_label || dayjs().format('YYYY-MM-DD')}`;
      await api('POST', '/api/notes', {
        title: title.slice(0, 80),
        body: result.markdown,
        tags: 'Git,AI总结',
        day: dayjs().format('YYYY-MM-DD'),
      });
      message.success('已存入笔记');
    } catch (e) { message.error(e.message); }
    setSaving('');
  };

  const saveToDaily = async () => {
    if (!result?.markdown) return;
    setSaving('daily');
    try {
      await api('POST', '/api/report/entries', {
        title: `${result.mode_label || 'Git 总结'}（${result.count} 条提交）`,
        content: result.markdown.slice(0, 1950),
        day: dayjs().format('YYYY-MM-DD'),
        tags: ['开发', '总结'],
      });
      message.success('已写入今日日报');
    } catch (e) { message.error(e.message); }
    setSaving('');
  };

  const quickKey = matchQuickRangeKey(range);

  return (
    <Modal
      open={open}
      onCancel={onClose}
      width={760}
      title={
        <div className="gt-ai-title">
          <RobotOutlined />
          <span>AI 提交总结</span>
          <div className="gt-ai-model-slot">
            <AiModelControl scene="git" size="small" />
          </div>
        </div>
      }
      footer={
        result ? (
          <Space wrap>
            <Button onClick={() => generate(mode)} loading={loading} icon={<ReloadOutlined />}>
              重新生成
            </Button>
            <Button onClick={copyMd} icon={<CopyOutlined />}>复制 Markdown</Button>
            <Button onClick={saveToDaily} loading={saving === 'daily'} icon={<CheckSquareOutlined />}>
              写入今日日报
            </Button>
            <Button type="primary" onClick={saveToNotes} loading={saving === 'note'} icon={<FileTextOutlined />}>
              存入笔记
            </Button>
          </Space>
        ) : (
          <Space>
            <Button onClick={onClose}>关闭</Button>
            <Button
              type="primary"
              loading={loading}
              disabled={matchCount === 0}
              icon={<RobotOutlined />}
              onClick={() => generate(mode)}
            >
              开始生成{matchCount > 0 ? `（${Math.min(matchCount, 150)} 条）` : ''}
            </Button>
          </Space>
        )
      }
    >
      <div className="gt-ai-wrap">
        <div className="gt-ai-scope-box">
          <div className="gt-ai-scope-row">
            <span className="gt-ai-lbl">总结项目</span>
            <Select
              mode="multiple"
              allowClear
              size="small"
              maxTagCount="responsive"
              style={{ flex: 1, minWidth: 220 }}
              placeholder="留空 = 全部仓库（可多选指定项目）"
              value={projectIds}
              onChange={setProjectIds}
              optionFilterProp="label"
              options={list.map((p) => ({
                value: p.id,
                label: `${p.name}${(p.category || 'work') === 'personal' ? '（个人）' : ''}`,
              }))}
            />
            {workIds.length > 0 && workIds.length < list.length && (
              <button
                type="button"
                className={`gt-toggle-chip${projectIds.length === workIds.length && workIds.every((id) => projectIds.includes(id)) ? ' on' : ''}`}
                onClick={() => setProjectIds(workIds)}
              >
                仅工作项目
              </button>
            )}
            {projectIds.length > 0 && (
              <button
                type="button"
                className="gt-toggle-chip"
                onClick={() => setProjectIds([])}
              >
                全部
              </button>
            )}
          </div>

          <div className="gt-ai-scope-row">
            <span className="gt-ai-lbl">时间范围</span>
            <div className="gt-seg-pills">
              {QUICK_RANGES.map((item) => (
                <button
                  key={item.key}
                  type="button"
                  className={`gt-pill${quickKey === item.key ? ' on' : ''}`}
                  onClick={() => setRange(item.get())}
                >
                  {item.label}
                </button>
              ))}
            </div>
            <DatePicker.RangePicker
              size="small"
              value={range}
              onChange={setRange}
              style={{ width: 210 }}
            />
          </div>

          <div className="gt-ai-scope-row">
            <span className="gt-ai-lbl">上传人</span>
            <Select
              size="small"
              allowClear
              showSearch
              optionFilterProp="label"
              style={{ width: 170 }}
              placeholder="全部上传人"
              value={author}
              onChange={setAuthor}
              options={(authors || []).map((a) => ({ value: a.author, label: `${a.author}（${a.n}）` }))}
            />
            <Checkbox checked={hideMerges} onChange={(e) => setHideMerges(e.target.checked)}>
              忽略 Merge 提交
            </Checkbox>
            <span className="gt-ai-match">
              {counting ? '统计中…' : matchCount === null ? '' : (
                matchCount === 0
                  ? <em className="bad">当前范围无匹配提交</em>
                  : <>命中 <b>{matchCount}</b> 条{matchCount > 150 ? '（送入最近 150 条）' : ''}</>
              )}
            </span>
          </div>
        </div>

        <div className="gt-ai-modes">
          {MODES.map((m) => (
            <button
              key={m.key}
              type="button"
              className={`gt-ai-mode${mode === m.key ? ' on' : ''}`}
              onClick={() => setMode(m.key)}
            >
              <span className="t">{m.title}</span>
              <span className="d">{m.desc}</span>
            </button>
          ))}
        </div>

        <Input
          size="small"
          value={instruction}
          onChange={(e) => setInstruction(e.target.value)}
          placeholder="可选补充要求（例如：面向产品经理、只强调用户可见改动、按模块分组…）"
          maxLength={400}
        />

        {loading && (
          <div className="gt-ai-box">
            <Skeleton active paragraph={{ rows: 6 }} />
          </div>
        )}

        {!loading && err && (
          <div className="gt-ai-err">
            <span>{err}</span>
            {err.includes('设置') && go && (
              <Button size="small" type="link" onClick={() => { onClose(); go('#/settings?tab=ai'); }}>
                去配置 AI 模型
              </Button>
            )}
          </div>
        )}

        {!loading && result && (
          <div className="gt-ai-box">
            <div className="gt-ai-meta">
              <span><FileMarkdownOutlined /> 已分析 <b>{result.count}</b> 条提交 · {result.scope_label}</span>
              {result.model && <span className="gt-ai-model">{result.model}</span>}
            </div>
            <div className="gt-ai-md">
              <Markdown text={result.markdown} />
            </div>
          </div>
        )}
      </div>
    </Modal>
  );
}
