import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Alert, App, Button, Checkbox, Input, Modal, Space, Spin } from 'antd';
import {
  CalendarOutlined, CheckCircleOutlined, CopyOutlined, ExportOutlined,
  FileTextOutlined, InboxOutlined, LinkOutlined, RobotOutlined,
} from '@ant-design/icons';
import { api } from '../../lib/api.js';
import useCloseoutDraft from './useCloseoutDraft.js';

const endpoint = '/api/home/closeout';
const maxDraftLength = 64000;

function sectionsFor(data) {
  const entry = (row, title) => ({
    key: `entry-${row.id}`, title,
    href: `#/records?tab=daily&day=${data.day}&focus=entry-${row.id}`,
  });
  return [
    ['随手记', data.manual.map((row) => entry(row, row.title && row.title !== row.content
      ? `${row.title}｜${row.content}` : row.content || row.title))],
    ['Git 提交', data.git.map((row) => entry(row,
      `${row.project_name || row.title || 'Git'}｜${row.content || row.ref?.slice(0, 7) || ''}`))],
    ['完成待办', [
      ...data.done.map((row) => ({ key: `done-${row.id}`, title: row.title, href: `#/todo?focus=${row.id}` })),
      ...data.repeat_done.map((row) => entry(row, row.title || row.content)),
    ]],
    ['待整理收件', (data.inbox || []).map((row) => ({ key: `inbox-${row.id}`, title: row.title || row.preview,
      href: `#/inbox/${row.id}` }))],
    ['屏幕活动', (data.activity_top || []).map((row, idx) => ({
      key: `act-${idx}-${row.app}`,
      title: `${row.app}（约 ${row.minutes} 分钟）`,
      href: '#/memory',
    }))],
    ['站点异常', (data.incidents || []).map((row) => ({
      key: `inc-${row.id}`,
      title: row.message || `监控 #${row.monitor_id} 异常`,
      href: `#/m/${row.monitor_id}`,
    }))],
  ];
}

