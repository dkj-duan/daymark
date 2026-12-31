/* 节点检查器——全站唯一的节点参数编辑入口（画布右侧，随选中滑出）。
 *
 * 2026-10 重构：替代原「点节点开弹窗」的交互——参数调整期间画布始终可见，
 * 改一个参数能立刻看到卡片摘要跟着变，单步调试也不用来回开关弹窗。
 * 仍是唯一入口：选中即开、点空白处即关，不存在第二套编辑界面。
 *
 * 字段 schema 来自 GET /api/auto/node_types——后端加字段这里不写死。
 * 两件调试利器与旧弹窗同语义：
 *   · AI 帮你写：一句话生成本节点参数（带上级卡片与任务目标）；
 *   · 单步执行：按当前画布的图只跑到本节点（含上游），结果就地展示。
 */
import React, { Suspense, useEffect, useMemo, useRef, useState } from 'react';
import {
  App as AntApp, Button, Input, InputNumber, Popconfirm, Popover, Select, Switch, Tag, Tooltip,
} from 'antd';
import {
  AppstoreOutlined, CloseOutlined, CloudServerOutlined, CodeOutlined, DatabaseOutlined, CheckSquareOutlined,
  FileTextOutlined, FilterOutlined, InboxOutlined, DeleteOutlined,
  FolderOpenOutlined, FunctionOutlined, NodeIndexOutlined,
  PlayCircleOutlined, RobotOutlined, ThunderboltOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import AutoResult from './AutoResult.jsx';

const TONE = {
  cyan: 'var(--cyan)',
  purple: 'var(--purple)',
  blue: 'var(--primary)',
  gold: 'var(--gold)',
  pink: 'var(--pink)',
  green: 'var(--green)',
  orange: 'var(--orange)',
};

const TYPE_ICON = {
  database: <DatabaseOutlined />,
  sparkles: <RobotOutlined />,
  terminal: <CodeOutlined />,
  ssh: <CloudServerOutlined />,
  function: <FunctionOutlined />,
  branch: <NodeIndexOutlined />,
  check: <CheckSquareOutlined />,
  note: <FileTextOutlined />,
  inbox: <InboxOutlined />,
  filter: <FilterOutlined />,
  batch: <AppstoreOutlined />,
};

const VAR_FIELD_KEYS = new Set([
  'url', 'headers', 'params', 'body', 'command', 'prompt',
  'criteria', 'expression', 'template', 'title', 'path', 'content',
]);

const ENV_TAG_LABEL = {
  prod: '生产',
  staging: '预发',
  test: '测试',
  dev: '开发',
};

const LANG_CHIP = {
  python: 'PYTHON',
  javascript: 'JS',
};

// JSON 编辑器按需加载：CodeMirror 只在打开节点编辑且用到 JSON 模式时下载
const JsonCodeEditor = React.lazy(() => import('./JsonCodeEditor.jsx'));

/** 主窗深浅色跟随（html[data-theme] 由主题系统维护）——CodeMirror 配色要同步。 */
function useDarkTheme() {
  const [dark, setDark] = useState(
    () => document.documentElement.dataset.theme === 'dark');
  useEffect(() => {
    const el = document.documentElement;
    const observer = new MutationObserver(() => {
      setDark(el.dataset.theme === 'dark');
    });
    observer.observe(el, { attributes: true, attributeFilter: ['data-theme'] });
    return () => observer.disconnect();
  }, []);
  return dark;
}

/** 按 show_if 判断字段当前是否该显示（如 SQL 只在来源=sqlite 时出现）。 */
function fieldVisible(field, params) {
  if (!field?.show_if) return true;
  return Object.entries(field.show_if).every(([key, values]) =>
    (values || []).includes((params || {})[key]));
}

function Field({ label, required, help, extra, children }) {
  return (
    <div className="auto-fm">
      <div className="auto-fm-label">
        <span>
          {label}
          {required ? <span className="auto-fm-req">*</span> : null}
        </span>
        {extra}
      </div>
      {children}
      {help ? <div className="auto-fm-help">{help}</div> : null}
    </div>
  );
}

export default function AutoNodePanel({
  node, spec, graph, goal, hidden, sourcesMeta, onPatch, onDelete, onClose,
}) {
  const { message } = AntApp.useApp();
  const cmDark = useDarkTheme();
  const [hint, setHint] = useState('');
  const [genBusy, setGenBusy] = useState(false);
  const [testBusy, setTestBusy] = useState(false);
  const [testRes, setTestRes] = useState(null);

  // 180ms 纯 GPU 滑出淡出关闭动效：node 置空时保留上一帧快照播放退场，然后卸载
  const [cached, setCached] = useState(() => (node && spec ? { node, spec } : null));
  const [closing, setClosing] = useState(false);
  const closeTimerRef = useRef(0);

  useEffect(() => {
    clearTimeout(closeTimerRef.current);
    if (node && spec) {
      setCached({ node, spec });
      setClosing(false);
    } else if (cached) {
      setClosing(true);
      closeTimerRef.current = window.setTimeout(() => {
        setCached(null);
        setClosing(false);
      }, 180);
    }
    return () => clearTimeout(closeTimerRef.current);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [node, spec]);

  const activeNode = (node && spec) ? node : cached?.node;
  const activeSpec = (node && spec) ? spec : cached?.spec;

  // 换节点时，AI 描述与试跑结果都要清干净
  useEffect(() => {
    setHint('');
    setTestRes(null);
  }, [activeNode?.id]);

  // 上级卡片：直接上级（给 AI 填参）+ 全部祖先节点（给 {{nodeId.text}} 变量选择器）
  const upNodes = useMemo(() => {
    if (!activeNode || !graph) return [];
    return (graph.edges || [])
      .filter((e) => e.to === activeNode.id)
      .map((e) => (graph.nodes || []).find((n) => n.id === e.from))
      .filter(Boolean)
      .map((n) => ({ id: n.id, type: n.type, title: n.title, params: n.params }));
  }, [activeNode, graph]);

  const ancestorNodes = useMemo(() => {
    if (!activeNode || !graph) return [];
    const byId = new Map((graph.nodes || []).map((n) => [n.id, n]));
    const seen = new Set();
    const stack = (graph.edges || []).filter((e) => e.to === activeNode.id).map((e) => e.from);
    const out = [];
    while (stack.length) {
      const id = stack.pop();
      if (seen.has(id)) continue;
      seen.add(id);
      const n = byId.get(id);
      if (n) {
        out.push(n);
        (graph.edges || []).filter((e) => e.to === id).forEach((e) => stack.push(e.from));
      }
    }
    return out;
  }, [activeNode, graph]);

  if (!activeNode || !activeSpec) return null;
  const p = activeNode.params || {};
  const isShell = activeNode.type === 'shell_run';
  const isScript = activeNode.type === 'script_run';
  const isSsh = activeNode.type === 'ssh_exec';
  const isCode = isShell || isScript || isSsh;
  const isCondition = activeNode.type === 'condition';
  const tone = TONE[activeSpec.tone] || 'var(--primary)';

  const setParam = (key, value) => onPatch({ params: { ...p, [key]: value } });
  const fields = (activeSpec.fields || []).filter((f) => fieldVisible(f, p));

  const appendVar = (fieldKey, token) => {
    const cur = String(p[fieldKey] || '');
    setParam(fieldKey, cur + token);
  };

  /** 变量选择器浮层（点击直接插入 {{...}} 到指定字段）。 */
  const varPickerBtn = (fieldKey) => {
    if (!VAR_FIELD_KEYS.has(fieldKey)) return null;
    const allowVault = activeNode.type === 'http_fetch' || activeNode.type === 'ssh_exec';
    const vaultItems = sourcesMeta?.vault_items || [];
    const builtins = [
      { tok: '{{today}}', desc: '今天' },
      { tok: '{{yesterday}}', desc: '昨天' },
      { tok: '{{now}}', desc: '当前时间' },
      { tok: '{{weekday}}', desc: '星期' },
      { tok: '{{upstream}}', desc: '上游文本' },
      { tok: '{{event.json.字段}}', desc: '事件/Webhook' },
    ];
    if (activeNode.type === 'foreach') {
      builtins.unshift({ tok: '{{item}}', desc: '当前项' }, { tok: '{{index}}', desc: '序号' });
    }
    const content = (
      <div className="auto-var-pop">
        {ancestorNodes.length > 0 && (
          <div>
            <div className="auto-var-sec-title">上游节点产出</div>
            <div className="auto-var-list">
              {ancestorNodes.map((u) => (
                <React.Fragment key={u.id}>
                  <button
                    type="button"
                    className="auto-var-chip"
                    onClick={() => appendVar(fieldKey, `{{${u.id}.text}}`)}
                  >
                    {`{{${u.id}.text}}`}<em>{u.title}</em>
                  </button>
                  <button
                    type="button"
                    className="auto-var-chip"
                    onClick={() => appendVar(fieldKey, `{{${u.id}.json.字段}}`)}
                  >
                    {`{{${u.id}.json.字段}}`}
                  </button>
                </React.Fragment>
              ))}
            </div>
          </div>
        )}
        <div>
          <div className="auto-var-sec-title">内置与事件变量</div>
          <div className="auto-var-list">
            {builtins.map((b) => (
              <button
                key={b.tok}
                type="button"
                className="auto-var-chip"
                onClick={() => appendVar(fieldKey, b.tok)}
              >
                {b.tok}<em>{b.desc}</em>
              </button>
            ))}
          </div>
        </div>
        {allowVault && (
          <div>
            <div className="auto-var-sec-title">密码库凭据（执行时内存注入并自动脱敏）</div>
            {vaultItems.length > 0 ? (
              <div className="auto-var-list">
                {vaultItems.slice(0, 12).map((v) => (
                  <button
                    key={v.id}
                    type="button"
                    className="auto-var-chip"
                    onClick={() => appendVar(fieldKey, `{{vault.${v.title || v.id}}}`)}
                  >
                    {`{{vault.${v.title || v.id}}}`}
                  </button>
                ))}
              </div>
            ) : (
              <div style={{ fontSize: 11, color: 'var(--text3)' }}>
                {sourcesMeta?.vault_unlocked
                  ? '密码库暂无条目'
                  : '解锁「密码管理」后可点选；也可手写 {{vault.条目名}}'}
              </div>
            )}
          </div>
        )}
      </div>
    );
    return (
      <Popover trigger="click" placement="leftTop" content={content} arrow={false}>
        <button type="button" className="auto-var-btn" title="插入上游 / 内置 / 密码库变量">
          {'{{ }}'}
        </button>
      </Popover>
    );
  };

  /** 打开系统选择框挑路径（桌面版能力；浏览器里提示手动粘贴）。
   *  mode: dir=文件夹 / file=选已有文件 / save=另存新文件。 */
  const pickPath = async (mode, key) => {
    const api = window.pywebview && window.pywebview.api;
    if (!api || !api.pick_folder) {
      message.info('桌面版里才能打开系统选择框；浏览器里请手动粘贴路径');
      return;
    }
    try {
      const start = String(p[key] || '').trim();
      let picked = '';
      if (mode === 'save') {
        picked = await api.pick_save_path(start, start.split(/[\\/]/).pop() || '');
      } else if (mode === 'file') {
        picked = await api.pick_compare_file('all', start);
      } else {
        picked = await api.pick_folder(start);
      }
      if (picked) setParam(key, picked);
    } catch {
      /* 取消或对话框失败：不动参数 */
    }
  };

  /** 路径字段 = 输入框 + 「选择」按钮（调系统选择框，不用复制粘贴）。 */
  const pickRow = (key, mode, placeholder, title) => (
    <div className="auto-pick-row">
      <Input value={p[key] || ''} placeholder={placeholder}
        onChange={(e) => setParam(key, e.target.value)} />
      <Button icon={<FolderOpenOutlined />} title={title}
        onClick={() => pickPath(mode, key)}>
        选择
      </Button>
    </div>
  );

  const generate = async () => {
    const text = (hint || '').trim();
    if (!text) { message.warning('先用一句话写下这个节点要做什么'); return; }
    setGenBusy(true);
    try {
      const res = await api('POST', '/api/auto/node-generate', {
        type: activeNode.type,
        hint: text,
        params: p,
        upstream: upNodes,
        goal: goal || '',
      });
      if (onPatch({ params: res.params || {} }) === false) return;
      setTestRes(null);
      message.success('已填好参数，请检查后再执行');
    } catch (err) {
      message.error(err.message || '生成失败');
    } finally {
      setGenBusy(false);
    }
  };

  const runOnce = async () => {
    if (!graph?.nodes?.length) { message.warning('画布是空的'); return; }
    setTestBusy(true);
    setTestRes(null);
    try {
      const res = await api('POST', '/api/auto/run-node', {
        graph: { nodes: graph.nodes, edges: graph.edges },
        target_id: activeNode.id,
      });
      setTestRes(res);
    } catch (err) {
      setTestRes({ status: 'failed', error: err.message || '试跑失败',
                   output: '', steps: [] });
    } finally {
      setTestBusy(false);
    }
  };

  /** 代码型大输入区（命令 / 脚本 / SQL 共用一种质感）。 */
  const codeBox = (chip, hint2, key, placeholder, rows = 6) => (
    <div className="auto-code-box">
      <div className="auto-code-head">
        <span className="auto-code-chip">{chip}</span>
        <span className="auto-code-hint">{hint2}</span>
      </div>
      <Input.TextArea
        className="auto-code-area"
        value={p[key] || ''}
        placeholder={placeholder}
        spellCheck={false}
        autoSize={{ minRows: rows, maxRows: 16 }}
        onChange={(e) => setParam(key, e.target.value)}
      />
    </div>
  );

  /** 短参数的紧凑网格（超时 / 截断 / 时间范围这类数字与短文本）。 */
  const gridRow = (field) => {
    if (field.type === 'number') {
      return (
        <Field key={field.key} label={field.label} help={field.help}>
          <InputNumber
            style={{ width: '100%' }}
            min={field.min} max={field.max}
            value={p[field.key]}
            onChange={(v) => setParam(field.key, v ?? field.default ?? 0)}
          />
        </Field>
      );
    }
    if (field.type === 'select') {
      return (
        <Field key={field.key} label={field.label} help={field.help}>
          <Select
            style={{ width: '100%' }}
            value={p[field.key] || field.default}
            options={field.options || []}
            onChange={(v) => setParam(field.key, v)}
          />
        </Field>
      );
    }
    if (field.picker === 'ssh_host') {
      const hostOptions = (sourcesMeta?.ssh_hosts || []).map((h) => {
        const tag = ENV_TAG_LABEL[h.env_tag] ? `[${ENV_TAG_LABEL[h.env_tag]}] ` : '';
        return {
          value: String(h.id),
          label: `${tag}${h.name} (${h.username}@${h.host}:${h.port || 22})`,
        };
      });
      return (
        <Field key={field.key} label={field.label} required={field.required} help={field.help}>
          <Select
            style={{ width: '100%' }}
            showSearch
            optionFilterProp="label"
            placeholder={hostOptions.length ? '选择已保存的 SSH 主机' : '请先在「SSH 终端」保存主机'}
            value={p[field.key] ? String(p[field.key]) : undefined}
            options={hostOptions}
            onChange={(v) => setParam(field.key, v || '')}
          />
        </Field>
      );
    }
    if (field.picker) {
      return (
        <Field key={field.key} label={field.label} help={field.help} extra={varPickerBtn(field.key)}>
          {pickRow(field.key, field.picker, field.placeholder, '选择文件夹')}
        </Field>
      );
    }
    return (
      <Field key={field.key} label={field.label} required={field.required}
        help={field.help} extra={varPickerBtn(field.key)}>
        <Input
          value={p[field.key] || ''}
          placeholder={field.placeholder}
          onChange={(e) => setParam(field.key, e.target.value)}
        />
      </Field>
    );
  };

  const renderBody = () => {
    // 通用 schema 渲染节点：http_fetch / save_file / notify / create_todo / append_note / write_inbox / transform / foreach
    const genericTypes = new Set([
      'http_fetch', 'save_file', 'notify', 'create_todo', 'append_note',
      'write_inbox', 'transform', 'foreach',
    ]);
    if (genericTypes.has(activeNode.type)) {
      return (
        <>
          <Field label="节点名称">
            <Input value={activeNode.title || ''}
              onChange={(e) => onPatch({ title: e.target.value })} />
          </Field>
          {fields.map((f) => {
            if (f.type === 'select') {
              return (
                <Field key={f.key} label={f.label} required={f.required}
                  help={f.help}>
                  <Select style={{ width: '100%' }}
                    value={p[f.key] || f.default}
                    options={f.options || []}
                    onChange={(v) => setParam(f.key, v)} />
                </Field>
              );
            }
            if (f.type === 'textarea') {
              const jsonMode = activeNode.type === 'http_fetch' && f.key === 'body'
                && (p.body_type || 'json') === 'json';
              return (
                <Field key={f.key} label={f.label} required={f.required}
                  help={f.help} extra={varPickerBtn(f.key)}>
                  {jsonMode ? (
                    <div className="auto-json-editor">
                      <Suspense fallback={
                        <Input.TextArea value={p[f.key] || ''} rows={6}
                          onChange={(e) => setParam(f.key, e.target.value)} />}>
                        <JsonCodeEditor value={p[f.key] || ''} dark={cmDark}
                          onChange={(v) => setParam(f.key, v ?? '')} />
                      </Suspense>
                    </div>
                  ) : (
                    <Input.TextArea value={p[f.key] || ''}
                      placeholder={f.placeholder}
                      autoSize={{ minRows: 2, maxRows: 8 }}
                      onChange={(e) => setParam(f.key, e.target.value)} />
                  )}
                </Field>
              );
            }
            if (f.picker) {
              return (
                <Field key={f.key} label={f.label} required={f.required}
                  help={f.help} extra={varPickerBtn(f.key)}>
                  {pickRow(f.key, f.picker, f.placeholder, '选择文件')}
                </Field>
              );
            }
            return gridRow(f);
          })}
        </>
      );
    }
    if (isCondition) {
      const judgeMode = p.judge_mode || 'ai';
      const ruleFields = fields.filter((f) => ['operator', 'field_path', 'value'].includes(f.key));
      const criteriaField = fields.find((f) => f.key === 'criteria');
      const retryField = fields.find((f) => f.key === 'retry');
      return (
        <>
          <Field label="节点名称">
            <Input value={activeNode.title || ''}
              onChange={(e) => onPatch({ title: e.target.value })} />
          </Field>
          <Field label="判断方式" help={fields.find((f) => f.key === 'judge_mode')?.help}>
            <Select
              style={{ width: '100%' }}
              value={judgeMode}
              options={fields.find((f) => f.key === 'judge_mode')?.options || []}
              onChange={(v) => setParam('judge_mode', v)}
            />
          </Field>
          {judgeMode === 'rule' ? (
            <div className="auto-fm-grid">{ruleFields.map(gridRow)}</div>
          ) : (
            <>
              <Field label={criteriaField?.label || '判断标准'} required
                help={criteriaField?.help} extra={varPickerBtn('criteria')}>
                <Input.TextArea
                  value={p.criteria || ''}
                  placeholder={criteriaField?.placeholder}
                  autoSize={{ minRows: 5, maxRows: 14 }}
                  onChange={(e) => setParam('criteria', e.target.value)}
                />
              </Field>
              {retryField && <div className="auto-fm-grid">{gridRow(retryField)}</div>}
            </>
          )}
          <div className="auto-branch-legend">
            <span className="auto-branch-legend-item is-yes">满足 → 走绿色出口</span>
            <span className="auto-branch-legend-item is-no">不满足 → 走红色出口</span>
          </div>
        </>
      );
    }
    if (isCode || activeNode.type === 'ai_generate') {
      const mainField = (isShell || isSsh)
        ? fields.find((f) => f.key === 'command')
        : isScript
          ? fields.find((f) => f.key === 'script')
          : fields.find((f) => f.key === 'prompt');
      const hostField = isSsh ? fields.find((f) => f.key === 'host_id') : null;
      const rest = fields.filter((f) => f !== mainField && f.key !== 'language' && f.key !== 'host_id');
      return (
        <>
          <Field label="节点名称">
            <Input value={activeNode.title || ''}
              onChange={(e) => onPatch({ title: e.target.value })} />
          </Field>

          {hostField && gridRow(hostField)}

          {isScript && (
            <Field label="脚本语言" help={fields.find((f) => f.key === 'language')?.help}>
              <Select
                style={{ width: '100%' }}
                value={p.language || 'python'}
                options={(fields.find((f) => f.key === 'language')?.options || [])}
                onChange={(v) => setParam('language', v)}
              />
            </Field>
          )}

          <Field
            label={mainField?.label || '内容'}
            required={mainField?.required}
            help={mainField?.help}
            extra={mainField ? varPickerBtn(mainField.key) : null}
          >
            {isShell && codeBox(
              'SHELL', '输出即节点产出 · 危险命令两道门都会拒绝',
              'command', mainField?.placeholder,
            )}
            {isSsh && codeBox(
              'SSH', '复用 ProxyJump 与密码库 · 支持 {{...}} 与 {{vault.*}}',
              'command', mainField?.placeholder, 5,
            )}
            {isScript && codeBox(
              LANG_CHIP[p.language || 'PYTHON'] || 'SCRIPT',
              'print / console.log 的输出即节点产出',
              'script', mainField?.placeholder, 8,
            )}
            {activeNode.type === 'ai_generate' && (
              <Input.TextArea
                value={p.prompt || ''}
                placeholder={mainField?.placeholder}
                autoSize={{ minRows: 5, maxRows: 14 }}
                onChange={(e) => setParam('prompt', e.target.value)}
              />
            )}
          </Field>

          {rest.length > 0 && (
            <div className="auto-fm-grid">{rest.map(gridRow)}</div>
          )}
        </>
      );
    }

    // local_fetch：数据来源 → 条件字段（show_if），SQL 与路径占整行，短参数进网格
    return (
      <>
        <Field label="节点名称">
          <Input value={activeNode.title || ''}
            onChange={(e) => onPatch({ title: e.target.value })} />
        </Field>
        <Field label="数据来源" required
          help={fields.find((f) => f.key === 'source')?.help}>
          <Select
            style={{ width: '100%' }}
            value={p.source}
            options={fields.find((f) => f.key === 'source')?.options || []}
            onChange={(v) => setParam('source', v)}
          />
        </Field>
        {p.source === 'sqlite' && fields.some((f) => f.key === 'sql') && (
          <Field label="只读 SQL 查询" required
            help={fields.find((f) => f.key === 'sql')?.help}>
            {codeBox('SQL', '单条 SELECT · 凭据表不可查', 'sql',
              fields.find((f) => f.key === 'sql')?.placeholder, 5)}
          </Field>
        )}
        {fields.filter((f) => f.key === 'path').map((field) => (
          <Field key={field.key} label={field.label} help={field.help} extra={varPickerBtn('path')}>
            {pickRow('path', p.source === 'git' ? 'dir' : 'file',
                     field.placeholder,
                     p.source === 'git' ? '选择仓库文件夹' : '选择文件')}
          </Field>
        ))}
        <div className="auto-fm-grid">
          {fields.filter((f) => !['source', 'sql', 'path'].includes(f.key))
            .map(gridRow)}
        </div>
      </>
    );
  };

  return (
    <aside className={`auto-inspector${hidden ? ' is-hidden' : ''}${closing ? ' is-closing' : ''}`}
      style={{ '--tone': tone }}>
      <div className="auto-inspector-head">
        <span className="auto-inspector-ico">
          {TYPE_ICON[activeSpec.icon] || <ThunderboltOutlined />}
        </span>
        <span className="auto-inspector-title">
          {activeSpec.label}
          <span className="auto-inspector-id">{activeNode.id}</span>
        </span>
        <Tooltip title={activeNode.disabled ? '当前已跳过（运行时透传上游数据）' : '调试跳过此节点（运行时透传上游数据）'}>
          <Switch
            size="small"
            checked={!!activeNode.disabled}
            checkedChildren="跳过"
            unCheckedChildren="启用"
            onChange={(disabled) => onPatch({ disabled })}
          />
        </Tooltip>
        <button type="button" className="auto-inspector-close"
          title="关闭（点画布空白处也可以）" onClick={onClose}>
          <CloseOutlined />
        </button>
      </div>
      <div className="auto-inspector-desc">{activeSpec.desc}</div>

      <div className="auto-inspector-body">
        {renderBody()}

        {/* AI 帮你写：一句话生成本节点参数（带上级卡片上下文） */}
        <div className="auto-aibox">
          <div className="auto-aibox-head">
            <RobotOutlined className="auto-aibox-ico" />
            <span className="auto-aibox-title">AI 帮你写</span>
            <span className="auto-aibox-sub">一句话生成参数</span>
          </div>
          <div className="auto-aibox-row">
            <Input
              value={hint}
              placeholder={isCondition ? '例如：判断上游周报里是否提到未完成的风险'
                : isSsh ? '例如：查看 nginx 最近 50 行错误日志与磁盘占用'
                  : isScript ? '例如：帮我写一个汇总 CSV 数据的脚本'
                    : isShell ? '例如：查一下本机今天的 IP 连接数'
                      : activeNode.type === 'ai_generate' ? '例如：把上游数据整理成三段式周报'
                        : '例如：统计最近 7 天每天的待办完成数'}
              onChange={(e) => setHint(e.target.value)}
              onPressEnter={generate}
              disabled={genBusy}
            />
            <Button
              type="primary"
              size="small"
              ghost
              loading={genBusy}
              disabled={!hint.trim()}
              onClick={generate}
            >
              生成
            </Button>
          </div>
          {upNodes.length > 0 && (
            <div className="auto-aibox-up">
              已带上 {upNodes.length} 个上级节点：{upNodes.map((u) => u.title).join('、')}
            </div>
          )}
        </div>

        {/* 单步执行结果：就地看 */}
        {testRes && (
          <div className={`auto-testout is-${testRes.status}`}>
            <div className="auto-testout-head">
              <Tag color={testRes.status === 'ok' ? 'success' : 'error'}>
                {testRes.status === 'ok' ? '成功' : '失败'}
              </Tag>
              <span className="auto-testout-title">单步执行结果</span>
              <span className="auto-testout-note">只跑到本节点（含上游），不落库</span>
            </div>
            {testRes.error ? (
              <div className="auto-testout-err">{testRes.error}</div>
            ) : null}
            {testRes.output ? <AutoResult text={testRes.output} /> : null}
          </div>
        )}
      </div>

      <div className="auto-inspector-foot">
        <Popconfirm
          title="删除这个节点？"
          okText="删除"
          cancelText="取消"
          okButtonProps={{ danger: true }}
          onConfirm={onDelete}
        >
          <Button danger size="small" icon={<DeleteOutlined />}>删除节点</Button>
        </Popconfirm>
        <Button size="small" icon={<PlayCircleOutlined />}
          title="实际执行本节点及其上游，可能写入文件、运行命令或发送请求"
          loading={testBusy} onClick={runOnce}>
          单步执行
        </Button>
      </div>
    </aside>
  );
}
