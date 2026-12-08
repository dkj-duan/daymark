import React, { useEffect, useMemo, useRef, useState } from 'react';
import { App as AntApp, DatePicker, Tag, Tooltip } from 'antd';
import {
  CopyOutlined, FileTextOutlined, LeftOutlined, MailOutlined,
  ReloadOutlined, RightOutlined, RobotOutlined, SendOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';
import { api } from '../../lib/api.js';
import { Markdown } from '../../lib/markdown.jsx';
import TiptapEditor from '../../components/TiptapEditor.jsx';
import ReportDiffConfirm from '../../components/ReportDiffConfirm.jsx';
import AiProgress from '../../components/AiProgress.jsx';
import { BackToTop, PageLoadingDeferred } from '../../lib/ui.jsx';
import RefinePanel from './RefinePanel.jsx';
import ProjectScopePicker from './ProjectScopePicker.jsx';
import AiModelControl from '../../components/AiModelControl.jsx';
import SegTabs from '../../components/SegTabs.jsx';
import {
  KIND_META, REPORT_KINDS, currentPeriod, kindLabel, nextPeriod, periodAnchor,
  periodOf, periodProgress, periodRange, periodTitle, previousPeriod,
} from '../../lib/reportPeriod.js';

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

export default function ReportWorkbench({
  kind, period, view, staleView, loading, projects, scope, scopeDirty,
  onScopeChange, onNavigate, onKind, onRefresh, onSaved,
  refineOpen, onRefineToggle, hl,
}) {
  const { message, modal } = AntApp.useApp();
  const [busy, setBusy] = useState(false);
  const [generating, setGenerating] = useState(false);
  const [draft, setDraft] = useState(null);
  const [showDiff, setShowDiff] = useState(true);
  const [diffConfirm, setDiffConfirm] = useState(null);
  const [useLlm, setUseLlm] = useState(false);
  const [llmCfg, setLlmCfg] = useState(false);
  const [llmSaving, setLlmSaving] = useState(false);
  const docBodyRef = useRef(null);

  useEffect(() => {
    setDraft(null);
    setDiffConfirm(null);
    setShowDiff(true);
  }, [kind, period]);

  useEffect(() => {
    (async () => {
      try {
        const [settings, aiStatus] = await Promise.all([
          api('GET', '/api/settings').catch(() => null),
          api('GET', '/api/ai/status').catch(() => null),
        ]);
        const report = settings?.report || {};
        const legacy = report.llm || {};
        const own = report.llm_by_kind?.[kind] || {};
        const conns = settings?.llm?.connections || [];
        const connId = own.connection_id || legacy.connection_id || '';
        const conn = conns.find((c) => c.id === connId)
          || conns.find((c) => c.id === (settings?.llm?.default_id || ''))
          || conns.find((c) => c.enabled && c.has_key)
          || null;
        setLlmCfg(conn ? !!conn.has_key
          : (aiStatus ? !!aiStatus.has_key : !!(legacy.has_key || legacy.api_key)));
        setUseLlm('enabled' in own ? !!own.enabled : !!legacy.enabled);
      } catch { /* 读不到就按未配置显示，不挡报告 */ }
    })();
  }, [kind]);

  /* 切类型/周期时 staleView 是上一份正文：先顶着旧内容，新数据到了再整体淡入，
     避免「加载占位闪一下」。头部统计仍只认当前 view，免得旧数字短暂挂在新标题下。 */
  const sheetView = view || staleView;
  const sheetKey = sheetView ? `${sheetView.kind}-${sheetView.period}` : `${kind}-${period}`;
  const displayMd = draft || sheetView?.md || '';
  const overviewChips = useMemo(() => parseOverview(draft || sheetView?.md || ''), [draft, sheetView?.md]);
  const [rangeStart, rangeEnd] = periodRange(kind, period);
  const rangeText = `${rangeStart.format('YYYY-MM-DD')} ~ ${rangeEnd.format('YYYY-MM-DD')}`;
  const progress = useMemo(() => periodProgress(kind, period), [kind, period]);
  const periodText = periodTitle(kind, period);
  const atCurrent = period === currentPeriod(kind);
  const nextAnchor = periodAnchor(kind, nextPeriod(kind, period));
  const currentAnchor = periodAnchor(kind, currentPeriod(kind));
  const canNext = !nextAnchor.isAfter(currentAnchor, 'day');

  // 头部一律跟着「当前显示的那一份」走：切类型时沿用上一份，等新数据一起换，
  // 否则标签/引用/统计会在加载间隙被清空再出现，看起来就是工具栏在闪。
  const coverage = sheetView?.meta?.coverage || [];
  const coverUsed = coverage.filter((x) => x.source === 'report').length;
  const coverMissing = coverage.length - coverUsed;
  const lowerLabel = kind === 'annual' ? '季报' : '月报';
  const coverTitle = coverage.map((x) => (
    `${x.label}：${x.source === 'report' ? '已引用' : (x.note || '原始记录摘要')}`
  )).join('\n');

  const statusTag = !sheetView ? (
    <span className="tag-soft gray">加载中</span>
  ) : draft ? (
    <span className="tag-soft purple">精修草稿</span>
  ) : sheetView.exists ? (
    <span className="tag-soft green">已存档</span>
  ) : (
    <span className="tag-soft blue">未生成</span>
  );

  const toggleLlm = async () => {
    const next = !useLlm;
    setUseLlm(next);
    setLlmSaving(true);
    try {
      await api('POST', '/api/settings', {
        report: { llm_by_kind: { [kind]: { enabled: next } } },
      });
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
        kind,
        period,
        use_llm: !!useLlm,
        preview: !!useLlm,
        scope: scope?.mode || 'work',
        project_ids: scope?.project_ids || [],
      });
      if (r.preview && r.source === 'llm' && r.template_md && r.md !== r.template_md) {
        setDiffConfirm({
          polished: r.md, template: r.template_md,
          llmError: r.llm_error, meta: r.meta,
        });
        message.info('已生成润色稿，对比确认后再保存');
        return;
      }
      if (r.preview) {
        await api('POST', '/api/report/save', {
          kind, period, md: r.md, meta: r.meta,
        });
      }
      setDraft(null);
      await onSaved?.();
      message.success(`${kindLabel(kind)}已生成（${r.source === 'llm' ? 'AI 润色' : '模板'}）`);
      if (r.llm_error) message.warning(`AI：${r.llm_error}`);
    } catch (e) { message.error(e.message); }
    finally { setBusy(false); setGenerating(false); }
  };

  const generate = () => {
    if (loading || busy) return;          // 切报告间隙旧 view 还在路上，别拿它判断是否覆盖
    if (!view?.exists) return doGenerate();
    modal.confirm({
      title: `重新生成${periodText}`,
      content: `${rangeText} 已有存档，重新生成会用当前记录覆盖它。`,
      okText: '重新生成',
      cancelText: '取消',
      onOk: () => { doGenerate(); },
    });
  };

  const confirmDiff = async (usePolished) => {
    if (!diffConfirm) return;
    const text = usePolished ? diffConfirm.polished : diffConfirm.template;
    setBusy(true);
    try {
      await api('POST', '/api/report/save', {
        kind, period, md: text, meta: diffConfirm.meta,
      });
      setDiffConfirm(null);
      setDraft(null);
      await onSaved?.();
      message.success(usePolished ? '已保存润色稿' : '已保存模板稿');
    } catch (e) { message.error(e.message); }
    setBusy(false);
  };

  const copy = async (fmt = 'md') => {
    if (!displayMd.trim()) return;
    try {
      await navigator.clipboard.writeText(fmt === 'plain' ? mdToPlain(displayMd) : displayMd);
      message.success(fmt === 'plain' ? '已复制纯文本' : '已复制到剪贴板');
    } catch { message.error('复制失败'); }
  };

  const sendMail = async () => {
    if (!view?.exists) { message.warning('请先生成并保存报告'); return; }
    setBusy(true);
    try {
      const r = await api('POST', '/api/report/send', { kind, period });
      if (r.result === 'ok') message.success('邮件已发送');
      else message.error(`发送失败：${r.result}`);
    } catch (e) { message.error(e.message); }
    setBusy(false);
  };

  const applyDraft = async () => {
    if (!draft) return false;
    setBusy(true);
    try {
      await api('POST', '/api/report/save', {
        kind, period, md: draft, meta: view?.meta || null,
      });
      setDraft(null);
      await onSaved?.();
      message.success(`已保存到${periodText}`);
      return true;
    } catch (e) { message.error(e.message); return false; }
    finally { setBusy(false); }
  };

  const discardDraft = () => {
    setDraft(null);
    setShowDiff(true);
    message.info('已丢弃草稿，恢复原文');
  };

  const goPeriod = (next) => {
    if (!next) return;
    const curAnchor = periodAnchor(kind, currentPeriod(kind));
    if (periodAnchor(kind, next).isAfter(curAnchor, 'day')) return;
    onNavigate?.(next);
  };

  const nav = (delta) => {
    const next = delta < 0 ? previousPeriod(kind, period) : nextPeriod(kind, period);
    goPeriod(next);
  };

  return (
    <div className="report-workbench">
      <div className="report-kind-fallback">
        <SegTabs
          size="sm"
          ariaLabel="报告类型"
          value={kind}
          onChange={onKind}
          items={REPORT_KINDS.map((k) => ({ value: k, label: KIND_META[k].label }))}
        />
      </div>
      <div className="gen-head report-head">
        <div className="gen-head-main">
          <span className="ico ico-purple gen-head-ico"><FileTextOutlined /></span>
          <div className="gen-head-text">
            <div className="gen-head-title-row">
              <h2 className="gen-head-title">{periodText}</h2>
              {statusTag}
              {sheetView?.meta?.source === 'llm' && <span className="tag-soft purple">AI</span>}
            </div>
            <div className="gen-head-meta report-nav-line">
              <div className="gen-week-step" role="group" aria-label="切换报告周期">
                <button type="button" className="gen-step-btn" onClick={() => nav(-1)}
                        title="上一期" aria-label="上一期">
                  <LeftOutlined />
                </button>
                <DatePicker
                  size="small"
                  variant="borderless"
                  allowClear={false}
                  value={periodAnchor(kind, period)}
                  picker={KIND_META[kind].picker}
                  format={KIND_META[kind].format}
                  onChange={(v) => v && goPeriod(periodOf(kind, v))}
                />
                <button type="button" className="gen-step-btn" onClick={() => nav(1)}
                        disabled={!canNext} title="下一期" aria-label="下一期">
                  <RightOutlined />
                </button>
                {!atCurrent && (
                  <button type="button" className="gen-step-back" onClick={() => goPeriod(currentPeriod(kind))}>
                    本期
                  </button>
                )}
              </div>
              <span>{rangeText}</span>
              <span className="gen-head-sep">·</span>
              <span>{progress.text}{progress.current ? ` · ${progress.pct}%` : ''}</span>
              <span className="gen-head-sep">·</span>
              <ProjectScopePicker
                projects={projects}
                value={scope}
                onChange={onScopeChange}
                dirty={scopeDirty}
              />
              {coverage.length > 0 && (
                <Tooltip title={coverTitle}>
                  <span className={`report-cover${coverMissing ? ' warn' : ''}`}>
                    引用{lowerLabel} {coverUsed}/{coverage.length}
                    {coverMissing > 0 ? ` · ${coverMissing} 份回退摘要` : ''}
                  </span>
                </Tooltip>
              )}
              {sheetView?.exists && !sheetView?.meta?.scope && (
                <span className="report-legacy-scope" title="这份报告生成时还没有项目范围元数据">
                  范围未记录
                </span>
              )}
              {scopeDirty && (
                <span className="report-scope-dirty">范围已改动，重新生成后生效</span>
              )}
            </div>
            {overviewChips && (
              <div className="gen-head-meta">
                {overviewChips.map((c) => (
                  <span key={c.key} className="gen-kpi-chip" title={c.label}>
                    <b>{c.value}</b>{c.label}
                  </span>
                ))}
              </div>
            )}
          </div>
        </div>

        <div className="gen-head-actions">
          <div className="gen-action-bar primary" role="toolbar" aria-label="报告主操作">
            <AiModelControl scene="report" kind={kind} />
            <Tooltip title={llmCfg ? `生成${kindLabel(kind)}时用大模型润色（当前类型独立开关）` : '未配置模型或密钥，请到设置 → AI 设置填写'}>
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
            <Tooltip title="打开 AI 精修">
              <button
                type="button"
                className={`gen-pill${refineOpen ? ' on purple' : ''}`}
                onClick={onRefineToggle}
                aria-pressed={refineOpen}
              >
                <ThunderboltOutlined />
                <span>精修</span>
              </button>
            </Tooltip>
            <button type="button" className="gen-pill solid" disabled={busy} onClick={generate}>
              <SendOutlined />
              <span>{busy ? '生成中…' : '生成'}</span>
            </button>
          </div>
        </div>
      </div>

      <div className={`report-body${refineOpen ? ' has-refine' : ''}`}>
        <section className="card gen-doc report-doc">
          <div className="gen-doc-head">
            <span className="card-title">
              <span className="ico ico-purple"><FileTextOutlined /></span>
              报告正文
              {draft && <Tag color="purple" style={{ marginLeft: 8 }}>精修预览</Tag>}
              {!draft && sheetView && !sheetView.exists && <Tag color="processing" style={{ marginLeft: 8 }}>草稿</Tag>}
            </span>
            {draft && (
              <button type="button" className="card-link" onClick={() => setShowDiff((v) => !v)}>
                {showDiff ? '只看草稿' : '对比原文'}
              </button>
            )}
            {/* 内容级操作跟着正文卡片走；顶部工具条只留生成相关（AI / 精修 / 生成） */}
            <div className="report-doc-acts" role="toolbar" aria-label="报告内容操作">
              <Tooltip title="复制 Markdown">
                <button type="button" className="gen-icon-btn" disabled={!displayMd.trim() || busy}
                        onClick={() => copy('md')} aria-label="复制 Markdown">
                  <CopyOutlined /><span>复制</span>
                </button>
              </Tooltip>
              <Tooltip title="复制纯文本">
                <button type="button" className="gen-icon-btn" disabled={!displayMd.trim() || busy}
                        onClick={() => copy('plain')} aria-label="复制纯文本">
                  <FileTextOutlined /><span>纯文本</span>
                </button>
              </Tooltip>
              <Tooltip title="发送邮件">
                <button type="button" className="gen-icon-btn" disabled={!sheetView?.exists || busy}
                        onClick={sendMail} aria-label="发送邮件">
                  <MailOutlined /><span>邮件</span>
                </button>
              </Tooltip>
              <span className="gen-action-div" aria-hidden="true" />
              <Tooltip title="刷新">
                <button type="button" className="gen-icon-btn" onClick={onRefresh} disabled={busy}
                        aria-label="刷新">
                  <ReloadOutlined />
                </button>
              </Tooltip>
            </div>
          </div>
          {!sheetView && !draft ? (
            <PageLoadingDeferred minHeight={240} />
          ) : draft && showDiff ? (
            <div className="gen-diff-split">
              <div className="gen-diff-pane">
                <div className="gen-diff-pane-label">原文（存档/模板）</div>
                <div className="md-body gen-diff-pane-body">
                  <Markdown text={view?.md || ''} q={hl} />
                </div>
              </div>
              <div className="gen-diff-pane gen-diff-pane-draft">
                <div className="gen-diff-pane-label">精修草稿（未保存，可直接编辑）</div>
                <div className="md-body gen-diff-pane-body">
                  <TiptapEditor value={draft} placeholder="精修草稿…"
                                onSaveShortcut={applyDraft} onChange={setDraft} />
                </div>
              </div>
            </div>
          ) : (
            <div className="gen-doc-body" ref={docBodyRef}>
              <div className="md-body report-sheet" key={sheetKey}>
                {draft ? (
                  <TiptapEditor value={draft}
                                placeholder="精修草稿可直接编辑，改完点「确认保存」或 Ctrl+S"
                                onSaveShortcut={applyDraft} onChange={setDraft} />
                ) : (
                  <Markdown text={displayMd} q={hl} />
                )}
              </div>
            </div>
          )}
          <BackToTop containerRef={docBodyRef} threshold={240} />
          {generating && <AiProgress title={`正在生成${kindLabel(kind)}`} />}
        </section>

        {refineOpen && (
          <RefinePanel
            kind={kind}
            period={period}
            md={displayMd}
            llmCfg={llmCfg}
            useLlm={useLlm}
            hasDraft={!!draft}
            busy={busy}
            onDraft={(next) => { setDraft(next); setShowDiff(true); }}
            onApply={applyDraft}
            onDiscard={discardDraft}
            onCopy={() => copy('md')}
            onToggleDiff={() => setShowDiff((v) => !v)}
            diffView={showDiff}
            onClose={onRefineToggle}
          />
        )}
      </div>

      <ReportDiffConfirm
        open={!!diffConfirm}
        title={`润色对比 · ${periodText}（确认后才保存）`}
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