function sourceLine({ title, href }) {
  const label = String(title || '查看原件').replace(/\s+/g, ' ').trim().slice(0, 320)
    .replace(/[\\\[\]`*_<>]/g, '\\$&');
  return `- [${label || '查看原件'}](${href})`;
}

function makeDraft(day, sections, picked) {
  const blocks = [`# 开发日志 · ${day}`];
  for (const [name, rows] of sections) {
    const lines = rows.filter((row) => picked.has(row.key)).map(sourceLine);
    if (lines.length) blocks.push(`## ${name}\n\n${lines.join('\n')}`);
  }
  return blocks.join('\n\n');
}

export default function CloseoutDialog({ day, isToday, go, onClose, onChanged }) {
  const { message, modal } = App.useApp();
  const [data, setData] = useState(null);
  const [error, setError] = useState('');
  const [attempt, setAttempt] = useState(0);
  const [picked, setPicked] = useState(new Set());
  const editor = useCloseoutDraft(day);
  const { md: draft, saved, base, status: draftStatus, error: draftError, hydrate, change, flush, markSaved } = editor;
  const [busy, setBusy] = useState(null);
  const operation = useRef(null);
  const dirty = draft !== (saved ?? '');
  const hasDraft = !!draft.trim();
  const sections = useMemo(() => data ? sectionsFor(data) : [], [data]);
  const materialCount = sections.reduce((count, [, rows]) => count + rows.length, 0);

  useEffect(() => {
    const controller = new AbortController();
    api('GET', `${endpoint}?day=${encodeURIComponent(day)}`, undefined, { signal: controller.signal })
      .then((result) => {
        if (controller.signal.aborted) return;
        setData(result);
        hydrate(result);
        setPicked(new Set(sectionsFor(result).slice(0, 3).flatMap(([, rows]) => rows.map((row) => row.key))));
      })
      .catch((e) => { if (!controller.signal.aborted) setError(e.message || '读取今日素材失败'); });
    return () => controller.abort();
  }, [day, attempt, hydrate]);

  useEffect(() => () => operation.current?.abort(), []);

  const run = async (key, work) => {
    if (operation.current) return;
    const controller = new AbortController();
    operation.current = controller;
    setBusy(key);
    try {
      await work(controller.signal);
    } catch (e) {
      if (!controller.signal.aborted) message.error(e.message || '操作失败');
    } finally {
      operation.current = null;
      if (!controller.signal.aborted) setBusy(null);
    }
  };

  const leave = (href) => {
    if (operation.current) return;
    const close = () => href ? go(href) : onClose();
    if (!data) close();
    else run('leave', async (signal) => {
      try {
        await flush();
      } catch (e) {
        if (!signal.aborted) modal.confirm({
          title: '最新的草稿尚未暂存', content: e.message,
          okText: '仍然离开', cancelText: '继续编辑', onOk: close,
        });
        return;
      }
      if (!signal.aborted) close();
    });
  };

  const generate = () => {
    const next = makeDraft(day, sections, picked);
    if (next.length > maxDraftLength) {
      message.warning('所选素材太多，请减少一些再生成草稿');
      return;
    }
    const apply = () => change(next);
    if (draft.trim()) modal.confirm({ title: '用所选素材替换当前草稿？', okText: '生成草稿', onOk: apply });
    else apply();
  };

  const refine = () => modal.confirm({
    title: '发送当前草稿给已配置的 AI 模型？',
    content: '草稿可能含有仓库、待办和收件内容。精修结果会先回到编辑区。',
    okText: '发送并精修',
    onOk: () => run('ai', async (signal) => {
      const result = await api('POST', '/api/report/refine', {
        kind: 'daily', period: day, md: draft,
        instruction: '润色这份日报。只使用原稿事实，保留各段和每一个原始 Markdown 来源链接，不新增成果或风险。',
      }, { signal });
      if (signal.aborted) return;
      if (!result.ok || !result.md) throw new Error(result.error || '未生成精修稿');
      if (result.md.length > maxDraftLength) throw new Error('精修稿过长，已保留当前草稿');
      const links = draft.match(/\]\(#\/[^)]+\)/g) || [];
      if (links.some((link) => !result.md.includes(link))) throw new Error('精修稿遗漏来源链接，已保留当前草稿');
      change(result.md);
    }),
  });

  const save = () => {
    const publish = () => run('save', async (signal) => {
      const current = await flush();
      if (signal.aborted) return;
      const result = await api('PUT', endpoint, {
        day, md: current.md, expected: current.saved, draft_revision: current.revision,
      }, { signal });
      if (signal.aborted) return;
      markSaved(result.md);
      onChanged?.();
      message.success('已保存到当日开发日志');
    });
    if (base !== saved) modal.confirm({ title: '替换已更新的开发日志？', okText: '替换并保存', onOk: publish,
      content: <><p>暂存草稿后，当日开发日志已在别处更新。请核对目前保存的正文。</p>
        <pre className="hm-closeout-current">{saved || '当前没有已保存的正文。'}</pre></> });
    else publish();
  };

  const copyDraft = async () => {
    if (!draft.trim()) return;
    try {
      await navigator.clipboard.writeText(draft);
      message.success('已复制正文到剪贴板');
    } catch {
      message.error('复制失败，请手动选中复制');
    }
  };

  const defer = (item) => run(item.id, async (signal) => {
    await api('POST', `${endpoint}/defer/${item.id}`, { day, due_at: item.due_at }, { signal });
    if (signal.aborted) return;
    setData((current) => ({ ...current, pending: current.pending.filter((todo) => todo.id !== item.id) }));
    onChanged();
    message.success('已顺延到明天');
  });

  const pick = (key, checked) => setPicked((prior) => {
    const next = new Set(prior);
    if (checked) next.add(key);
    else next.delete(key);
    return next;
  });

  return (
    <Modal open centered width={900} className="hm-closeout-dialog" onCancel={() => leave()}
      maskClosable={false} keyboard={!busy} closable={!busy}
      title={<div className="hm-closeout-title">
        <span className="hm-closeout-title-icon"><FileTextOutlined /></span>
        <span>{isToday ? '今日收尾' : '开发日志收尾'}</span>
        <time dateTime={day}>{day}</time>
      </div>}
      footer={data ? <div className="hm-closeout-actions">
        <Space wrap>
          {!!materialCount && <Button icon={<FileTextOutlined />} disabled={!!busy || !picked.size} onClick={generate}>
            从素材生成草稿
          </Button>}
          {!!saved && (
            <Button type="link" size="small" icon={<ExportOutlined />} disabled={!!busy}
              onClick={() => leave(`#/records?tab=devlog&day=${encodeURIComponent(day)}`)}>
              去开发日志查看
            </Button>
          )}
        </Space>
        <Space wrap>
          <Button className={!hasDraft ? 'hm-closeout-action-hidden' : undefined} icon={<CopyOutlined />}
            disabled={!!busy || !hasDraft} onClick={copyDraft}>复制正文</Button>
          <Button className={!hasDraft ? 'hm-closeout-action-hidden' : undefined} icon={<RobotOutlined />}
            disabled={!!busy || !hasDraft} loading={busy === 'ai'} onClick={refine}>AI 精修</Button>
          <Button type="primary" disabled={!!busy || !dirty || !hasDraft} loading={busy === 'save'} onClick={save}>
            保存到开发日志
          </Button>
        </Space>
      </div> : null}>
      {error && <Alert type="error" message={error} action={<Button size="small" onClick={() => {
        setError('');
        setAttempt((value) => value + 1);
      }}>重试</Button>} />}
      {!data && !error && <div className="hm-closeout-loading"><Spin tip="正在整理今日素材" size="large"><div /></Spin></div>}
      {data && <div className="hm-closeout">
        <aside className="hm-closeout-sources">
          <section className="hm-closeout-panel" aria-labelledby="hm-closeout-materials">
            <div className="hm-closeout-panel-head">
              <h3 id="hm-closeout-materials">{isToday ? '今日素材' : '当日素材'}</h3>
              {!!materialCount && <Checkbox disabled={!!busy} checked={picked.size === materialCount}
                indeterminate={picked.size > 0 && picked.size < materialCount}
                aria-label="全选素材" onChange={(e) => setPicked(new Set(e.target.checked
                  ? sections.flatMap(([, rows]) => rows.map(({ key }) => key)) : []))}>
                已选 {picked.size}/{materialCount}
              </Checkbox>}
            </div>
            {data.limited && <p className="hm-closeout-note">每类显示前 100 条</p>}
            {!materialCount && <div className="hm-closeout-empty">
              <InboxOutlined />
              <span>暂无可选素材</span>
              <small>可以直接填写日报草稿</small>
            </div>}
            {!!materialCount && <div className="hm-closeout-list">
              {sections.filter(([, rows]) => rows.length).map(([title, rows]) => (
                <section key={title} className="hm-closeout-group" aria-label={title}>
                  <h4>{title} <span>{rows.length}</span></h4>
                  {rows.map((row) => (
                    <div key={row.key} className={`hm-closeout-row${picked.has(row.key) ? ' is-selected' : ''}`}>
                      <Checkbox disabled={!!busy} checked={picked.has(row.key)}
                        onChange={(e) => pick(row.key, e.target.checked)}>{row.title || '查看原件'}</Checkbox>
                      <Button type="text" size="small" disabled={!!busy} icon={<LinkOutlined />}
                        title="查看来源" aria-label={`查看来源：${row.title || title}`} onClick={() => leave(row.href)} />
                    </div>
                  ))}
                </section>
              ))}
            </div>}
          </section>
          {isToday && (data.pending.length ? (
            <section className="hm-closeout-panel" aria-label="到期未完成的待办">
              <div className="hm-closeout-panel-head"><h3>待顺延</h3><span>{data.pending.length} 项</span></div>
              <div className="hm-closeout-list hm-closeout-pending">
                {data.pending.map((item) => (
                  <div key={item.id} className="hm-closeout-row">
                    <Button type="link" className="hm-closeout-todo" disabled={!!busy}
                      onClick={() => leave(`#/todo?focus=${item.id}`)}>{item.title}</Button>
                    <Button size="small" icon={<CalendarOutlined />} disabled={!!busy} loading={busy === item.id}
                      onClick={() => defer(item)}>顺延明天</Button>
                  </div>
                ))}
              </div>
            </section>
          ) : <p className="hm-closeout-clear"><CheckCircleOutlined /> 没有到期未完成的待办</p>)}
        </aside>
        <section className="hm-closeout-editor" aria-labelledby="hm-closeout-editor-label">
          <div className="hm-closeout-panel-head">
            <label id="hm-closeout-editor-label" htmlFor="hm-closeout-draft">开发日志正文（保存即同步至记录 → 开发日志）</label>
            {draftError ? <Button type="link" size="small" title={draftError} disabled={!!busy}
              onClick={() => run('draft', async () => { await flush(); })}>暂存失败 · 重试</Button> : (
              draftStatus && <span className={dirty ? 'is-dirty' : ''} role="status">{draftStatus}</span>
            )}
          </div>
          <Input.TextArea id="hm-closeout-draft" variant="borderless" value={draft} maxLength={maxDraftLength}
            disabled={!!busy} placeholder="今天完成了什么？明天接着做什么？"
            onChange={(e) => change(e.target.value)} />
          <div className="hm-closeout-count">{draft.length ? `${draft.length.toLocaleString()} 字符` : ''}</div>
        </section>
      </div>}
    </Modal>
  );
}
