import React, { memo, useEffect, useRef, useState } from 'react';
import { App, Button, Input, Modal, Popover } from 'antd';
import { ArrowDownOutlined, ArrowUpOutlined, CheckOutlined, CloseOutlined, CopyOutlined,
  DownOutlined, ExpandOutlined, FileTextOutlined, HistoryOutlined, PaperClipOutlined,
  PauseOutlined, PlayCircleOutlined, PlusOutlined, RobotOutlined, ShrinkOutlined, StopOutlined,
} from '@ant-design/icons';
import AiModelControl from '../../components/AiModelControl.jsx';
import AiContextPicker from '../../components/AiContextPicker.jsx';
import AiText from '../../components/AiText.jsx';
import { fmtAgo } from '../../lib/util.js';
import { api } from '../../lib/api.js';
import { ACCEPT, EXCERPT_LIMIT, FILE_LIMIT, readExcerpt } from './fileExcerpt.js';
import './chat-dock.css';

const actions = {
  empty: [
    ['整理工作记录', '先探测我已配置的 Git 项目，把最近七天的提交整理为周报，按成果、风险和下一步归类并写入笔记。'],
    ['监控异常告警', '检查我的站点监控列表，设计一条每天早上检查异常并用规则判断后发通知和建待办的流程。'],
    ['汇总待办与收件箱', '把未完成待办和待整理收件箱汇总成今日清单，用规则判断非空后推送到通知渠道。'],
    ['批量处理列表', '先讨论如何读取一段 JSON 接口数据，用数据处理节点提取数组并批量生成待办。'],
  ],
  graph: [
    ['解释流程', '用通俗的语言逐步解释当前流程的输入、输出、触发条件和跳过条件。'],
    ['检查风险', '检查当前流程的文件写入、对外请求、重复执行和敏感数据风险，按优先级给出改进建议。'],
    ['优化步骤', '保留预期结果，定位重复步骤，建议如何降低调用次数并处理空数据和失败重试。'],
    ['设计测试', '为当前流程设计正常、空数据和失败三类测试，写出样例输入、预期结果和可安全验证的步骤。'],
  ],
  file: [
    ['提取字段', '从附件摘录中提取字段、类型、缺失值和异常样例，按文件名说明依据。'],
    ['分析异常', '按文件名定位附件中的异常，区分事实和推测，建议如何自动检测同类问题。'],
    ['设计流程', '基于附件样本设计可重复使用的自动化流程，说明输入来源、字段映射、输出和需要我补充的配置。'],
  ],
};

function AttachmentEditor({ items, initialIndex, onConfirm, onClose }) {
  const [index, setIndex] = useState(initialIndex);
  const [drafts, setDrafts] = useState(items);
  const active = drafts[index];
  return <Modal open title="确认发送给模型的内容" width={660} onCancel={onClose}
    okText="加入输入框" cancelText="取消" onOk={() => onConfirm(drafts)}
    okButtonProps={{ disabled: drafts.some(item => !item.text.trim()) }}>
    <div className="ac-preview">
      <p>可删改以下摘录。发送消息时，文件名和摘录仅随本轮请求提交给当前模型。回复可能引用内容并留在会话中，请先检查隐私信息。</p>
      <div className="ac-filelist">{drafts.map((item, i) => <button type="button" key={i}
        aria-pressed={index === i} onClick={() => setIndex(i)} title={item.name}>{item.name}</button>)}</div>
      <small>{[active.clipped, active.masked && '已遮盖部分疑似凭据', '每份最多 6000 字'].filter(Boolean).join(' · ')}</small>
      <Input.TextArea value={active.text} showCount rows={10} maxLength={EXCERPT_LIMIT}
        onChange={e => setDrafts(drafts.map((d, i) => i === index ? { ...d, text: e.target.value } : d))} />
    </div>
  </Modal>;
}

