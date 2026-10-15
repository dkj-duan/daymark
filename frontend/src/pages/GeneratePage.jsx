import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { App as AntApp, Input, Tag, Tooltip } from 'antd';
import {
  CopyOutlined, FileTextOutlined, HistoryOutlined,
  MailOutlined, ReloadOutlined, RobotOutlined, SnippetsOutlined, SendOutlined,
  ThunderboltOutlined, CheckOutlined, CloseOutlined, LeftOutlined, RightOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import isoWeek from 'dayjs/plugin/isoWeek';
import { api } from '../lib/api.js';
import { fmtTime } from '../lib/util.js';
import { PageLoading, PageEmpty } from '../lib/ui.jsx';
import { Markdown } from '../lib/markdown.jsx';
import TiptapEditor from '../components/TiptapEditor.jsx';
import ReportPreviewModal from '../components/ReportPreviewModal.jsx';
import ReportDiffConfirm from '../components/ReportDiffConfirm.jsx';
import AiProgress from '../components/AiProgress.jsx';

dayjs.extend(isoWeek);

function mdToPlain(md) {
  return String(md || '').split('\n').map((line) => {
    let s = line.replace(/\*\*(.+?)\*\*/g, '$1').replace(/`([^`]+)`/g, '$1').trim();
    if (s.startsWith('|') && s.endsWith('|')) {
      const cells = s.slice(1, -1).split('|').map((c) => c.trim());
      if (cells.every((c) => /^:?-{3,}:?$/.test(c))) return '';
      return cells.join(' | ');
    }
    if (s.startsWith('- ')) return '• ' + s.slice(2);
    if (s.startsWith('> ')) return s.slice(2);
    return s.replace(/^#{1,6}\s*/, '');
  }).filter((l) => l !== '').join('\n');
}

function parseOverview(mdText) {
  // 模板里是「**概览**：」，粗体记号夹在词与冒号之间，正则必须容下它
  const m = String(mdText || '').match(/概览\**[：:]\s*([^\n]+)/);
  if (!m) return null;
  const text = m[1].trim();
  const chips = [];
  const entries = text.match(/(\d+)\s*条工作记录/);
  const commits = text.match(/(\d+)\s*个提交/);
  const projects = text.match(/(\d+)\s*个项目/);
  const todos = text.match(/完成\s*(\d+)\s*项待办/);
  if (entries) chips.push({ key: 'e', label: '工作记录', value: entries[1] });
  if (commits) chips.push({ key: 'c', label: '代码提交', value: commits[1] });
  if (projects) chips.push({ key: 'p', label: '涉及项目', value: projects[1] });
  if (todos) chips.push({ key: 'td', label: '完成待办', value: todos[1] });
  return chips.length ? chips : null;
}

const REFINE_PRESETS = [
  { key: 'compress', label: '压缩篇幅' },
  { key: 'impact', label: '补强成果' },
  { key: 'split', label: '研发/协作' },
  { key: 'polish', label: '通顺润色' },
];

export default function GeneratePage({ openRefine = false, embedded = false, week, hl = '', setGuard = null, onProceed = null }) {
  const { message, modal } = AntApp.useApp();
  const [records, setRecords] = useState(null);
  const [md, setMd] = useState(null);
  const [busy, setBusy] = useState(false);
  /* 仅「生成」调用期间为 true：进度覆盖层只盖生成，不盖确认保存等快操作 */
  const [generating, setGenerating] = useState(false);
  const [preview, setPreview] = useState(null);
  const [useLlm, setUseLlm] = useState(false);
  const [llmCfg, setLlmCfg] = useState(false);
  const [llmSaving, setLlmSaving] = useState(false);
  const [refineOpen, setRefineOpen] = useState(!!openRefine);
  const [instruction, setInstruction] = useState('');
  const [preset, setPreset] = useState('');
  const [refineBusy, setRefineBusy] = useState(false);
  const [draft, setDraft] = useState(null);
  const [showDiff, setShowDiff] = useState(true);
  const [chat, setChat] = useState([]);
  const [historyOpen, setHistoryOpen] = useState(true);
  /* LLM 生成后的 Diff 确认：确认才落库 */
  const [diffConfirm, setDiffConfirm] = useState(null);
  /* 0 = 本周，-1 = 上周……不提供未来周；嵌入「记录」页时周期由父级给 */
  const [weekOffset, setWeekOffset] = useState(0);

  const monday = embedded ? week : dayjs().startOf('isoWeek').add(weekOffset, 'week');
  const sunday = monday.add(6, 'day');
  const period = monday.format('YYYY-MM-DD');
  const offsetNow = monday.diff(dayjs().startOf('isoWeek'), 'week');
  const isThisWeek = offsetNow === 0;
  const weekLabel = isThisWeek ? '本周' : offsetNow === -1 ? '上周' : `${-offsetNow} 周前`;
  const rangeText = `${period} ~ ${sunday.format('YYYY-MM-DD')}`;
  const dayInWeek = isThisWeek
    ? Math.min(7, Math.max(1, dayjs().diff(monday, 'day') + 1))
    : 7;

  const displayMd = draft || md?.md;
  const overviewChips = useMemo(() => parseOverview(displayMd), [displayMd]);

  const statusTag = !md ? (
    <span className="tag-soft gray">加载中</span>
  ) : draft ? (
    <span className="tag-soft purple">精修草稿</span>
  ) : md.exists ? (
    <span className="tag-soft green">已存档</span>
  ) : (
    <span className="tag-soft blue">草稿预览</span>
  );

  const load = useCallback(async () => {
    try {
      const [list, view, settings, aiStatus] = await Promise.all([
        api('GET', '/api/report/list?kind=weekly'),
        api('GET', `/api/report/view?kind=weekly&period=${period}`),
        api('GET', '/api/settings').catch(() => null),
        api('GET', '/api/ai/status').catch(() => null),
      ]);
      setRecords(list.reports);
      setMd({ md: view.md, exists: view.exists });
      setDraft(null);
      setShowDiff(true);
      const llm = settings?.report?.llm || {};
      /* 「是否已配好 AI」看连接注册表（/api/ai/status → has_any_key），
         不是旧版 report.llm.has_key——在「AI 设置」里配的 Key 不体现在后者 */
      setLlmCfg(aiStatus ? !!aiStatus.has_key : !!(llm.has_key || llm.api_key));
      setUseLlm(!!llm.enabled);
    } catch (e) { message.error(e.message); }
  }, [period, message]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => { if (openRefine) setRefineOpen(true); }, [openRefine]);

  /* 与设置页共用 report.llm.enabled：切换即写回，下次进来仍是这个状态 */
  const toggleLlm = async () => {
    const next = !useLlm;
    setUseLlm(next);
    setLlmSaving(true);
    try {
      await api('POST', '/api/settings', { report: { llm: { enabled: next } } });
    } catch (e) {
      setUseLlm(!next);
      message.error(e.message || '保存失败');
    } finally {
      setLlmSaving(false);
    }
  };

  const doGenerate = async () => {
    setBusy(true);
    setGenerating(true);
    try {
      const r = await api('POST', '/api/report/generate', {
        kind: 'weekly', period, use_llm: !!useLlm,
        /* LLM 开着先出稿不落库，Diff 确认后再 /save */
        preview: !!useLlm,
      });
      if (r.preview && r.source === 'llm' && r.template_md && r.md !== r.template_md) {
        setDiffConfirm({ polished: r.md, template: r.template_md, llmError: r.llm_error });
        message.info('已生成润色稿，对比确认后再保存');
        return;
      }
      if (r.preview) {
        await api('POST', '/api/report/save', { kind: 'weekly', period, md: r.md });
      }
      setMd({ md: r.md, exists: true });
      setDraft(null);
      message.success(r.source === 'llm' ? `${weekLabel}周报已生成（AI 润色）` : `${weekLabel}周报已生成（模板）`);
      if (r.llm_error) message.warning(`AI：${r.llm_error}`);
      const list = await api('GET', '/api/report/list?kind=weekly');
      setRecords(list.reports);
    } catch (e) { message.error(e.message); }
    finally { setBusy(false); setGenerating(false); }
  };

  const confirmDiff = async (usePolished) => {
    if (!diffConfirm) return;
    const text = usePolished ? diffConfirm.polished : diffConfirm.template;
    setBusy(true);
    try {
      await api('POST', '/api/report/save', { kind: 'weekly', period, md: text });
      setMd({ md: text, exists: true });
      setDraft(null);
      setDiffConfirm(null);
      message.success(usePolished ? `已保存润色稿到${weekLabel}周报` : `已保存模板稿到${weekLabel}周报`);
      const list = await api('GET', '/api/report/list?kind=weekly');
      setRecords(list.reports);
    } catch (e) { message.error(e.message); }
    setBusy(false);
  };

  const generate = () => {
    if (!md?.exists) return doGenerate();
    modal.confirm({
      title: `重新生成${weekLabel}周报`,
      content: `${rangeText} 已有存档，重新生成会用当前记录覆盖它。`,
      okText: '重新生成',
      cancelText: '取消',
      /* 不要返 doGenerate 的 promise：antd 会等 LLM 生成完才关窗，
         和进度覆盖层叠两层；确认即关，等待反馈交给 AiProgress */
      onOk: () => { doGenerate(); },
    });
  };

  const copy = async (fmt = 'md') => {
    const text = draft || md?.md;
    if (!text) return;
    try {
      await navigator.clipboard.writeText(fmt === 'plain' ? mdToPlain(text) : text);
      message.success(fmt === 'plain' ? '已复制纯文本' : '已复制到剪贴板');
    } catch { message.error('复制失败'); }
  };

  const sendMail = async () => {
    setBusy(true);
    try {
      const r = await api('POST', '/api/report/send', { kind: 'weekly', period });
      if (r.result === 'ok') message.success('邮件已发送');
      else message.error(`发送失败：${r.result}`);
    } catch (e) { message.error(e.message); }
    setBusy(false);
  };

  const runRefine = async (usePreset) => {
    const text = instruction.trim();
    if (!text && !usePreset) {
      message.warning('请填写要求，或点选上方预设');
      return;
    }
    setRefineBusy(true);
    try {
      const body = {
        kind: 'weekly',
        period,
        md: draft || md?.md || '',
        instruction: text,
        // 历史整段带上，由后端上下文预算决定留几轮（超临界会压成摘要）
        history: chat.slice(-40),
      };
      if (usePreset) body.preset = usePreset;
      const r = await api('POST', '/api/report/refine', body);
      if (!r.ok) message.error(r.error || '精修失败');
      else {
        setDraft(r.md);
        setShowDiff(true);
        const label = text || REFINE_PRESETS.find((p) => p.key === usePreset)?.label || '精修';
        setChat((c) => [...c,
          { role: 'user', content: label },
          { role: 'assistant', content: r.md.slice(0, 2000) }]);
        message.success('精修草稿已就绪，确认对比后再点「确认保存」');
      }
    } catch (e) { message.error(e.message); }
    setRefineBusy(false);
  };

  const applyDraft = async () => {
    if (!draft) return false;
    setBusy(true);
    try {
      await api('POST', '/api/report/save', { kind: 'weekly', period, md: draft });
      setMd({ md: draft, exists: true });
      setDraft(null);
      const list = await api('GET', '/api/report/list?kind=weekly');
      setRecords(list.reports);
      message.success(`已保存到${weekLabel}周报`);
      return true;
    } catch (e) { message.error(e.message); return false; }
    finally { setBusy(false); }
  };

  /* 切走（切标签/日期）时若有未保存的精修草稿：静默自动保存后放行，不弹窗 */
  const draftRef = useRef(draft);
  useEffect(() => { draftRef.current = draft; }, [draft]);
  const applyDraftRef = useRef(applyDraft);
  useEffect(() => { applyDraftRef.current = applyDraft; });
  useEffect(() => {
    if (!setGuard) return undefined;
    setGuard((target) => {
      if (!draftRef.current) return true;
      (async () => {
        const ok = await applyDraftRef.current();
        if (ok) onProceed?.(target);
      })();
      return false;
    });
    return () => setGuard(null);
  }, [setGuard, onProceed]);

  return (
    <div className="page-screen gen-screen">
      {/* 标题区：信息一行收齐，操作靠右分层 */}
      <div className="card gen-head">
        <div className="gen-head-main">
          <span className="ico ico-purple gen-head-ico"><SnippetsOutlined /></span>
          <div className="gen-head-text">
            <div className="gen-head-title-row">
              <h2 className="gen-head-title">{weekLabel}周报</h2>
              {!embedded && (
              <div className="gen-week-step" role="group" aria-label="切换周报周期">
                <button
                  type="button"
                  className="gen-step-btn"
                  onClick={() => setWeekOffset((v) => v - 1)}
                  title="上一周"
                  aria-label="上一周"
                >
                  <LeftOutlined />
                </button>
                {!isThisWeek && (
                  <button
                    type="button"
                    className="gen-step-back"
                    onClick={() => setWeekOffset(0)}
                    title="回到本周"
                  >
                    回到本周
                  </button>
                )}
                <button
                  type="button"
                  className="gen-step-btn"
                  onClick={() => setWeekOffset((v) => Math.min(0, v + 1))}
                  disabled={isThisWeek}
                  title="下一周"
                  aria-label="下一周"
                >
                  <RightOutlined />
                </button>
              </div>
              )}
              {statusTag}
            </div>
            <div className="gen-head-meta">
              <span className="gen-head-range">{rangeText}</span>
              <span className="gen-head-sep">·</span>
              <span>{isThisWeek ? `第 ${dayInWeek} / 7 天` : '整周已结'}</span>
              {overviewChips && overviewChips.map((c) => (
                <span key={c.key} className="gen-kpi-chip" title={c.label}>
                  <b>{c.value}</b>{c.label}
                </span>
              ))}
            </div>
            <div className="week-dots gen-head-dots" aria-label="本周进度">
              {[1, 2, 3, 4, 5, 6, 7].map((d) => (
                <span key={d} className={`week-dot${d <= dayInWeek ? ' on' : ''}`} title={`第 ${d} 天`} />
              ))}
            </div>
          </div>
        </div>

        <div className="gen-head-actions">
          {/* 主操作：一行对齐，同一高度 */}
          <div className="gen-action-bar primary" role="toolbar" aria-label="周报主操作">
            <Tooltip title={llmCfg ? '生成时用大模型润色（与「AI 设置」里的开关同步）' : '未配置模型或密钥，请到设置 → AI 设置填写'}>
              <button
                type="button"
                className={`gen-pill${useLlm && llmCfg ? ' on' : ''}`}
                disabled={!llmCfg || busy || llmSaving}
                onClick={toggleLlm}
                aria-pressed={!!(useLlm && llmCfg)}
              >
                <RobotOutlined />
                <span>AI</span>
                <span className="gen-pill-dot" aria-hidden="true" />
              </button>
            </Tooltip>
            <Tooltip title="左侧打开 AI 精修">
              <button
                type="button"
                className={`gen-pill${refineOpen ? ' on purple' : ''}`}
                onClick={() => setRefineOpen((v) => !v)}
                aria-pressed={refineOpen}
              >
                <ThunderboltOutlined />
                <span>精修</span>
              </button>
            </Tooltip>
            <button
              type="button"
              className="gen-pill solid"
              disabled={busy}
              onClick={generate}
            >
              <SendOutlined />
              <span>{busy ? '生成中…' : '生成'}</span>
            </button>
          </div>

          {/* 次操作：一行小按钮，图标+短文案，全部右对齐 */}
          <div className="gen-action-bar secondary" role="toolbar" aria-label="周报次操作">
            <button
              type="button"
              className="gen-icon-btn"
              disabled={!displayMd?.trim() || busy}
              onClick={() => copy('md')}
              title="复制 Markdown"
            >
              <CopyOutlined />
              <span>复制</span>
            </button>
            <button
              type="button"
              className="gen-icon-btn"
              disabled={!displayMd?.trim() || busy}
              onClick={() => copy('plain')}
              title="复制纯文本"
            >
              <FileTextOutlined />
              <span>纯文本</span>
            </button>
            <button
              type="button"
              className="gen-icon-btn"
              disabled={!md?.exists || busy}
              onClick={sendMail}
              title="发送邮件"
            >
              <MailOutlined />
              <span>邮件</span>
            </button>
            <span className="gen-action-div" aria-hidden="true" />
            <button
              type="button"
              className={`gen-icon-btn${historyOpen ? ' on' : ''}`}
              onClick={() => setHistoryOpen((v) => !v)}
              title={historyOpen ? '收起生成记录' : '展开生成记录'}
              aria-pressed={historyOpen}
            >
              <HistoryOutlined />
              <span>记录</span>
            </button>
            <button
              type="button"
              className="gen-icon-btn"
              onClick={load}
              disabled={busy}
              title="刷新"
              aria-label="刷新"
            >
              <ReloadOutlined />
            </button>
          </div>
        </div>
      </div>

      {/* 工作区：精修在左对照正文，记录可收起 */}
      <div className={`gen-workbench${refineOpen ? ' has-refine' : ''}${!historyOpen ? ' no-history' : ''}`}>
        {refineOpen && (
          <aside className="card gen-refine-panel" aria-label="AI 精修">
            <div className="grp-head">
              <span className="grp-title">
                <span className="ico ico-purple"><RobotOutlined /></span>
                AI 精修
              </span>
              <button type="button" className="grp-close" onClick={() => setRefineOpen(false)} aria-label="关闭精修">
                <CloseOutlined />
              </button>
            </div>
            <p className="grp-hint">
              {!llmCfg ? '请先在设置 → AI 设置配置模型与密钥。'
                : !useLlm ? '精修同样依赖 AI 开关，请先打开上方 AI。'
                  : '改写当前周报，结果在右侧预览，确认后保存。'}
            </p>

            <div className="refine-presets">
              {REFINE_PRESETS.map((p) => (
                <button
                  key={p.key}
                  type="button"
                  className={`refine-chip${preset === p.key ? ' on' : ''}`}
                  onClick={() => setPreset((cur) => (cur === p.key ? '' : p.key))}
                >
                  {p.label}
                </button>
              ))}
            </div>

            <Input.TextArea
              rows={4}
              value={instruction}
              onChange={(e) => setInstruction(e.target.value)}
              placeholder="例如：简单总结本周重点工作与风险"
              maxLength={500}
              className="refine-input"
            />

            <button
              type="button"
              className="gen-pill solid block"
              disabled={refineBusy || !llmCfg || !useLlm}
              onClick={() => runRefine(preset || undefined)}
            >
              <RobotOutlined />
              <span>{refineBusy ? '精修中…' : '开始精修'}</span>
            </button>

            <div className="refine-status">
              {refineBusy ? (
                <AiProgress variant="compact" />
              ) : draft ? (
                <>
                  <Tag color="purple">草稿就绪（未保存）</Tag>
                  <div className="refine-status-actions">
                    <button type="button" className="gen-pill solid sm" onClick={applyDraft} disabled={busy}>
                      <CheckOutlined />
                      <span>确认保存</span>
                    </button>
                    <button type="button" className="gen-icon-btn" onClick={() => setShowDiff((v) => !v)}>
                      <span>{showDiff ? '只看草稿' : '对比原文'}</span>
                    </button>
                    <button type="button" className="gen-icon-btn" onClick={() => copy('md')}>
                      <CopyOutlined />
                      <span>复制</span>
                    </button>
                    <button
                      type="button"
                      className="gen-icon-btn"
                      onClick={() => { setDraft(null); setShowDiff(true); message.info('已丢弃草稿，恢复原文'); }}
                    >
                      <span>丢弃</span>
                    </button>
                  </div>
                </>
              ) : (
                <span className="refine-status-empty">
                  精修结果先出草稿，对比原文确认后再点「确认保存」
                </span>
              )}
            </div>
          </aside>
        )}

        <section className="card gen-doc">
          <div className="gen-doc-head">
            <span className="card-title">
              <span className="ico ico-purple"><FileTextOutlined /></span>
              周报正文
              {draft && <Tag color="purple" style={{ marginLeft: 8 }}>精修预览</Tag>}
              {!draft && !md?.exists && md && <Tag color="processing" style={{ marginLeft: 8 }}>草稿</Tag>}
            </span>
            {draft && (
              <button type="button" className="card-link" onClick={() => setShowDiff((v) => !v)}>
                {showDiff ? '只看草稿' : '对比原文'}
              </button>
            )}
          </div>
          {md === null && !draft ? (
            <PageLoading minHeight={200} />
          ) : draft && showDiff ? (
            <div className="gen-diff-split">
              <div className="gen-diff-pane">
                <div className="gen-diff-pane-label">原文（存档/模板）</div>
                <div className="md-body gen-diff-pane-body">
                  <Markdown text={md?.md || ''} q={hl} />
                </div>
              </div>
              <div className="gen-diff-pane gen-diff-pane-draft">
                <div className="gen-diff-pane-label">精修草稿（未保存，可直接编辑）</div>
                <div className="md-body gen-diff-pane-body">
                  <TiptapEditor
                    value={draft}
                    placeholder="精修草稿…"
                    onSaveShortcut={applyDraft}
                    onChange={setDraft}
                  />
                </div>
              </div>
            </div>
          ) : (
            <div className="md-body gen-doc-body">
              {draft ? (
                <TiptapEditor
                  value={draft}
                  placeholder="精修草稿可直接编辑，改完点「确认保存」或 Ctrl+S"
                  onSaveShortcut={applyDraft}
                  onChange={setDraft}
                />
              ) : (
                <Markdown text={displayMd} q={hl} />
              )}
            </div>
          )}
          {generating && <AiProgress title="正在生成周报" />}
        </section>

        {historyOpen && (
          <aside className="card gen-history">
            <div className="gen-doc-head">
              <span className="card-title">生成记录</span>
              <button type="button" className="card-link" onClick={load}>刷新</button>
            </div>
            <div className="gen-timeline">
              {records === null ? (
                <PageLoading minHeight={80} />
              ) : records.length === 0 ? (
                <PageEmpty description="暂无记录，点右上角「生成」" minHeight={28} />
              ) : records.map((r, i) => (
                <div
                  key={`${r.kind}-${r.period}`}
                  className="gen-timeline-item"
                  style={{ animationDelay: `${Math.min(i, 4) * 0.04}s` }}
                  onClick={() => setPreview({ kind: r.kind, period: r.period })}
                  role="button"
                  tabIndex={0}
                  onKeyDown={(e) => { if (e.key === 'Enter') setPreview({ kind: r.kind, period: r.period }); }}
                >
                  <span className="gt-dot" />
                  <div className="gt-body">
                    <div className="gt-title">{r.kind === 'weekly' ? '周报' : '日报'} · {r.period}</div>
                    <div className="gt-meta">{fmtTime(r.created_at)}</div>
                  </div>
                </div>
              ))}
            </div>
            <div className="gen-history-foot">点击可预览历史周报</div>
          </aside>
        )}
      </div>

      <ReportPreviewModal state={preview} onClose={() => { setPreview(null); load(); }} />

      <ReportDiffConfirm
        open={!!diffConfirm}
        title={`润色对比 · ${weekLabel}周报（确认后才保存）`}
        template={diffConfirm?.template}
        polished={diffConfirm?.polished}
        llmError={diffConfirm?.llmError}
        busy={busy}
        onSavePolished={() => confirmDiff(true)}
        onSaveTemplate={() => confirmDiff(false)}
        onCancel={() => { setDiffConfirm(null); message.info('已取消，未保存'); }}
      />
    </div>
  );
}
