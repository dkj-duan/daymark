import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { DevlogSkeleton } from '../features/records/DevlogSkeleton.jsx';
import { usePagePending } from '../components/PagePreparation.jsx';
import { App as AntApp, Button, Tooltip } from 'antd';
import {
  BranchesOutlined, CheckSquareOutlined, ClockCircleOutlined, CopyOutlined,
  DeleteOutlined, FileTextOutlined, HistoryOutlined, LayoutOutlined, PlusOutlined,
  RobotOutlined, SaveOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../lib/api.js';
import TiptapEditor from '../components/TiptapEditor.jsx';
import { useFocusScroll } from '../components/TabSearch.jsx';
import { BackToTop } from '../lib/ui.jsx';
import ReportDiffConfirm from '../components/ReportDiffConfirm.jsx';
import AiProgress from '../components/AiProgress.jsx';
import AiModelControl from '../components/AiModelControl.jsx';
import ProjectTagPicker from '../components/ProjectTagPicker.jsx';
import DevlogBackfillModal from '../features/records/DevlogBackfillModal.jsx';

const AUTOSAVE_MS = 1500;
const MAT_OPEN_KEY = 'daymark_devlog_mat_open';

function loadMatOpen() {
  try {
    const v = localStorage.getItem(MAT_OPEN_KEY);
    return v == null ? true : v !== '0';
  } catch { return true; }
}

/**
 * 开发日志写作台（「记录」页标签）：
 * 左侧卡片化所见即所得编辑器 + 右侧可折叠「当日素材」面板（一键引用记录/Git/待办/屏幕活动）。
 */
export default function DevlogPage({ day, setGuard, onProceed, focus = null }) {
  const { message, modal } = AntApp.useApp();
  const [entry, setEntry] = useState(null);
  const [title, setTitle] = useState('');
  const [content, setContent] = useState('');
  const [ready, setReady] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [savedAt, setSavedAt] = useState(0);
  const [busy, setBusy] = useState(false);
  const [llmCfg, setLlmCfg] = useState(false);
  const [useLlm, setUseLlm] = useState(false);
  const [llmSaving, setLlmSaving] = useState(false);
  const [diffConfirm, setDiffConfirm] = useState(null);
  const [generating, setGenerating] = useState(false);
  const [backfillOpen, setBackfillOpen] = useState(false);

  // 右侧「当日素材」辅助栏
  const [matOpen, setMatOpen] = useState(loadMatOpen);
  const [matLoading, setMatLoading] = useState(false);
  usePagePending(!ready || matLoading);
  const [materials, setMaterials] = useState({ manual: [], git: [], todos: [], apps: [], totalSec: 0 });

  const timerRef = useRef(null);
  const dayRef = useRef(day);
  const editRef = useRef(null);
  const snapRef = useRef({ title: '', content: '' });

  const dayKey = day.format('YYYY-MM-DD');
  useEffect(() => { dayRef.current = day; }, [day]);
  useEffect(() => { snapRef.current = { title, content }; }, [title, content]);
  useEffect(() => {
    try { localStorage.setItem(MAT_OPEN_KEY, matOpen ? '1' : '0'); } catch { /* ignore */ }
  }, [matOpen]);

  const flushTimer = () => {
    if (timerRef.current) { clearTimeout(timerRef.current); timerRef.current = null; }
  };

  const load = useCallback(async (d) => {
    setReady(false);
    try {
      const r = await api('GET', `/api/devlog?day=${d.format('YYYY-MM-DD')}`);
      setEntry(r.entry || null);
      setTitle(r.entry?.title || '');
      setContent(r.entry?.content || '');
      setDirty(false);
      setSavedAt(0);
    } catch (e) { message.error(e.message); }
    setReady(true);
  }, [message]);

  const loadMaterials = useCallback(async (d) => {
    const ds = d.format('YYYY-MM-DD');
    setMatLoading(true);
    try {
      const [ent, st, tl] = await Promise.all([
        api('GET', `/api/report/entries?day=${ds}&order=asc&page_size=100`).catch(() => null),
        api('GET', `/api/stats?range=custom&start=${ds}&end=${ds}`).catch(() => null),
        api('GET', `/api/timeline?day=${encodeURIComponent(ds)}`).catch(() => null),
      ]);
      const rows = ent?.entries || [];
      setMaterials({
        manual: rows.filter((e) => e.source === 'manual'),
        git: rows.filter((e) => e.source === 'git'),
        todos: st?.completed_todos || [],
        apps: tl?.activity?.top_apps || [],
        totalSec: tl?.activity?.total_seconds || 0,
      });
    } finally {
      setMatLoading(false);
    }
  }, []);

  useEffect(() => { load(day); loadMaterials(day); }, [day, load, loadMaterials]);
  useEffect(() => () => flushTimer(), []);

  useFocusScroll(focus, [entry]);
  const ring = !!focus && focus === `devlog-${entry?.id}`;

  const flush = useCallback(async (targetDay, snapshot) => {
    flushTimer();
    setSaving(true);
    let ok = false;
    try {
      const r = await api('POST', '/api/devlog', {
        day: targetDay.format('YYYY-MM-DD'),
        title: snapshot.title, content: snapshot.content,
      });
      setEntry(r.entry || null);
      setTitle(r.entry?.title || snapshot.title);
      setDirty(false);
      setSavedAt(Date.now());
      ok = true;
    } catch (e) { message.error(`保存失败：${e.message}`); }
    setSaving(false);
    return ok;
  }, [message]);

  const saveNow = useCallback(() => flush(dayRef.current, snapRef.current), [flush]);

  const scheduleSave = useCallback(() => {
    flushTimer();
    timerRef.current = setTimeout(() => {
      timerRef.current = null;
      flush(dayRef.current, snapRef.current);
    }, AUTOSAVE_MS);
  }, [flush]);

  useEffect(() => {
    setGuard((target) => {
      if (!dirty && !timerRef.current) return true;
      (async () => {
        const ok = await saveNow();
        if (ok) onProceed(target);
        else message.error('自动保存失败，仍停留在本页');
      })();
      return false;
    });
    return () => setGuard(null);
  }, [dirty, setGuard, saveNow, onProceed, message]);

  const edit = (setter) => (e) => {
    const v = e?.target ? e.target.value : e;
    setter(v);
    setDirty(true);
    scheduleSave();
  };

  const appendMarkdown = (block, tip = '已插入正文') => {
    const cur = (snapRef.current.content || '').trimEnd();
    const next = cur ? `${cur}\n\n${block}` : block;
    setContent(next);
    setDirty(true);
    scheduleSave();
    message.success(tip);
  };

  useEffect(() => {
    Promise.all([
      api('GET', '/api/settings'),
      api('GET', '/api/ai/status').catch(() => null),
    ])
      .then(([d, st]) => {
        const own = d?.devlog?.llm || {};
        const legacy = d?.report?.llm || {};
        const conns = d?.llm?.connections || [];
        const connId = own.connection_id || legacy.connection_id || '';
        const conn = conns.find((c) => c.id === connId)
          || conns.find((c) => c.id === (d?.llm?.default_id || ''))
          || conns.find((c) => c.enabled && c.has_key)
          || null;
        setLlmCfg(conn ? !!conn.has_key
          : (st ? !!st.has_key : !!(legacy.has_key || legacy.api_key)));
        setUseLlm('enabled' in own ? !!own.enabled : !!legacy.enabled);
      })
      .catch((e) => console.warn('读取 LLM 配置失败', e));
  }, []);

  const toggleLlm = async () => {
    const next = !useLlm;
    setUseLlm(next);
    setLlmSaving(true);
    try {
      await api('POST', '/api/settings', { devlog: { llm: { enabled: next } } });
    } catch (e) {
      setUseLlm(!next);
      message.error(e.message || '保存失败');
    } finally {
      setLlmSaving(false);
    }
  };

  const applyGenerated = (r, ent, silent = false) => {
    flushTimer();
    setEntry(ent || r.entry || null);
    setTitle(ent?.title || r.entry?.title || r.title || title);
    setContent(r.md || '');
    setDirty(false);
    setSavedAt(Date.now());
    if (silent) return;
    message.success(r.source === 'llm' ? '已生成（AI 成文）' : '已生成草稿（模板拼装）');
    if (r.llm_error) message.warning(`AI 成文未采用：${r.llm_error}`);
  };

  const doAuto = async (overwrite) => {
    setBusy(true);
    setGenerating(true);
    try {
      const r = await api('POST', '/api/devlog/auto',
                          { day: dayKey, overwrite, use_llm: useLlm, preview: !!useLlm });
      if (r.preview && r.source === 'llm' && r.template_md && r.md !== r.template_md) {
        setDiffConfirm({ polished: r.md, template: r.template_md, llmError: r.llm_error, title: r.title });
        message.info('已生成日志稿，对比确认后再保存');
        return;
      }
      if (r.preview) {
        const s = await api('POST', '/api/devlog', {
          day: dayKey, title: r.title, content: r.md, source: 'auto',
        });
        applyGenerated(r, s.entry);
      } else {
        applyGenerated(r);
      }
    } catch (e) { message.error(e.message); }
    finally { setBusy(false); setGenerating(false); }
  };

  const confirmDiff = async (usePolished) => {
    if (!diffConfirm) return;
    const text = usePolished ? diffConfirm.polished : diffConfirm.template;
    setBusy(true);
    try {
      const s = await api('POST', '/api/devlog', {
        day: dayKey, title: diffConfirm.title, content: text, source: 'auto',
      });
      setDiffConfirm(null);
      applyGenerated(
        { md: text, source: usePolished ? 'llm' : 'template' }, s.entry, true);
      message.success(usePolished ? '已保存润色稿' : '已保存模板稿');
    } catch (e) { message.error(e.message); }
    setBusy(false);
  };

  const askAuto = () => {
    if (!content.trim()) { doAuto(false); return; }
    modal.confirm({
      title: '用自动总结覆盖这一篇？',
      content: '这一天已有正文，继续会用当天的记录重新生成并覆盖现有内容。',
      okText: '覆盖生成',
      cancelText: '取消',
      okButtonProps: { danger: true },
      onOk: () => { doAuto(true); },
    });
  };

  const doDelete = () => {
    if (!entry) return;
    modal.confirm({
      title: '删除这篇开发日志？',
      content: `${dayKey} 的日志将从本地删除，不可恢复。`,
      okText: '删除',
      okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await api('DELETE', `/api/devlog/${entry.id}`);
          flushTimer();
          setEntry(null); setTitle(''); setContent(''); setDirty(false);
          message.success('已删除');
        } catch (e) { message.error(e.message); }
      },
    });
  };

  const copyMarkdown = async () => {
    const md = title.trim() ? `# ${title.trim()}\n\n${content}` : content;
    if (!md.trim()) { message.info('暂无可复制内容'); return; }
    try {
      await navigator.clipboard.writeText(md);
      message.success('已复制 Markdown');
    } catch { message.error('复制失败'); }
  };

  const insertScreenActivity = () => {
    const apps = materials.apps || [];
    if (!apps.length) {
      message.info(`${dayKey} 暂无屏幕活动记录`);
      return;
    }
    const lines = apps.map((a) => `- ${a.app}：${Math.max(1, Math.round((a.seconds || 0) / 60))} 分钟`);
    const totalMin = Math.max(1, Math.round((materials.totalSec || 0) / 60));
    appendMarkdown(`### 屏幕活动（共 ${totalMin} 分钟）\n${lines.join('\n')}`, '已插入屏幕活动分布');
  };

  const insertAllMaterials = () => {
    const sections = [];
    if (materials.manual.length) {
      sections.push(`### 今日记录\n${materials.manual.map((e) => `- ${e.title ? `**${e.title}**：${e.content || ''}` : (e.content || '')}`).join('\n')}`);
    }
    if (materials.git.length) {
      sections.push(`### Git 提交\n${materials.git.map((e) => `- [${e.project_name || '项目'}] ${e.content || e.title}`).join('\n')}`);
    }
    if (materials.todos.length) {
      sections.push(`### 完成待办\n${materials.todos.map((t) => `- [x] ${t.title}`).join('\n')}`);
    }
    if (!sections.length) {
      message.info('当天暂无可插入的素材');
      return;
    }
    appendMarkdown(sections.join('\n\n'), '已将当日全部素材插入正文');
  };

  const matCount = materials.manual.length + materials.git.length + materials.todos.length;
  const wordCount = useMemo(() => (content || '').replace(/\s/g, '').length, [content]);

  const status = saving ? '保存中…'
    : dirty ? '有改动未保存'
      : savedAt ? `已自动保存 ${dayjs(savedAt).format('HH:mm:ss')}`
        : ready && entry ? '已保存' : '草稿未落盘';

  return (
    <div className="devlog-page">
      <div className={`dl-stage${matOpen ? ' has-mat' : ''}`}>
        {/* 左侧主写作卡片 */}
        <div className={`dl-main-card${ring ? ' focus-hit' : ''}`}>
          <div className="fit-none dl-actions">
            <input
              className="dl-title"
              placeholder={`${dayKey} 开发日志标题…`}
              value={title}
              maxLength={120}
              onChange={edit(setTitle)}
            />
            <div className="dl-actions-r">
              <AiModelControl scene="devlog" size="small" />
              <Tooltip title={llmCfg ? '生成时用大模型把素材写成日志（日志独立开关）' : '未配置模型或密钥，请到设置 → AI 设置填写'}>
                <Button
                  size="small"
                  type={useLlm && llmCfg ? 'primary' : 'default'}
                  icon={<RobotOutlined />}
                  disabled={!llmCfg || busy || llmSaving}
                  onClick={toggleLlm}
                  aria-pressed={!!(useLlm && llmCfg)}
                >
                  AI
                  <span className="dl-ai-dot" aria-hidden="true" />
                </Button>
              </Tooltip>
              <Tooltip title="用当天的日报记录、Git 提交、完成待办拼出结构化草稿">
                <Button size="small" type="primary" ghost icon={<RobotOutlined />} loading={busy} onClick={askAuto}>
                  一键总结
                </Button>
              </Tooltip>
              <Tooltip title="扫描近期缺少开发日志的日期并一键批量补写">
                <Button size="small" icon={<HistoryOutlined />} disabled={busy} onClick={() => setBackfillOpen(true)}>
                  补写空缺
                </Button>
              </Tooltip>
              <Tooltip title="复制整篇 Markdown">
                <Button size="small" icon={<CopyOutlined />} disabled={!content.trim()} onClick={copyMarkdown} />
              </Tooltip>
              <Tooltip title={matOpen ? '收起当日素材栏' : '展开当日素材栏（快捷引用记录/Git/待办）'}>
                <Button
                  size="small"
                  type={matOpen ? 'primary' : 'default'}
                  ghost={matOpen}
                  icon={<LayoutOutlined />}
                  onClick={() => setMatOpen((v) => !v)}
                >
                  素材{matCount > 0 ? ` ${matCount}` : ''}
                </Button>
              </Tooltip>
              <Button size="small" icon={<SaveOutlined />} disabled={!dirty} onClick={saveNow}>保存</Button>
              <Tooltip title="删除这一天">
                <Button size="small" type="text" danger icon={<DeleteOutlined />} disabled={!entry} onClick={doDelete} />
              </Tooltip>
            </div>
          </div>

          <div className="dl-work">
            <div className="dl-edit" ref={editRef}>
              {!ready ? (
                <DevlogSkeleton />
              ) : (
                <TiptapEditor
                  key={dayKey}
                  value={content}
                  placeholder="今天做了什么？记下来，或点右侧素材一键引用…"
                  onSaveShortcut={() => saveNow().then((ok) => ok && message.success('已保存'))}
                  onChange={(md) => edit(setContent)(md)}
                />
              )}
            </div>
            <BackToTop containerRef={editRef} />
            {generating && <AiProgress title="正在生成开发日志" />}
          </div>

          <div className="dl-statusbar">
            <span className={`dl-sb-dot${dirty ? ' dirty' : saving ? ' saving' : ' ok'}`} />
            <span className={`dl-status${dirty ? ' dirty' : ''}`}>{status}</span>
            <span className="dl-sb-sep">·</span>
            <span>{wordCount} 字</span>
            <span className="dl-sb-sep">·</span>
            <ProjectTagPicker kind="devlog" entityId={dayKey} go={onProceed} />
            {wordCount > 0 && (
              <>
                <span className="dl-sb-sep">·</span>
                <span>约 {Math.max(1, Math.ceil(wordCount / 350))} 分钟阅读</span>
              </>
            )}
            <span className="dl-sb-hint">Ctrl+S 快速保存</span>
          </div>
        </div>

        {/* 右侧可折叠「当日素材」面板：边看当天记录/提交/待办/屏幕活动边写日志 */}
        {matOpen && (
          <aside className="dl-mat-card" aria-label="当日素材">
            <div className="dl-mat-head">
              <div>
                <b>当日素材</b>
                <span>{dayKey}</span>
              </div>
              <Tooltip title="将当天所有记录、Git 提交与已完成待办插入正文">
                <Button
                  size="small"
                  type="link"
                  icon={<PlusOutlined />}
                  disabled={matCount === 0}
                  onClick={insertAllMaterials}
                >
                  全部插入
                </Button>
              </Tooltip>
            </div>

            <div className="dl-mat-scroll">
              {matLoading ? (
                <div className="dl-mat-skel">
                  {[0, 1, 2].map((i) => <div key={i} className="dl-mat-skel-row" />)}
                </div>
              ) : (matCount === 0 && !materials.apps.length) ? (
                <div className="dl-mat-empty">
                  <p>这一天暂无自动采集到的记录、提交或待办</p>
                </div>
              ) : (
                <>
                  {materials.manual.length > 0 && (
                    <div className="dl-mat-sec">
                      <div className="dl-mat-sec-title">
                        <FileTextOutlined /> 我的记录 ({materials.manual.length})
                      </div>
                      {materials.manual.map((e) => {
                        const line = e.title
                          ? `- **${e.title}**：${e.content || ''}`
                          : `- ${e.content || ''}`;
                        return (
                          <div className="dl-mat-item" key={e.id}>
                            <div className="dl-mat-item-txt" title={e.content || e.title}>
                              {e.title || e.content}
                            </div>
                            <Tooltip title="引用插入正文">
                              <Button
                                size="small"
                                type="text"
                                className="dl-mat-add"
                                icon={<PlusOutlined />}
                                onClick={() => appendMarkdown(line)}
                              />
                            </Tooltip>
                          </div>
                        );
                      })}
                    </div>
                  )}

                  {materials.git.length > 0 && (
                    <div className="dl-mat-sec">
                      <div className="dl-mat-sec-title">
                        <BranchesOutlined /> Git 提交 ({materials.git.length})
                      </div>
                      {materials.git.map((e) => {
                        const txt = e.content || e.title || '';
                        const line = `- [${e.project_name || '项目'}] ${txt}`;
                        return (
                          <div className="dl-mat-item" key={e.id}>
                            <div className="dl-mat-item-txt" title={txt}>
                              <em>{e.project_name || '项目'}</em> {txt}
                            </div>
                            <Tooltip title="引用插入正文">
                              <Button
                                size="small"
                                type="text"
                                className="dl-mat-add"
                                icon={<PlusOutlined />}
                                onClick={() => appendMarkdown(line)}
                              />
                            </Tooltip>
                          </div>
                        );
                      })}
                    </div>
                  )}

                  {materials.todos.length > 0 && (
                    <div className="dl-mat-sec">
                      <div className="dl-mat-sec-title">
                        <CheckSquareOutlined /> 完成待办 ({materials.todos.length})
                      </div>
                      {materials.todos.map((t) => (
                        <div className="dl-mat-item" key={t.id}>
                          <div className="dl-mat-item-txt" title={t.title}>{t.title}</div>
                          <Tooltip title="引用插入正文">
                            <Button
                              size="small"
                              type="text"
                              className="dl-mat-add"
                              icon={<PlusOutlined />}
                              onClick={() => appendMarkdown(`- [x] ${t.title}`)}
                            />
                          </Tooltip>
                        </div>
                      ))}
                    </div>
                  )}

                  {materials.apps.length > 0 && (
                    <div className="dl-mat-sec">
                      <div className="dl-mat-sec-title">
                        <span><ClockCircleOutlined /> 屏幕活动（{Math.max(1, Math.round((materials.totalSec || 0) / 60))} 分）</span>
                        <Button size="small" type="link" onClick={insertScreenActivity}>插入</Button>
                      </div>
                      <div className="dl-mat-apps">
                        {materials.apps.slice(0, 6).map((a) => {
                          const mins = Math.max(1, Math.round((a.seconds || 0) / 60));
                          const maxSec = Math.max(1, materials.apps[0]?.seconds || 1);
                          return (
                            <div className="dl-mat-app" key={a.app}>
                              <div className="dl-mat-app-top">
                                <span>{a.app}</span>
                                <b>{mins}m</b>
                              </div>
                              <div className="dl-mat-app-bar">
                                <i style={{ width: `${Math.max(8, Math.round(((a.seconds || 0) / maxSec) * 100))}%` }} />
                              </div>
                            </div>
                          );
                        })}
                      </div>
                    </div>
                  )}
                </>
              )}
            </div>
          </aside>
        )}
      </div>

      <ReportDiffConfirm
        open={!!diffConfirm}
        title={`润色对比 · ${dayKey} 开发日志（确认后才保存）`}
        template={diffConfirm?.template}
        polished={diffConfirm?.polished}
        llmError={diffConfirm?.llmError}
        busy={busy}
        onSavePolished={() => confirmDiff(true)}
        onSaveTemplate={() => confirmDiff(false)}
        onCancel={() => { setDiffConfirm(null); message.info('已取消，未保存'); }}
      />

      <DevlogBackfillModal
        open={backfillOpen}
        llmCfg={llmCfg}
        defaultUseLlm={useLlm}
        onClose={() => setBackfillOpen(false)}
        onFinished={(createdDays) => {
          if (createdDays.includes(dayKey)) load(dayRef.current);
        }}
        onJumpDay={(targetDay) => {
          if (targetDay === dayKey) load(dayRef.current);
          else onProceed?.({ day: dayjs(targetDay) });
        }}
      />
    </div>
  );
}