function SessionMenu({ taskId, sessionId, onOpen, disabled }) {
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState(null);
  useEffect(() => {
    if (!open) return;
    let alive = true;
    setItems(null);
    api('GET', '/api/auto/chats?task_id=' + taskId)
      .then(data => { if (alive) setItems(data.sessions || []); })
      .catch(() => { if (alive) setItems(false); });
    return () => { alive = false; };
  }, [taskId, open]);
  return <Popover open={open && !disabled} onOpenChange={setOpen} trigger="click" placement="topRight"
    content={<div className="auto-chat-hist">
      {!items?.length && <div className="auto-chat-hist-empty">{items === false ? '加载失败' : items ? '还没有历史会话' : '正在加载…'}</div>}
      {(items || []).map(item => <button type="button" key={item.id}
        className={'auto-chat-hist-item' + (item.id === sessionId ? ' on' : '')}
        onClick={() => { setOpen(false); onOpen(item.id); }}>
        <span className="auto-chat-hist-when">{fmtAgo(item.updated_at)}</span>
        <span className="auto-chat-hist-n">{item.msg_count} 条</span>
        <span className="auto-chat-hist-ex">{item.excerpt || '空会话'}</span>
      </button>)}
    </div>}>
    <Button type="text" size="small" title="历史会话" aria-label="历史会话" disabled={disabled} icon={<HistoryOutlined />} />
  </Popover>;
}

const Message = memo(function Message({ item, onEdit }) {
  const { message } = App.useApp();
  const [copied, setCopied] = useState(false);
  useEffect(() => {
    if (!copied) return;
    const timer = setTimeout(() => setCopied(false), 1600);
    return () => clearTimeout(timer);
  }, [copied]);
  const copy = async () => {
    try { await navigator.clipboard.writeText(item.content); setCopied(true); }
    catch { message.warning('复制失败，请手动选择内容'); }
  };
  if (item.role === 'user') return <div className="auto-chat-msg user"><span>
    {item.files?.length > 0 && <small><PaperClipOutlined /> {item.files.join('、')}</small>}{item.content}
  </span></div>;
  return <div className={'auto-chat-msg assistant' + (item.isErr ? ' is-err' : '')}>
    <span className="auto-chat-ava"><RobotOutlined /></span>
    <div className="auto-chat-bubble">
      {item.isErr ? item.content : <AiText text={item.content} />}
      <div className="ac-answer-actions">
        {item.applied && <span><CheckOutlined /> 已生成候选流程</span>}
        {item.isErr ? <button type="button" onClick={onEdit}>重新编辑</button> :
          <button type="button" onClick={copy}>{copied ? <CheckOutlined /> : <CopyOutlined />} {copied ? '已复制' : '复制'}</button>}
      </div>
    </div>
  </div>;
});

