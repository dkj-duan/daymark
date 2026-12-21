/* 批量重命名弹窗：AI 智能（混合模板/多模态/多轮微调/进度取消/单行重生成）
   + 模板 + 查找替换 三模式；支持锁定扩展名、实时冲突校验、自定义预设持久化。 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  App as AntApp, Button, Checkbox, Input, InputNumber, Modal, Radio, Select, Space, Tag, Tooltip,
} from 'antd';
import {
  CloseOutlined, EyeOutlined, LockOutlined, PlusOutlined, ReloadOutlined,
  RobotOutlined, SendOutlined, StopOutlined, ThunderboltOutlined, UnlockOutlined,
} from '@ant-design/icons';
import { api } from '../../lib/api.js';
import AiModelControl from '../../components/AiModelControl.jsx';

const DEFAULT_RULE = {
  mode: 'ai', template: '{name}_{n}', find: '', replace: '',
  use_regex: false, start: 1, step: 1, pad: 2,
};

const BUILTIN_PRESETS = [
  { label: '智能规范', text: '去掉无意义的编号、乱码与副本后缀，提炼清晰易读的主题名', opts: { lang: 'auto', case: 'keep', include_date: true, template: '' } },
  { label: '日期_主题', text: '提炼简洁主题名作为核心短语', opts: { lang: 'auto', case: 'snake', include_date: false, template: '{date}_{ai}' } },
  { label: '发票凭证', text: '识别发票或票据里的商户、项目和金额，整理为 商户_金额_发票', opts: { lang: 'zh', case: 'snake', include_date: false, template: '{date}_{ai}' } },
  { label: '学术论文', text: '提取年份、第一作者与简短论文标题，命名为 年份_作者_标题', opts: { lang: 'auto', case: 'snake', include_date: false, template: '' } },
  { label: '照片/截图', text: '根据图片文字、拍摄信息或画面内容提炼简洁的场景描述', opts: { lang: 'zh', case: 'snake', include_date: false, read_image_ocr: true, template: '{date}_{ai}' } },
  { label: 'kebab-case', text: '转为简洁的英文短横线命名，适合代码或静态资源', opts: { lang: 'en', case: 'kebab', include_date: false, template: '' } },
  { label: '译为中文', text: '将文件名准确翻译为简洁自然的中文主题名，去掉冗余符号', opts: { lang: 'zh', case: 'keep', include_date: false, template: '' } },
];

const SOURCE_BADGE = {
  vision: { label: '视觉', color: 'magenta', tip: '已附带缩略图供视觉模型识图' },
  content: { label: '正文', color: 'blue', tip: '已参考文件内容摘要' },
  ocr: { label: 'OCR', color: 'purple', tip: '已参考本地 OCR 识字内容' },
  exif: { label: 'EXIF', color: 'cyan', tip: '已参考图片拍摄信息' },
  media: { label: '媒体', color: 'geekblue', tip: '已参考音视频元数据' },
  sensitive: { label: '仅名', color: 'orange', tip: '凭据区文件，出于安全仅按文件名建议' },
};

const TPL_TOKENS = ['{date}', '{ai}', '{parent}', '{n:02d}', '{name}'];
const CUSTOM_PRESETS_KEY = 'vigil_fm_ai_presets_v1';
const PREFS_KEY = 'vigil_fm_ai_prefs_v1';

const INVALID_CHARS_RE = /[<>:"/\\|?*\x00-\x1f]/;
const RESERVED_NAME_RE = /^(CON|PRN|AUX|NUL|COM[1-9]|LPT[1-9])(\..*)?$/i;

function splitName(fullName, isDir = false) {
  if (isDir) return { stem: fullName, ext: '' };
  const idx = fullName.lastIndexOf('.');
  if (idx <= 0) return { stem: fullName, ext: '' };
  return { stem: fullName.slice(0, idx), ext: fullName.slice(idx) };
}

function parentOf(path) {
  const s = String(path || '').replace(/[\\/]+$/, '');
  const i = Math.max(s.lastIndexOf('\\'), s.lastIndexOf('/'));
  return i >= 0 ? s.slice(0, i).toLowerCase() : '';
}

function loadJson(key, fallback) {
  try {
    const raw = localStorage.getItem(key);
    return raw ? JSON.parse(raw) : fallback;
  } catch { return fallback; }
}

function saveJson(key, val) {
  try { localStorage.setItem(key, JSON.stringify(val)); } catch { /* 存不上不致命 */ }
}

