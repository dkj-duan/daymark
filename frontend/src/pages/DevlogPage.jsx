import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { App as AntApp, Button, Modal, Segmented, Tooltip } from 'antd';
import {
  BoldOutlined, CheckSquareOutlined, CodeOutlined, DeleteOutlined,
  LinkOutlined, OrderedListOutlined, RobotOutlined, SaveOutlined,
  UnorderedListOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../api.js';
import { Markdown } from '../markdown.jsx';
import { useFocusScroll } from '../TabSearch.jsx';
import ReportDiffConfirm from '../ReportDiffConfirm.jsx';
import AiProgress from '../AiProgress.jsx';

const MODES = [
  { value: 'edit', label: '编辑' },
  { value: 'split', label: '分栏' },
  { value: 'preview', label: '预览' },
];
const AUTOSAVE_MS = 1500;

/**
 * 开发日志正文（「记录」页的一个标签）。
 * 日期、搜索与切页守卫由 RecordsPage 持有；这里负责编辑与成文。
 */
export default function DevlogPage({ day, setGuard, onProceed, focus = null, hl = '' }) {
  const { message, modal } = AntApp.useApp();
  const [entry, setEntry] = useState(null);
  const [title, setTitle] = useState('');
  const [content, setContent] = useState('');
  const [ready, setReady] = useState(false);
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [savedAt, setSavedAt] = useState(0);
  const [mode, setMode] = useState('preview');  // 默认预览：日志以阅读为主，编辑时再切
  const [busy, setBusy] = useState(false);
  const [llmCfg, setLlmCfg] = useState(false);
  const [useLlm, setUseLlm] = useState(false);
  const [llmSaving, setLlmSaving] = useState(false);
  const [leaving, setLeaving] = useState(false);   // 有未保存改动，正在问用户怎么处理
  /* LLM 成文后的 Diff 确认：确认才落库 */
  const [diffConfirm, setDiffConfirm] = useState(null);
  /* 仅「一键总结」调用期间为 true：进度覆盖层只盖成文，不盖确认保存 */
  const [generating, setGenerating] = useState(false);
  const areaRef = useRef(null);
  const timerRef = useRef(null);
  const targetRef = useRef(null);                 // 被守卫拦下的跳转目标 {day|tab}
  const dayRef = useRef(day);
  const snapRef = useRef({ title: '', content: '' });

  const dayKey = day.format('YYYY-MM-DD');
  useEffect(() => { dayRef.current = day; }, [day]);
  useEffect(() => { snapRef.current = { title, content }; }, [title, content]);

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

  useEffect(() => { load(day); }, [day, load]);
  useEffect(() => () => flushTimer(), []);

  /* 搜索命中点进来时滚到正文并描一圈，时长由父级控制 */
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

  /* 离开（切日期 / 切标签）前的守卫：还有改动或还有没落盘的防抖，就先问 */
  useEffect(() => {
    setGuard((target) => {
      if (!dirty && !timerRef.current) return true;
      targetRef.current = target;
      setLeaving(true);
      return false;
    });
    return () => setGuard(null);
  }, [dirty, setGuard]);

  const leave = async (save) => {
    const target = targetRef.current;
    targetRef.current = null;
    setLeaving(false);
    if (!target) return;
    if (save) {
      const ok = await saveNow();
      if (!ok) return;
    } else {
      flushTimer();
      setDirty(false);
    }
    onProceed(target);
  };

  const edit = (setter) => (e) => {
    const v = e?.target ? e.target.value : e;
    setter(v);
    setDirty(true);
    scheduleSave();
  };

  /* 把选区包进 Markdown 标记；无选区时插入占位文字并选中，直接接着打字 */
  const wrap = (before, after, placeholder) => {
    const el = areaRef.current;
    const text = snapRef.current.content;
    const start = el ? el.selectionStart : text.length;
    const end = el ? el.selectionEnd : text.length;
    const sel = text.slice(start, end) || placeholder;
    setContent(text.slice(0, start) + before + sel + after + text.slice(end));
    setDirty(true);
    scheduleSave();
    requestAnimationFrame(() => {
      if (!el) return;
      el.focus();
      el.setSelectionRange(start + before.length, start + before.length + sel.length);
    });
  };

  /* LLM 开关与设置页共用 report.llm.enabled：进来读一次，切换即写回 */
  useEffect(() => {
    api('GET', '/api/settings')
      .then((d) => {
        const llm = (d && d.report && d.report.llm) || {};
        setLlmCfg(!!(llm.has_key || llm.api_key));
        setUseLlm(!!llm.enabled);
      })
      .catch((e) => console.warn('读取 LLM 配置失败', e));
  }, []);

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

  const applyGenerated = (r, entry, silent = false) => {
    flushTimer();
    setEntry(entry || r.entry || null);
    setTitle(entry?.title || r.entry?.title || r.title || title);
    setContent(r.md || '');
    setDirty(false);
    setSavedAt(Date.now());
    if (silent) return;
    message.success(r.source === 'llm' ? '已生成（LLM 成文）' : '已生成草稿（模板拼装）');
    if (r.llm_error) message.warning(`LLM 成文未采用：${r.llm_error}`);
  };

  const doAuto = async (overwrite) => {
    setBusy(true);
    setGenerating(true);
    try {
      /* LLM 开着先出稿不落库，Diff 确认后再 /api/devlog 保存 */
      const r = await api('POST', '/api/devlog/auto',
                          { day: dayKey, overwrite, use_llm: useLlm,
                            preview: !!useLlm });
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
      /* 不要把 doAuto 的 promise 返给 antd：否则弹窗会等 LLM 生成完才关，
         和进度覆盖层叠两层；确认即关，等待反馈交给 AiProgress */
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

  const onKeyDown = (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 's') {
      e.preventDefault();
      saveNow().then((ok) => ok && message.success('已保存'));
    }
  };

  const wordCount = useMemo(() => content.replace(/\s/g, '').length, [content]);
  const status = saving ? '保存中…'
    : dirty ? '有改动未保存'
      : savedAt ? `已自动保存 ${dayjs(savedAt).format('HH:mm:ss')}`
        : ready && entry ? '已保存' : '';

  return (
    <div className="devlog-page">
      <div className="fit-none dl-actions">
        <input
          className="dl-title"
          placeholder="日志标题"
          value={title}
          maxLength={120}
          onChange={edit(setTitle)}
        />
        <div className="dl-actions-r">
          <span className={`dl-status${dirty ? ' dirty' : ''}`}>{status}</span>
          <Segmented size="small" options={MODES} value={mode} onChange={setMode} />
          <Tooltip title={llmCfg ? '生成时用大模型把素材写成日志（与设置里的 LLM 开关同步）' : '未配置模型或密钥，请到设置 → 日报 / 周报填写'}>
            <button
              type="button"
              className={`gen-pill${useLlm && llmCfg ? ' on' : ''}`}
              disabled={!llmCfg || busy || llmSaving}
              onClick={toggleLlm}
              aria-pressed={!!(useLlm && llmCfg)}
            >
              <RobotOutlined />
              <span>LLM</span>
              <span className="gen-pill-dot" aria-hidden="true" />
            </button>
          </Tooltip>
          <Tooltip title="用当天的日报记录、Git 提交、完成待办拼出结构化草稿">
            <Button size="small" icon={<RobotOutlined />} loading={busy} onClick={askAuto}>
              一键总结
            </Button>
          </Tooltip>
          <Button size="small" icon={<SaveOutlined />} disabled={!dirty} onClick={saveNow}>保存</Button>
          <Tooltip title="删除这一天">
            <Button size="small" type="text" danger icon={<DeleteOutlined />} disabled={!entry} onClick={doDelete} />
          </Tooltip>
        </div>
      </div>

      {mode !== 'preview' && (
        <div className="fit-none dl-toolbar">
          <button type="button" title="加粗" onClick={() => wrap('**', '**', '粗体')}><BoldOutlined /></button>
          <button type="button" title="行内代码" onClick={() => wrap('`', '`', 'code')}><CodeOutlined /></button>
          <button type="button" title="二级标题" onClick={() => wrap('\n## ', '', '小标题')}><span className="tb-t">H2</span></button>
          <button type="button" title="无序列表" onClick={() => wrap('\n- ', '', '事项')}><UnorderedListOutlined /></button>
          <button type="button" title="有序列表" onClick={() => wrap('\n1. ', '', '事项')}><OrderedListOutlined /></button>
          <button type="button" title="任务项" onClick={() => wrap('\n- [ ] ', '', '待办')}><CheckSquareOutlined /></button>
          <button type="button" title="代码块" onClick={() => wrap('\n```\n', '\n```\n', 'npm run build')}><CodeOutlined /></button>
          <button type="button" title="链接" onClick={() => wrap('[', '](https://)', '文字')}><LinkOutlined /></button>
          <span className="dl-tools-hint">Ctrl+S 立即保存 · 停顿 {AUTOSAVE_MS / 1000} 秒自动保存 · {wordCount} 字</span>
        </div>
      )}

      <div className={`dl-work${ring ? ' focus-hit' : ''}`}>
        {mode !== 'preview' && (
          <div className="dl-edit">
            <textarea
              ref={areaRef}
              className="dl-area"
              placeholder={'今天做了什么？记下来。\n\n支持 Markdown：## 标题、- 列表、**粗体**、`代码`、``` 代码块 ```'}
              value={content}
              onChange={edit(setContent)}
              onKeyDown={onKeyDown}
              onBlur={() => { if (dirty) saveNow(); }}
            />
          </div>
        )}
        {mode !== 'edit' && (
          <div className="dl-preview">
            {content.trim()
              ? <div className="dl-doc"><Markdown text={content} q={hl} /></div>
              : <div className="dl-preview-empty">左边写，这里就是渲染后的效果。</div>}
          </div>
        )}
        {generating && <AiProgress title="正在生成开发日志" />}
      </div>

      <Modal
        open={leaving}
        title="这一天有未保存的改动"
        onCancel={() => { targetRef.current = null; setLeaving(false); }}
        footer={[
          <Button key="stay" onClick={() => { targetRef.current = null; setLeaving(false); }}>继续编辑</Button>,
          <Button key="drop" danger onClick={() => leave(false)}>不保存离开</Button>,
          <Button key="save" type="primary" loading={saving} onClick={() => leave(true)}>保存并离开</Button>,
        ]}
      >
        <p style={{ margin: 0, color: 'var(--text2)' }}>
          {dayKey} 的正文还有改动，先保存再切走吗？
        </p>
      </Modal>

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
    </div>
  );
}
