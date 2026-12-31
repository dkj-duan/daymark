import React, { useEffect, useMemo, useRef, useState } from 'react';
import { App as AntApp, DatePicker, Dropdown, Tag, Tooltip } from 'antd';
import {
  BookOutlined, CheckOutlined, CloseOutlined, CopyOutlined, DownloadOutlined,
  EditOutlined, FileTextOutlined, LeftOutlined, MailOutlined, MoreOutlined,
  ReloadOutlined, RightOutlined, RobotOutlined, SendOutlined,
} from '@ant-design/icons';
import { api } from '../../lib/api.js';
import { Markdown } from '../../lib/markdown.jsx';
import TiptapEditor from '../../components/TiptapEditor.jsx';
import ReportDiffConfirm from '../../components/ReportDiffConfirm.jsx';
import AiProgress from '../../components/AiProgress.jsx';
import { BackToTop } from '../../lib/ui.jsx';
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

function ReportDocSkeleton() {
  return (
    <div className="report-doc-skel" aria-label="正在加载报告正文">
      <span className="rds-bar title" />
      <span className="rds-bar w-85" />
      <span className="rds-bar w-70" />
      <span className="rds-bar w-92" />
      <div style={{ height: 10 }} />
      <span className="rds-bar sub" />
      <span className="rds-bar w-80" />
      <span className="rds-bar w-60" />
      <span className="rds-bar w-76" />
    </div>
  );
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
  const [manualEdit, setManualEdit] = useState(false);
  const [editMd, setEditMd] = useState('');
  const [showDiff, setShowDiff] = useState(true);
  const [diffConfirm, setDiffConfirm] = useState(null);
  const [useLlm, setUseLlm] = useState(false);
  const [llmCfg, setLlmCfg] = useState(false);
  const [llmSaving, setLlmSaving] = useState(false);
  const docBodyRef = useRef(null);

  useEffect(() => {
    setDraft(null);
    setManualEdit(false);
    setEditMd('');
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

  const sheetView = view || staleView;
  const sheetKey = sheetView ? `${sheetView.kind}-${sheetView.period}` : `${kind}-${period}`;
  const displayMd = manualEdit ? editMd : (draft || sheetView?.md || '');
  const overviewChips = useMemo(() => parseOverview(displayMd), [displayMd]);
  const wordCount = useMemo(() => (displayMd || '').replace(/\s/g, '').length, [displayMd]);
  const [rangeStart, rangeEnd] = periodRange(kind, period);
  const rangeText = `${rangeStart.format('YYYY-MM-DD')} ~ ${rangeEnd.format('YYYY-MM-DD')}`;
  const progress = useMemo(() => periodProgress(kind, period), [kind, period]);
  const periodText = periodTitle(kind, period);
  const atCurrent = period === currentPeriod(kind);
  const nextAnchor = periodAnchor(kind, nextPeriod(kind, period));
  const currentAnchor = periodAnchor(kind, currentPeriod(kind));
  const canNext = !nextAnchor.isAfter(currentAnchor, 'day');

  const coverage = sheetView?.meta?.coverage || [];
  const coverUsed = coverage.filter((x) => x.source === 'report').length;
  const coverMissing = coverage.length - coverUsed;
  const lowerLabel = kind === 'annual' ? '季报' : '月报';
  const coverTitle = coverage.map((x) => (
    `${x.label}：${x.source === 'report' ? '已引用' : (x.note || '原始记录摘要')}`
  )).join('\n');

  const statusTag = !sheetView ? (
    <span className="tag-soft gray">加载中</span>
  ) : manualEdit ? (
    <span className="tag-soft orange">编辑中</span>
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
      setManualEdit(false);
      await onSaved?.();
      message.success(`${kindLabel(kind)}已生成（${r.source === 'llm' ? 'AI 润色' : '模板'}）`);
      if (r.llm_error) message.warning(`AI：${r.llm_error}`);
    } catch (e) { message.error(e.message); }
    finally { setBusy(false); setGenerating(false); }
  };

  const generate = () => {
    if (loading || busy) return;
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
      setManualEdit(false);
      await onSaved?.();
      message.success(usePolished ? '已保存润色稿' : '已保存模板稿');
    } catch (e) { message.error(e.message); }
    setBusy(false);
  };

  const startManualEdit = () => {
    setEditMd(draft || sheetView?.md || '');
    setManualEdit(true);
  };

  const cancelManualEdit = () => {
    setManualEdit(false);
    setEditMd('');
  };

  const saveManualEdit = async () => {
    if (!editMd.trim()) {
      message.warning('报告内容不能为空');
      return false;
    }
    setBusy(true);
    try {
      await api('POST', '/api/report/save', {
        kind, period, md: editMd, meta: view?.meta || sheetView?.meta || null,
      });
      setManualEdit(false);
      setDraft(null);
      await onSaved?.();
      message.success(`已保存${periodText}`);
      return true;
    } catch (e) {
      message.error(e.message || '保存失败');
      return false;
    } finally {
      setBusy(false);
    }
  };

  const copy = async (fmt = 'md') => {
    if (!displayMd.trim()) return;
    try {
      await navigator.clipboard.writeText(fmt === 'plain' ? mdToPlain(displayMd) : displayMd);
      message.success(fmt === 'plain' ? '已复制纯文本' : '已复制 Markdown');
    } catch { message.error('复制失败'); }
  };

  const downloadMd = () => {
    if (!displayMd.trim()) return;
    const blob = new Blob([displayMd], { type: 'text/markdown;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${kindLabel(kind)}-${period}.md`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    URL.revokeObjectURL(url);
    message.success(`已导出 ${kindLabel(kind)}-${period}.md`);
  };

  const saveToNotes = async () => {
    if (!displayMd.trim()) return;
    setBusy(true);
    try {
      const res = await api('POST', '/api/notes', {
        title: periodText,
        body: displayMd,
        folder: '报告归档',
        tags: kindLabel(kind),
      });
      const uid = res?.note?.uid;
      if (uid) {
        message.open({
          type: 'success',
          duration: 4,
          content: (
            <span className="report-toast-link">
              已存为笔记（报告归档）
              <button type="button" onClick={() => { location.hash = `#/notes/${uid}`; }}>
                打开查看
              </button>
            </span>
          ),
        });
      }
    } catch (e) {
      message.error(e.message || '存为笔记失败');
    } finally {
      setBusy(false);
    }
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

  const exportMenu = {
    items: [
      { key: 'plain', icon: <FileTextOutlined />, label: '复制纯文本（无 Markdown 符号）' },
      { key: 'download', icon: <DownloadOutlined />, label: `导出 ${kindLabel(kind)}-${period}.md` },
      { key: 'note', icon: <BookOutlined />, label: '存为笔记（报告归档）' },
      { type: 'divider' },
      { key: 'mail', icon: <MailOutlined />, label: '发送报告邮件', disabled: !sheetView?.exists },
    ],
    onClick: ({ key }) => {
      if (key === 'plain') copy('plain');
      else if (key === 'download') downloadMd();
      else if (key === 'note') saveToNotes();
      else if (key === 'mail') sendMail();
    },
  };

  const isSwitching = loading && !view;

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

      <div className={`report-body${refineOpen ? ' has-refine' : ''}`}>
        <div className="card report-sheet-shell">
          <div className="gen-head report-head">
            <div className="gen-head-main">
              <div className="gen-head-text">
                <div className="gen-head-title-row">
                  <h2 className="gen-head-title">{periodText}</h2>
                  {statusTag}
                  {sheetView?.meta?.source === 'llm' && <span className="tag-soft purple">AI 润色</span>}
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
                  <span className="report-range-txt">{rangeText}</span>
                  <span className="report-prog-pill">
                    <span>{progress.text}</span>
                    {progress.current && (
                      <>
                        <span className="report-prog-track"><i style={{ width: `${progress.pct}%` }} /></span>
                        <b>{progress.pct}%</b>
                      </>
                    )}
                  </span>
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
                  <div className="gen-head-meta report-kpi-row">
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
                <Tooltip title="打开 AI 精修面板">
                  <button
                    type="button"
                    className={`gen-pill${refineOpen ? ' on purple' : ''}`}
                    onClick={onRefineToggle}
                    aria-pressed={refineOpen}
                  >
                    <RobotOutlined />
                    <span>精修</span>
                  </button>
                </Tooltip>
                <button type="button" className="gen-pill solid" disabled={busy} onClick={generate}>
                  <SendOutlined />
                  <span>{busy ? '生成中…' : (view?.exists ? '重新生成' : '生成')}</span>
                </button>
              </div>
            </div>
          </div>

          <section className={`gen-doc report-doc${isSwitching ? ' is-loading' : ''}`} aria-label="报告正文">
            <div className="report-subbar">
              <div className="report-subbar-l">
                {manualEdit ? (
                  <Tag color="orange">正在编辑</Tag>
                ) : draft ? (
                  <>
                    <Tag color="purple">精修预览</Tag>
                    <button type="button" className="card-link" onClick={() => setShowDiff((v) => !v)}>
                      {showDiff ? '只看草稿' : '对比原文'}
                    </button>
                  </>
                ) : sheetView && !sheetView.exists ? (
                  <Tag color="processing">预览草稿</Tag>
                ) : (
                  <span className="report-subbar-meta">
                    {wordCount > 0 ? `${wordCount} 字 · 约 ${Math.max(1, Math.ceil(wordCount / 380))} 分钟阅读` : '报告正文'}
                  </span>
                )}
              </div>

              <div className="report-doc-acts" role="toolbar" aria-label="报告内容操作">
                {manualEdit ? (
                  <>
                    <button
                      type="button"
                      className="gen-pill solid sm"
                      disabled={busy}
                      onClick={saveManualEdit}
                    >
                      <CheckOutlined /><span>保存修改</span>
                    </button>
                    <button type="button" className="gen-icon-btn" disabled={busy} onClick={cancelManualEdit}>
                      <CloseOutlined /><span>取消</span>
                    </button>
                  </>
                ) : (
                  <>
                    {!draft && (
                      <Tooltip title="直接编辑当前报告正文">
                        <button
                          type="button"
                          className="gen-icon-btn"
                          disabled={!sheetView || busy}
                          onClick={startManualEdit}
                        >
                          <EditOutlined /><span>编辑</span>
                        </button>
                      </Tooltip>
                    )}
                    <Tooltip title="复制 Markdown">
                      <button
                        type="button"
                        className="gen-icon-btn"
                        disabled={!displayMd.trim() || busy}
                        onClick={() => copy('md')}
                        aria-label="复制 Markdown"
                      >
                        <CopyOutlined /><span>复制</span>
                      </button>
                    </Tooltip>
                    <Dropdown trigger={['click']} menu={exportMenu} disabled={!displayMd.trim() || busy}>
                      <button type="button" className="gen-icon-btn" aria-label="更多导出与操作">
                        <MoreOutlined /><span>导出</span>
                      </button>
                    </Dropdown>
                    <span className="gen-action-div" aria-hidden="true" />
                    <Tooltip title="刷新当前报告">
                      <button
                        type="button"
                        className="gen-icon-btn"
                        onClick={onRefresh}
                        disabled={busy}
                        aria-label="刷新"
                      >
                        <ReloadOutlined spin={loading} />
                      </button>
                    </Tooltip>
                  </>
                )}
              </div>
            </div>

            {!sheetView && !draft && !manualEdit ? (
              <ReportDocSkeleton />
            ) : manualEdit ? (
              <div className="gen-doc-body" ref={docBodyRef}>
                <div className="md-body report-sheet is-editing">
                  <TiptapEditor
                    value={editMd}
                    placeholder="直接编辑报告内容，Ctrl+S 快速保存…"
                    onSaveShortcut={saveManualEdit}
                    onChange={setEditMd}
                  />
                </div>
              </div>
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

            {(sheetView || draft || manualEdit) && (
              <div className="report-doc-foot">
                <span>{wordCount} 字</span>
                {wordCount > 0 && (
                  <>
                    <span className="rdf-sep">·</span>
                    <span>约 {Math.max(1, Math.ceil(wordCount / 380))} 分钟阅读</span>
                  </>
                )}
                {sheetView?.meta?.source && (
                  <>
                    <span className="rdf-sep">·</span>
                    <span>{sheetView.meta.source === 'llm' ? 'AI 润色生成' : '模板汇总生成'}</span>
                  </>
                )}
                <span className="rdf-tip">
                  {manualEdit ? 'Ctrl+S 保存修改' : '可点「编辑」微调内容，或使用「精修」AI 改写'}
                </span>
              </div>
            )}

            <BackToTop containerRef={docBodyRef} threshold={240} />
            {generating && <AiProgress title={`正在生成${kindLabel(kind)}`} />}
          </section>
        </div>

        {refineOpen && (
          <RefinePanel
            kind={kind}
            period={period}
            md={displayMd}
            llmCfg={llmCfg}
            useLlm={useLlm}
            hasDraft={!!draft}
            busy={busy}
            onEnableLlm={toggleLlm}
            onDraft={(next) => { setManualEdit(false); setDraft(next); setShowDiff(true); }}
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