export default function ChatDock({ taskId, sessionId, messages, input, setInput, busy, paused, progress, draft,
  ready, controlling, onControl, onSend, onNew, onOpen, folded, onFold, hasFlow, candidate, onReview, onDiscard }) {
  const { message } = App.useApp();
  const [expanded, setExpanded] = useState(false);
  const [files, setFiles] = useState([]);
  const [editing, setEditing] = useState(null);
  const [drag, setDrag] = useState(false);
  const [reading, setReading] = useState(false);
  const [pinned, setPinned] = useState(true);
  const list = useRef(null);
  const picker = useRef(null);
  const field = useRef(null);
  const generation = useRef(0);
  const hasContext = hasFlow || !!candidate;
  const prompts = files.length ? actions.file : hasContext ? actions.graph : actions.empty;
  const choose = text => { setInput(text); field.current?.focus({ cursor: 'end' }); };
  const clear = () => {
    generation.current++;
    setFiles([]); setEditing(null); setReading(false); setInput(''); setPinned(true);
  };
  useEffect(() => () => { generation.current++; }, []);
  useEffect(() => {
    if (list.current && pinned && !folded) list.current.scrollTop = list.current.scrollHeight;
  }, [messages, busy, draft, pinned, folded, expanded, files]);
  const add = async selection => {
    setDrag(false);
    if (busy || reading || !selection.length) return;
    if (files.length + selection.length > FILE_LIMIT) return message.warning('每轮最多添加 3 个文件');
    const epoch = ++generation.current;
    setReading(true);
    try {
      const next = await Promise.all(Array.from(selection, readExcerpt));
      if (epoch === generation.current) setEditing({ items: [...files, ...next], initialIndex: files.length });
    } catch (e) {
      if (epoch === generation.current) message.error(e.message || '无法读取文件');
    } finally {
      if (epoch === generation.current) setReading(false);
    }
  };
  const submit = generate => {
    if (busy || reading || editing) return;
    let text = input.trim();
    if (!text && files.length) text = generate ? '请基于附件样本生成可复用的流程。' : '请分析附件，说明结构、异常和可自动化的步骤。';
    if (!text && generate && (messages.length || hasContext)) text = '按讨论的方案生成完整流程图，保留未要求修改的节点。';
    if (!text) return;
    setPinned(true);
    onSend(text, generate ? 'generate' : 'discuss', files.map(({ name, text }) => ({ name, text })));
    setFiles([]);
  };
  const noInput = !input.trim() && !files.length;
  const isFile = e => e.dataTransfer.types.includes('Files');
  return <div className={'auto-dock ac-dock' + (folded ? ' is-folded' : '') + (expanded ? ' is-wide' : '')}>
    <section className={'auto-aibar' + (drag ? ' is-drag' : '')} aria-label="AI 编排对话"
      onDragOver={e => { if (isFile(e)) { e.preventDefault(); e.stopPropagation(); if (!busy) setDrag(true); } }}
      onDragLeave={e => { if (!e.currentTarget.contains(e.relatedTarget)) setDrag(false); }}
      onDrop={e => { if (isFile(e)) { e.preventDefault(); e.stopPropagation(); add(e.dataTransfer.files); } }}>
      <header className="auto-aibar-head">
        <span className="auto-aibar-badge"><RobotOutlined /></span>
        <strong className="auto-aibar-title">AI 编排</strong>
        <span className="auto-aibar-count">{busy ? (paused ? '已暂停' : '生成中') : messages.length ? messages.length + ' 条消息' : '新对话'}</span>
        <span className="auto-aibar-spacer" />
        <AiContextPicker onInsert={(ctx) => setInput((prev) => `${prev ? `${prev}\n\n` : ''}${ctx}`)} />
        <AiModelControl scene="auto" size="small" />
        {taskId && <SessionMenu taskId={taskId} sessionId={sessionId} disabled={busy} onOpen={id => { clear(); onOpen(id); }} />}
        <Button type="text" size="small" title="新对话" aria-label="新对话" disabled={busy}
          icon={<PlusOutlined />} onClick={() => { clear(); onNew(); }} />
        <Button type="text" size="small" title={expanded ? '恢复尺寸' : '展开对话'}
          aria-label={expanded ? '恢复尺寸' : '展开对话'} icon={expanded ? <ShrinkOutlined /> : <ExpandOutlined />}
          onClick={() => setExpanded(!expanded)} />
        <Button type="text" size="small" title="收起对话" aria-label="收起对话" icon={<DownOutlined />} onClick={onFold} />
      </header>
      {messages.length === 0 && !busy && <div className="ac-intro">
        <b>{hasFlow ? '想调整哪一步？' : '想把什么工作交给自动化？'}</b>
        <span>可以描述目标，或拖入日志、CSV 和代码样本。先讨论方案，也可以直接生成流程。</span>
      </div>}
      {(messages.length > 0 || busy) && <div className="auto-chat" ref={list}
        onScroll={e => { const el = e.currentTarget; setPinned(el.scrollHeight - el.scrollTop - el.clientHeight < 48); }}>
        {messages.map((item, i) => <Message key={i} item={item}
          onEdit={item.isErr ? () => choose(messages[i - 1]?.content || '') : undefined} />)}
        {busy && <div className="auto-chat-msg assistant pending">
          <span className="auto-chat-ava"><RobotOutlined /></span>
          <div className="auto-chat-bubble">
            {draft && <AiText text={draft} streaming={!paused} />}
            <div className="ac-state" data-paused={paused}>
              <i />{paused ? '已暂停 · 5 分钟内可继续' : progress}
            </div>
          </div>
        </div>}
        {!pinned && <button type="button" className="auto-chat-jump" onClick={() => setPinned(true)}><ArrowDownOutlined /> 回到最新</button>}
      </div>}
      {candidate && !busy && <div className="ac-candidate">待审核 · {candidate.graph.nodes.length} 个节点
        <Button type="link" size="small" onClick={onReview}>查看方案</Button>
        <Button type="text" size="small" onClick={onDiscard}>放弃</Button>
      </div>}
      {!busy && <div className="au-suggestions">{prompts.map(([label, text]) =>
        <button type="button" key={label} onClick={() => choose(text)}>{label}</button>)}</div>}
      <div className="ac-composer">
        {files.length > 0 && <div className="ac-filelist">{files.map((file, i) =>
          <div key={i}><button type="button" onClick={() => setEditing({ items: files, initialIndex: i })} title={'查看摘录 · ' + file.name}>
            <FileTextOutlined /> {file.name} · {file.text.length} 字</button>
            <button type="button" aria-label={'移除 ' + file.name} onClick={() => setFiles(files.filter((_, n) => i !== n))}><CloseOutlined /></button>
          </div>)}</div>}
        {!busy && <div className="auto-aibar-input">
          <Input.TextArea ref={field} value={input} autoSize={{ minRows: 2, maxRows: 5 }} maxLength={2000}
            placeholder={candidate ? '描述对候选流程的调整…' : files.length ? '想从这些文件里了解什么？' : '输入需求，或将文件拖到这里…'}
            onChange={e => setInput(e.target.value)}
            onKeyDown={e => {
              if (e.key !== 'Enter' || e.shiftKey || e.nativeEvent.isComposing) return;
              e.preventDefault();
              if (!e.repeat) submit(e.ctrlKey || e.metaKey);
            }} />
        </div>}
        <div className="auto-aibar-foot">
          {busy ? <>
            <span className="ac-control-tip">{paused ? '继续将沿用本轮请求' : draft ? '已输出 ' + draft.length + ' 字' : '正在编排'}</span>
            <Button disabled={!ready || controlling} icon={paused ? <PlayCircleOutlined /> : <PauseOutlined />}
              title={paused ? '继续读取当前请求' : '暂停读取输出，模型服务商可能继续生成和计费'}
              onClick={() => onControl(paused ? 'resume' : 'pause')}>{paused ? '继续' : '暂停'}</Button>
            <Button disabled={!ready || controlling} icon={<StopOutlined />} onClick={() => onControl('stop')}>停止</Button>
          </> : <>
            <input type="file" accept={ACCEPT} hidden multiple ref={picker}
              onChange={e => { add(e.target.files); e.target.value = ''; }} />
            <Button type="text" icon={<PaperClipOutlined />} loading={reading} disabled={files.length >= FILE_LIMIT}
              onClick={() => picker.current.click()} title="最多 3 份文本文件，每份不超过 5 MB">附件</Button>
            <span className="auto-aibar-tip">{files.length ? '摘录仅随本轮发送' : 'Enter 讨论 · Ctrl+Enter 生成'}</span>
            <Button aria-label="讨论方案" icon={<ArrowUpOutlined />} disabled={reading || noInput} onClick={() => submit(false)}>讨论方案</Button>
            <Button type="primary" icon={<RobotOutlined />} disabled={reading || (noInput && !messages.length && !hasContext)} onClick={() => submit(true)}>生成流程</Button>
          </>}
        </div>
      </div>
      {drag && <div className="ac-drop"><PaperClipOutlined /> 松开后预览文件摘录</div>}
    </section>
    <button type="button" className="auto-aibar-collapsed" onClick={onFold}>
      <RobotOutlined className="auto-aibar-ico" /> AI 编排{busy ? (paused ? ' · 已暂停' : ' · 生成中') : candidate ? ' · 待审核' : messages.length ? ' · ' + messages.length + ' 条消息' : ''}
      {busy && !paused && <i className="auto-aibar-dot" />}
    </button>
    {editing && <AttachmentEditor {...editing} onClose={() => setEditing(null)}
      onConfirm={items => { setFiles(items); setEditing(null); field.current?.focus(); }} />}
  </div>;
}