/* 客户端实时校验：空名 / 非法字符 / 保留名 / 结尾点空格 / 批内同目录冲突 */
function validateRowsClient(list) {
  const counts = new Map();
  list.forEach((r) => {
    const nm = String(r.new || '').trim();
    if (!nm) return;
    const key = `${parentOf(r.path)}|${nm.toLowerCase()}`;
    counts.set(key, (counts.get(key) || 0) + 1);
  });
  return list.map((r) => {
    const nm = String(r.new || '');
    const trimmed = nm.trim();
    let error = '';
    if (!trimmed) error = '名称不能为空';
    else if (INVALID_CHARS_RE.test(trimmed)) error = '包含非法字符 \\ / : * ? " < > |';
    else if (/[. ]$/.test(trimmed)) error = '不能以空格或点结尾';
    else if (RESERVED_NAME_RE.test(trimmed)) error = '不能使用 Windows 系统保留名';
    else if (trimmed.length > 200) error = '名称过长（超过 200 字符）';
    else {
      const key = `${parentOf(r.path)}|${trimmed.toLowerCase()}`;
      if ((counts.get(key) || 0) > 1) error = '与批次内其他文件重名冲突';
    }
    const unchanged = trimmed === r.old;
    return { ...r, error, unchanged };
  });
}

const DEFAULT_AI_OPTS = {
  lang: 'auto',
  case: 'keep',
  include_date: true,
  read_content: true,
  read_image_ocr: false,
  use_vision: false,
  template: '',
  max_len: 50,
};

