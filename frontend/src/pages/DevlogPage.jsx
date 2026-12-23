import React, { useCallback, useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Tooltip } from 'antd';
import { ClockCircleOutlined, DeleteOutlined, RobotOutlined, SaveOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../lib/api.js';
import TiptapEditor from '../components/TiptapEditor.jsx';
import { useFocusScroll } from '../components/TabSearch.jsx';
import { BackToTop } from '../lib/ui.jsx';
import ReportDiffConfirm from '../components/ReportDiffConfirm.jsx';
import AiProgress from '../components/AiProgress.jsx';
import AiModelControl from '../components/AiModelControl.jsx';

const AUTOSAVE_MS = 1500;

/**
 * 开发日志正文（「记录」页的一个标签）。
 * 日期、搜索与切页守卫由 RecordsPage 持有；这里负责编辑与成文。
 * 所见即所得（TipTap 渲染即编辑），不再有编辑/分栏/预览三态。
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
  /* LLM 成文后的 Diff 确认：确认才落库 */
  const [diffConfirm, setDiffConfirm] = useState(null);
  /* 仅「一键总结」调用期间为 true：进度覆盖层只盖成文，不盖确认保存 */
  const [generating, setGenerating] = useState(false);
  const timerRef = useRef(null);
  const dayRef = useRef(day);
  const editRef = useRef(null);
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

  /* 离开（切日期 / 切标签）守卫：有改动就静默自动保存后放行，不弹「未保存」三选一 */
  useEffect(() => {
    setGuard((target) => {
      if (!dirty && !timerRef.current) return true;
      (async () => {
        const ok = await saveNow();     // flush 内部会清掉防抖定时器，快照已是最新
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

  /* 开发日志有自己的 AI 开关（devlog.llm.enabled）；旧库未拆分时回落
     report.llm.enabled。是否配好 Key 仍以连接注册表为准。
     页面每次挂载都重读，所以在设置页配好 Key 后返回本页即生效。 */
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

  const applyGenerated = (r, entry, silent = false) => {
    flushTimer();
    setEntry(entry || r.entry || null);
    setTitle(entry?.title || r.entry?.title || r.title || title);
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
          <Tooltip title="把当天屏幕记忆记录的应用使用时长追加到正文">
            <Button size="small" icon={<ClockCircleOutlined />} onClick={async () => {
              try {
                const tl = await api('GET', `/api/timeline?day=${encodeURIComponent(dayKey)}`);
                const apps = tl?.activity?.top_apps || [];
                if (!apps.length) {
                  message.info(`${dayKey} 暂无屏幕活动记录`);
                  return;
                }
                const lines = apps.map((a) => `- ${a.app}：${Math.max(1, Math.round((a.seconds || 0) / 60))} 分钟`);
                const totalMin = Math.max(1, Math.round((tl?.activity?.total_seconds || 0) / 60));
                const block = `\n\n### 屏幕活动（共 ${totalMin} 分钟）\n${lines.join('\n')}`;
                const next = (snapRef.current.content || '').trimEnd() + block;
                setContent(next);
                setDirty(true);
                scheduleSave();
                message.success('已带入当日屏幕活动分布');
              } catch (e) {
                message.error(e.message || '读取屏幕活动失败');
              }
            }}>
              带入屏幕活动
            </Button>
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

      {/* 所见即所得：TipTap 渲染即编辑，不再有编辑/分栏/预览三态 */}
      <div className={`dl-work${ring ? ' focus-hit' : ''}`}>
        <div className="dl-edit" ref={editRef}>
          <TiptapEditor
            value={content}
            placeholder="今天做了什么？记下来。"
            onSaveShortcut={() => saveNow().then((ok) => ok && message.success('已保存'))}
            onChange={(md) => edit(setContent)(md)}
          />
        </div>
        {/* 滚动在 .dl-edit 这一层，按钮挂在它外面（.dl-work 已是 relative）才不会跟着滚走 */}
        <BackToTop containerRef={editRef} />
        {generating && <AiProgress title="正在生成开发日志" />}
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
    </div>
  );
}