export default function FmRenameModal({ open, entries, initialMode = 'template', onClose, onDone }) {
  const { message, modal } = AntApp.useApp();
  const savedPrefs = useMemo(() => loadJson(PREFS_KEY, null), []);
  const [rule, setRule] = useState({ ...DEFAULT_RULE, mode: initialMode });
  const [rows, setRows] = useState([]);
  const [checkedMap, setCheckedMap] = useState({});
  const [previewing, setPreviewing] = useState(false);
  const [applying, setApplying] = useState(false);
  const [lockExt, setLockExt] = useState(true);
  const [filter, setFilter] = useState('all');

  // AI 专属参数（持久化偏好）
  const [aiInst, setAiInst] = useState(savedPrefs?.aiInst || BUILTIN_PRESETS[0].text);
  const [aiOpts, setAiOpts] = useState({ ...DEFAULT_AI_OPTS, ...(savedPrefs?.aiOpts || {}) });
  const [customPresets, setCustomPresets] = useState(() => {
    const arr = loadJson(CUSTOM_PRESETS_KEY, []);
    return Array.isArray(arr) ? arr : [];
  });
  const [savingPreset, setSavingPreset] = useState(false);
  const [presetName, setPresetName] = useState('');

  // 任务进度 & 多轮润色 & 上下文预览
  const [jobId, setJobId] = useState('');
  const [progress, setProgress] = useState(null); // { percent, stage, done, total }
  const [aiWarn, setAiWarn] = useState([]);
  const [aiModelUsed, setAiModelUsed] = useState('');
  const [tokensEst, setTokensEst] = useState(0);
  const [refineText, setRefineText] = useState('');
  const [regenPath, setRegenPath] = useState('');
  const [ctxOpen, setCtxOpen] = useState(false);
  const [ctxLoading, setCtxLoading] = useState(false);
  const [ctxData, setCtxData] = useState(null);
  const pollRef = useRef(null);

  const paths = useMemo(() => (entries || []).map((e) => e.path), [entries]);
  const entryMap = useMemo(() => {
    const m = new Map();
    (entries || []).forEach((e) => m.set(e.path, e));
    return m;
  }, [entries]);

  const stopPolling = useCallback(() => {
    if (pollRef.current) {
      clearInterval(pollRef.current);
      pollRef.current = null;
    }
  }, []);

  useEffect(() => () => stopPolling(), [stopPolling]);

  useEffect(() => {
    saveJson(PREFS_KEY, { aiInst, aiOpts });
  }, [aiInst, aiOpts]);

  useEffect(() => {
    if (open) {
      stopPolling();
      setRule({ ...DEFAULT_RULE, mode: initialMode || 'template' });
      setRows([]);
      setCheckedMap({});
      setAiWarn([]);
      setAiModelUsed('');
      setTokensEst(0);
      setProgress(null);
      setJobId('');
      setRefineText('');
      setCtxOpen(false);
      setCtxData(null);
      setFilter('all');
      setSavingPreset(false);
    }
  }, [open, initialMode, stopPolling]);

  const normalizeRows = useCallback((list) => (list || []).map((r) => {
    const isDir = !!entryMap.get(r.path)?.is_dir;
    const sp = splitName(r.new || r.old || '', isDir);
    return {
      ...r,
      ext: r.ext !== undefined ? r.ext : sp.ext,
      new_stem: r.new_stem !== undefined ? r.new_stem : sp.stem,
    };
  }), [entryMap]);

  /* 模板 / 查找替换模式：规则变化去抖 250ms 自动预览 */
  useEffect(() => {
    if (!open || !paths.length || rule.mode === 'ai') return undefined;
    const t = setTimeout(async () => {
      setPreviewing(true);
      try {
        const payload = {
          mode: rule.mode, template: rule.template, find: rule.find,
          replace: rule.replace, use_regex: rule.use_regex,
          start: rule.start, step: rule.step, pad: rule.pad,
        };
        const d = await api('POST', '/api/files/rename-plan', { paths, rule: payload });
        const list = normalizeRows(d.rows || []);
        setRows(list);
        const ck = {};
        list.forEach((r) => { ck[r.path] = !!(r.new && !r.error && !r.unchanged); });
        setCheckedMap(ck);
      } catch (e) {
        message.error(e.message || '预览失败');
      } finally {
        setPreviewing(false);
      }
    }, 250);
    return () => clearTimeout(t);
  }, [open, paths, rule, message, normalizeRows]);

  /* 启动 AI 任务并轮询实时进度（边出边显、可中途取消） */
  const runAiJob = async ({ targetPaths = paths, refineNote = '', extraOpts = {} } = {}) => {
    if (!targetPaths.length) return;
    stopPolling();
    setPreviewing(true);
    setAiWarn([]);
    setProgress({ percent: 4, stage: '正在启动分析任务…', done: 0, total: targetPaths.length });
    try {
      const d = await api('POST', '/api/files/rename-ai-start', {
        paths: targetPaths,
        instruction: aiInst,
        options: {
          ...aiOpts,
          ...(refineNote ? { refine_note: refineNote } : {}),
          ...extraOpts,
        },
      });
      const jid = d.job_id;
      setJobId(jid);

      const tick = async () => {
        try {
          const st = await api('GET', `/api/files/rename-ai-status?job=${encodeURIComponent(jid)}`);
          setProgress({
            percent: st.percent ?? 10,
            stage: st.stage || '处理中…',
            done: st.done ?? 0,
            total: st.total ?? targetPaths.length,
          });
          if (st.model) setAiModelUsed(st.model);
          if (st.tokens_est) setTokensEst(st.tokens_est);
          if (Array.isArray(st.rows) && st.rows.length > 0) {
            const list = normalizeRows(st.rows);
            setRows(list);
            setCheckedMap((prev) => {
              const next = { ...prev };
              list.forEach((r) => {
                if (next[r.path] === undefined || st.status !== 'running') {
                  next[r.path] = !!(r.new && !r.error && !r.unchanged && !r.pending);
                }
              });
              return next;
            });
          }
          if (st.status !== 'running') {
            stopPolling();
            setPreviewing(false);
            setJobId('');
            setAiWarn(st.warnings || []);
            if (st.status === 'error') {
              message.error(st.error || 'AI 生成失败');
            } else if (st.status === 'cancelled') {
              message.info('已取消生成，保留已返回的结果');
            } else {
              const valid = (st.rows || []).filter((r) => r.new && !r.error && !r.unchanged).length;
              message.success(refineNote ? `已完成润色（${valid} 项待改）` : `AI 已生成 ${valid} 条建议`);
              if (refineNote) setRefineText('');
            }
          }
        } catch (err) {
          stopPolling();
          setPreviewing(false);
          setJobId('');
          message.error(err.message || '获取任务进度失败');
        }
      };

      await tick();
      if (pollRef.current === null) {
        pollRef.current = setInterval(tick, 450);
      }
    } catch (e) {
      setPreviewing(false);
      setProgress(null);
      setJobId('');
      message.error(e.message || 'AI 启动失败');
    }
  };

  const cancelAiJob = async () => {
    if (!jobId) return;
    try {
      await api('POST', '/api/files/rename-ai-cancel', { job_id: jobId });
      setProgress((p) => (p ? { ...p, stage: '正在取消…' } : p));
    } catch { /* ignore */ }
  };

  /* 单行重生成：带 2 条邻居已生成样例，保持风格一致 */
  const regenerateOne = async (row) => {
    if (previewing || regenPath) return;
    setRegenPath(row.path);
    try {
      const examples = rows
        .filter((x) => x.path !== row.path && x.new && !x.unchanged && !x.error)
        .slice(0, 2)
        .map((x) => [x.old, splitName(x.new, !!entryMap.get(x.path)?.is_dir).stem]);
      const d = await api('POST', '/api/files/rename-ai-plan', {
        paths: [row.path],
        instruction: aiInst,
        options: {
          ...aiOpts,
          style_examples: examples,
          current_names: { [row.path]: row.new },
          refine_note: '请换一种更简洁准确的命名方案，不要与 current_draft 完全相同',
        },
      });
      const updated = normalizeRows(d.rows || [])[0];
      if (updated) {
        setRows((prev) => validateRowsClient(prev.map((x) => (x.path === row.path ? updated : x))));
        setCheckedMap((prev) => ({ ...prev, [row.path]: !!(updated.new && !updated.error && !updated.unchanged) }));
        message.success('已重新生成该行建议');
      }
    } catch (e) {
      message.error(e.message || '重生成失败');
    } finally {
      setRegenPath('');
    }
  };

  /* 零 Token 预览即将发送给 AI 的上下文摘要 */
  const toggleContextPreview = async () => {
    const next = !ctxOpen;
    setCtxOpen(next);
    if (!next || !paths.length) return;
    setCtxLoading(true);
    try {
      const d = await api('POST', '/api/files/rename-ai-preview-ctx', {
        paths, options: aiOpts,
      });
      setCtxData(d);
      setTokensEst(d.tokens_est || 0);
    } catch (e) {
      message.error(e.message || '读取上下文失败');
    } finally {
      setCtxLoading(false);
    }
  };

  const applyPreset = (p) => {
    setAiInst(p.text);
    setAiOpts((prev) => ({ ...DEFAULT_AI_OPTS, ...prev, ...(p.opts || {}) }));
  };

  const commitCustomPreset = () => {
    const label = presetName.trim();
    if (!label) { message.warning('请输入预设名称'); return; }
    const next = [...customPresets.filter((p) => p.label !== label), { label, text: aiInst, opts: { ...aiOpts } }];
    setCustomPresets(next);
    saveJson(CUSTOM_PRESETS_KEY, next);
    setPresetName('');
    setSavingPreset(false);
    message.success(`已保存预设「${label}」`);
  };

  const removeCustomPreset = (label) => {
    const next = customPresets.filter((p) => p.label !== label);
    setCustomPresets(next);
    saveJson(CUSTOM_PRESETS_KEY, next);
  };

  const updateRowValue = (path, val) => {
    setRows((prev) => {
      const updated = prev.map((r) => {
        if (r.path !== path) return r;
        const nextFull = lockExt && r.ext ? `${val}${r.ext}` : val;
        const sp = splitName(nextFull, !!entryMap.get(path)?.is_dir);
        return { ...r, new: nextFull, new_stem: lockExt ? val : sp.stem, adjusted: false };
      });
      return validateRowsClient(updated);
    });
    setCheckedMap((prev) => ({ ...prev, [path]: !!val.trim() }));
  };

  const activeItems = rows.filter((r) => checkedMap[r.path] && r.new?.trim() && !r.error && !r.unchanged);

  const counts = useMemo(() => ({
    all: rows.length,
    changed: rows.filter((r) => !r.unchanged && !r.error).length,
    issues: rows.filter((r) => r.error || r.adjusted).length,
    sensitive: rows.filter((r) => r.source === 'sensitive').length,
  }), [rows]);

  const visibleRows = useMemo(() => {
    if (filter === 'changed') return rows.filter((r) => !r.unchanged && !r.error);
    if (filter === 'issues') return rows.filter((r) => r.error || r.adjusted);
    if (filter === 'sensitive') return rows.filter((r) => r.source === 'sensitive');
    return rows;
  }, [rows, filter]);

  const apply = async () => {
    const items = activeItems.map((r) => ({ path: r.path, name: r.new.trim() }));
    if (!items.length) {
      message.warning('没有可应用的重命名');
      return;
    }
    setApplying(true);
    try {
      const d = await api('POST', '/api/files/rename-apply', { items });
      const okRows = (d.results || []).filter((r) => r.ok && r.renamed);
      if (d.failed?.length) {
        modal.warning({
          title: `有 ${d.failed.length} 项未完成`,
          content: d.failed.slice(0, 6).map((f) => f.error).join('；'),
        });
      }
      const undoPairs = okRows.map((r) => {
        const oldRow = rows.find((x) => x.path === r.src);
        return { newPath: r.path, oldName: oldRow?.old || '' };
      }).filter((x) => x.oldName);
      onDone?.(undoPairs);
      onClose?.();
    } catch (e) {
      message.error(e.message || '应用失败');
    } finally {
      setApplying(false);
    }
  };

  const toggleAll = (checked) => {
    const next = {};
    rows.forEach((r) => { next[r.path] = checked && !!(r.new && !r.error && !r.unchanged); });
    setCheckedMap(next);
  };

  const runRefine = () => {
    const note = refineText.trim();
    if (!note || !rows.length) return;
    const currentNames = {};
    rows.forEach((r) => { if (r.new) currentNames[r.path] = splitName(r.new, !!entryMap.get(r.path)?.is_dir).stem; });
    runAiJob({ targetPaths: paths, refineNote: note, extraOpts: { current_names: currentNames } });
  };

  const isHybrid = !!(aiOpts.template && aiOpts.template.includes('{ai}'));

  return (
    <Modal
      title={(
        <div className="fm-batch-title">
          <div className="fm-batch-title-l">
            <span>批量重命名</span>
            <span className="fm-batch-count">{paths.length} 项</span>
          </div>
          <AiModelControl scene="files" size="small" />
        </div>
      )}
      open={open}
      width={920}
      style={{ maxWidth: '94vw', top: 36 }}
      className="fm-batch-modal"
      onCancel={onClose}
      footer={(
        <div className="fm-batch-footer">
          <div className="fm-batch-footer-l">
            {rows.length > 0 && (
              <Checkbox
                checked={activeItems.length > 0 && activeItems.length === counts.changed}
                indeterminate={activeItems.length > 0 && activeItems.length < counts.changed}
                onChange={(e) => toggleAll(e.target.checked)}
              >
                全选可改项（已选 {activeItems.length}）
              </Checkbox>
            )}
            {aiModelUsed && rule.mode === 'ai' && (
              <span className="fm-muted" style={{ fontSize: 11.5 }}>模型：{aiModelUsed}</span>
            )}
            {tokensEst > 0 && rule.mode === 'ai' && (
              <span className="fm-muted" style={{ fontSize: 11.5 }}>约 {tokensEst.toLocaleString()} tokens</span>
            )}
          </div>
          <Space>
            <Button onClick={onClose}>取消</Button>
            <Button
              type="primary"
              loading={applying}
              disabled={!activeItems.length || previewing}
              onClick={apply}
            >
              应用重命名（{activeItems.length}）
            </Button>
          </Space>
        </div>
      )}
    >
      <div className="fm-batch">
        <div className="fm-batch-modebar">
          <Radio.Group
            value={rule.mode}
            optionType="button"
            buttonStyle="solid"
            options={[
              { value: 'ai', label: <><RobotOutlined /> AI 智能</> },
              { value: 'template', label: '模板' },
              { value: 'replace', label: '查找替换' },
            ]}
            onChange={(e) => {
              stopPolling();
              setPreviewing(false);
              setProgress(null);
              setRule((r) => ({ ...r, mode: e.target.value }));
              setRows([]);
              setCheckedMap({});
              setFilter('all');
            }}
          />
          <Space size={8}>
            {rule.mode === 'ai' && (
              <Button icon={<EyeOutlined />} type={ctxOpen ? 'default' : 'text'} size="small" onClick={toggleContextPreview}>
                {ctxOpen ? '收起摘要' : '查看上下文'}
              </Button>
            )}
            {rule.mode === 'ai' && previewing && jobId ? (
              <Button danger icon={<StopOutlined />} onClick={cancelAiJob}>取消生成</Button>
            ) : rule.mode === 'ai' ? (
              <Button
                type="primary"
                icon={<ThunderboltOutlined />}
                loading={previewing}
                disabled={!paths.length}
                onClick={() => runAiJob({ targetPaths: paths })}
              >
                {rows.length ? '重新生成' : '生成 AI 建议'}
              </Button>
            ) : null}
          </Space>
        </div>

        {rule.mode === 'ai' && (
          <div className="fm-ai-panel">
            <div className="fm-ai-presets">
              {BUILTIN_PRESETS.map((p) => (
                <button key={p.label} type="button" className="fm-idx-chip-btn" onClick={() => applyPreset(p)}>
                  {p.label}
                </button>
              ))}
              {customPresets.map((p) => (
                <span key={`c-${p.label}`} className="fm-ai-preset-custom">
                  <button type="button" className="fm-idx-chip-btn on" onClick={() => applyPreset(p)}>
                    {p.label}
                  </button>
                  <button type="button" className="fm-ai-preset-del" title="删除此预设" onClick={() => removeCustomPreset(p.label)}>
                    <CloseOutlined />
                  </button>
                </span>
              ))}
              {savingPreset ? (
                <span className="fm-ai-preset-save">
                  <Input
                    size="small"
                    placeholder="预设名"
                    value={presetName}
                    onChange={(e) => setPresetName(e.target.value)}
                    onPressEnter={commitCustomPreset}
                    style={{ width: 96 }}
                    autoFocus
                  />
                  <Button size="small" type="primary" onClick={commitCustomPreset}>存</Button>
                  <Button size="small" type="text" onClick={() => { setSavingPreset(false); setPresetName(''); }}>取消</Button>
                </span>
              ) : (
                <button type="button" className="fm-idx-chip-btn dashed" onClick={() => setSavingPreset(true)}>
                  <PlusOutlined /> 保存当前
                </button>
              )}
            </div>

            <Input.TextArea
              rows={2}
              value={aiInst}
              onChange={(e) => setAiInst(e.target.value)}
              placeholder="输入自然语言命名规则，例如：去掉(1)和副本，提炼简洁主题名"
            />

            <div className="fm-ai-hybrid">
              <span className="fm-muted" style={{ flex: 'none' }}>模板骨架</span>
              <Input
                size="small"
                allowClear
                value={aiOpts.template}
                onChange={(e) => setAiOpts((o) => ({ ...o, template: e.target.value }))}
                placeholder="可选，如 {date}_{ai} 或 {parent}_{ai}_{n:02d}（含 {ai} 时由程序锁死其他字段）"
              />
              <div className="fm-ai-tokens">
                {TPL_TOKENS.map((tok) => (
                  <button
                    key={tok}
                    type="button"
                    className="fm-ai-token"
                    onClick={() => setAiOpts((o) => ({
                      ...o,
                      template: o.template ? `${o.template}_${tok}` : tok,
                    }))}
                  >
                    {tok}
                  </button>
                ))}
              </div>
            </div>

            <div className="fm-ai-opts">
              <Space size={10} wrap>
                <span className="fm-muted">语言</span>
                <Select
                  size="small" style={{ width: 82 }} value={aiOpts.lang}
                  onChange={(v) => setAiOpts((o) => ({ ...o, lang: v }))}
                  options={[{ value: 'auto', label: '自动' }, { value: 'zh', label: '中文' }, { value: 'en', label: '英文' }]}
                />
                <span className="fm-muted">风格</span>
                <Select
                  size="small" style={{ width: 96 }} value={aiOpts.case}
                  onChange={(v) => setAiOpts((o) => ({ ...o, case: v }))}
                  options={[
                    { value: 'keep', label: '自然保持' }, { value: 'snake', label: '下划线 _' },
                    { value: 'kebab', label: '短横线 -' }, { value: 'lower', label: '全小写' },
                  ]}
                />
                {!isHybrid && (
                  <Checkbox checked={aiOpts.include_date} onChange={(e) => setAiOpts((o) => ({ ...o, include_date: e.target.checked }))}>
                    体现日期
                  </Checkbox>
                )}
                <Checkbox checked={aiOpts.read_content} onChange={(e) => setAiOpts((o) => ({ ...o, read_content: e.target.checked }))}>
                  读内容
                </Checkbox>
                <Checkbox checked={aiOpts.read_image_ocr} onChange={(e) => setAiOpts((o) => ({ ...o, read_image_ocr: e.target.checked }))}>
                  图片OCR
                </Checkbox>
                <Tooltip title="将压缩缩略图发给多模态模型识别画面内容（需当前模型支持 Vision）">
                  <Checkbox checked={aiOpts.use_vision} onChange={(e) => setAiOpts((o) => ({ ...o, use_vision: e.target.checked }))}>
                    视觉识图
                  </Checkbox>
                </Tooltip>
              </Space>
            </div>

            {progress && (previewing || progress.percent < 100) && (
              <div className="fm-ai-prog">
                <div className="fm-ai-prog-head">
                  <span>{progress.stage}</span>
                  <span>{progress.percent}%</span>
                </div>
                <div className="fm-ai-prog-track">
                  <div className="fm-ai-prog-bar" style={{ width: `${Math.max(4, progress.percent)}%` }} />
                </div>
              </div>
            )}

            {rows.length > 0 && !previewing && (
              <div className="fm-ai-refine">
                <Input
                  size="small"
                  value={refineText}
                  onChange={(e) => setRefineText(e.target.value)}
                  onPressEnter={runRefine}
                  placeholder="多轮微调：基于当前结果继续润色，例如「精简到 12 字以内」「去掉公司名前缀」"
                />
                <Button size="small" icon={<SendOutlined />} disabled={!refineText.trim()} onClick={runRefine}>
                  微调
                </Button>
              </div>
            )}

            {aiWarn.length > 0 && <div className="fm-idx-alert">{aiWarn.join('；')}</div>}
          </div>
        )}

        {rule.mode === 'ai' && ctxOpen && (
          <div className="fm-ai-ctx-box fm-scroll">
            <div className="fm-ai-ctx-head">
              <span>发送内容预览（隐私透明，零 Token）</span>
              {ctxData?.tokens_est ? <span>估算总计 ~{ctxData.tokens_est.toLocaleString()} tokens</span> : null}
            </div>
            {ctxLoading ? <div className="fm-muted" style={{ padding: '6px 0' }}>正在采集文件摘要…</div>
              : (ctxData?.items || []).map((item) => {
                const badge = SOURCE_BADGE[item.source];
                return (
                  <div className="fm-ai-ctx-row" key={item.path}>
                    <span className="fm-ai-ctx-name" title={item.old}>{item.old}</span>
                    {badge ? <Tag color={badge.color} className="fm-batch-tag">{badge.label}</Tag>
                      : <Tag className="fm-batch-tag">文件名</Tag>}
                    <span className="fm-ai-ctx-snip" title={item.preview || ''}>
                      {item.source === 'sensitive' ? '凭据区，已拦截正文' : (item.preview || '仅发送文件名/目录/日期')}
                    </span>
                    <span className="fm-muted" style={{ flex: 'none' }}>~{item.tokens_est}t</span>
                  </div>
                );
              })}
          </div>
        )}

        {rule.mode === 'template' ? (
          <>
            <div className="fm-batch-line">
              <span className="fm-idx-label">模板</span>
              <Input value={rule.template} placeholder="{name}_{n}"
                onChange={(e) => setRule((r) => ({ ...r, template: e.target.value }))} />
            </div>
            <div className="fm-batch-line">
              <span className="fm-muted">
                可用 {'{name} {n} {date} {parent} {ext}'}；不写 {'{ext}'} 时自动保留原扩展名
              </span>
            </div>
            <div className="fm-batch-line">
              <span className="fm-idx-label">编号</span>
              <span className="fm-muted">起始</span>
              <InputNumber size="small" min={0} value={rule.start}
                onChange={(v) => setRule((r) => ({ ...r, start: v ?? 1 }))} />
              <span className="fm-muted">步长</span>
              <InputNumber size="small" min={1} value={rule.step}
                onChange={(v) => setRule((r) => ({ ...r, step: v ?? 1 }))} />
              <span className="fm-muted">补零</span>
              <InputNumber size="small" min={0} max={8} value={rule.pad}
                onChange={(v) => setRule((r) => ({ ...r, pad: v ?? 0 }))} />
            </div>
          </>
        ) : null}

        {rule.mode === 'replace' ? (
          <div className="fm-batch-line">
            <Input value={rule.find} placeholder="查找内容"
              onChange={(e) => setRule((r) => ({ ...r, find: e.target.value }))} />
            <Input value={rule.replace} placeholder="替换为"
              onChange={(e) => setRule((r) => ({ ...r, replace: e.target.value }))} />
            <Checkbox checked={rule.use_regex}
              onChange={(e) => setRule((r) => ({ ...r, use_regex: e.target.checked }))}>
              正则
            </Checkbox>
          </div>
        ) : null}

        {rows.length > 0 && (
          <div className="fm-batch-subbar">
            <div className="fm-batch-filters">
              {[
                ['all', `全部 ${counts.all}`],
                ['changed', `有改动 ${counts.changed}`],
                ['issues', `冲突/错 ${counts.issues}`],
                ...(counts.sensitive ? [['sensitive', `仅名 ${counts.sensitive}`]] : []),
              ].map(([k, lbl]) => (
                <button
                  key={k}
                  type="button"
                  className={`fm-batch-pill${filter === k ? ' on' : ''}`}
                  onClick={() => setFilter(k)}
                >
                  {lbl}
                </button>
              ))}
            </div>
            <button
              type="button"
              className={`fm-batch-lock${lockExt ? ' on' : ''}`}
              title="开启后仅编辑主干名，防止误删扩展名"
              onClick={() => setLockExt((v) => !v)}
            >
              {lockExt ? <LockOutlined /> : <UnlockOutlined />}
              <span>{lockExt ? '锁定扩展名' : '允许改扩展名'}</span>
            </button>
          </div>
        )}

        <div className="fm-batch-preview fm-scroll">
          {visibleRows.map((r, idx) => {
            const badge = rule.mode === 'ai' ? SOURCE_BADGE[r.source] : null;
            const isDir = !!entryMap.get(r.path)?.is_dir;
            const sp = splitName(r.new || '', isDir);
            const displayVal = lockExt ? (r.ext ? sp.stem : (r.new || '')) : (r.new || '');
            return (
              <div
                className={`fm-batch-row fm-batch-row-ed${r.error ? ' err' : ''}${r.pending ? ' pending' : ''}`}
                key={r.path}
                style={{ animationDelay: `${Math.min(idx, 18) * 18}ms` }}
              >
                <Checkbox
                  checked={!!checkedMap[r.path]}
                  disabled={!!r.error || !!r.pending}
                  onChange={(e) => setCheckedMap((prev) => ({ ...prev, [r.path]: e.target.checked }))}
                />
                <span className="fm-batch-old" title={r.old}>{r.old}</span>
                <span className="fm-batch-arrow">→</span>
                <div className="fm-batch-new-wrap">
                  <div className="fm-batch-input-group">
                    <Input
                      size="small"
                      value={displayVal}
                      status={r.error ? 'error' : undefined}
                      disabled={!!r.pending}
                      onChange={(e) => updateRowValue(r.path, e.target.value)}
                    />
                    {lockExt && r.ext && <span className="fm-batch-ext">{r.ext}</span>}
                  </div>
                  {badge && (
                    <Tooltip title={r.reason ? `${badge.tip} · ${r.reason}` : badge.tip}>
                      <Tag color={badge.color} className="fm-batch-tag">{badge.label}</Tag>
                    </Tooltip>
                  )}
                  {r.pending && <Tag className="fm-batch-tag">等待中</Tag>}
                  {!r.error && !r.pending && r.adjusted && <Tag color="gold" className="fm-batch-tag">去重</Tag>}
                  {!r.error && !r.pending && r.unchanged && !r.adjusted && <Tag className="fm-batch-tag">未变</Tag>}
                  {r.error && <Tooltip title={r.error}><Tag color="red" className="fm-batch-tag">错</Tag></Tooltip>}
                  {rule.mode === 'ai' && (
                    <Tooltip title="单独重新生成这一行">
                      <button
                        type="button"
                        className="fm-batch-regen"
                        disabled={previewing || !!regenPath}
                        onClick={() => regenerateOne(r)}
                      >
                        <ReloadOutlined spin={regenPath === r.path} />
                      </button>
                    </Tooltip>
                  )}
                </div>
              </div>
            );
          })}
          {!visibleRows.length ? (
            <div className="fm-empty">
              {previewing
                ? (rule.mode === 'ai' ? 'AI 正在分析文件并逐批生成建议…' : '预览计算中…')
                : rows.length > 0
                  ? '当前筛选下没有匹配的条目'
                  : (rule.mode === 'ai'
                    ? '选好预设或写下命名规则，点「生成 AI 建议」即可预览（支持模板填槽、多轮微调与单行重生成）'
                    : '输入规则后这里显示 旧名 → 新名 对照')}
            </div>
          ) : null}
        </div>
      </div>
    </Modal>
  );
}
