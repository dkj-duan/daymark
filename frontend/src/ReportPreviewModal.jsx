import React, { useCallback, useEffect, useState } from 'react';
import { App as AntApp, Button, Dropdown, Modal, Space, Switch, Tooltip } from 'antd';
import { CopyOutlined, DownOutlined, FileTextOutlined, MailOutlined, ReloadOutlined } from '@ant-design/icons';
import { api } from './api.js';
import { PageLoading } from './ui.jsx';

/* Markdown 转纯文本（去标记符号，表格按列拼接），供"复制纯文本"用 */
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

/* 极简 Markdown 渲染（标题/列表/表格/粗体/行内码） */
export function Markdown({ text }) {
  if (!text) return null;
  const inline = (s) => s
    .replace(/&/g, '&amp;').replace(/</g, '&lt;')
    .replace(/\*\*(.+?)\*\*/g, '<b>$1</b>')
    .replace(/`(.+?)`/g, '<code>$1</code>');
  const lines = String(text).split('\n');
  const out = [];
  let list = null;
  const flushList = () => { if (list) { out.push(<ul key={out.length}>{list}</ul>); list = null; } };
  for (const raw of lines) {
    const s = raw.trim();
    if (s.startsWith('- ')) {
      list = list || [];
      list.push(<li key={list.length} dangerouslySetInnerHTML={{ __html: inline(s.slice(2)) }} />);
      continue;
    }
    flushList();
    const h = s.match(/^(#{1,4})\s+(.*)$/);
    if (h) {
      const H = ['h1', 'h2', 'h3', 'h4'][Math.min(3, h[1].length - 1)];
      out.push(React.createElement(H, { key: out.length, dangerouslySetInnerHTML: { __html: inline(h[2]) } }));
    } else if (s.startsWith('|') && s.endsWith('|')) {
      const cells = s.slice(1, -1).split('|').map((c) => c.trim());
      if (cells.every((c) => /^:?-{3,}:?$/.test(c))) continue;
      out.push(
        <table key={out.length}><tbody>
          <tr>{cells.map((c, i) => <th key={i} dangerouslySetInnerHTML={{ __html: inline(c) }} />)}</tr>
        </tbody></table>,
      );
    } else if (s.startsWith('>')) {
      out.push(<blockquote key={out.length} dangerouslySetInnerHTML={{ __html: inline(s.replace(/^>\s*/, '')) }} />);
    } else if (s) {
      out.push(<p key={out.length} dangerouslySetInnerHTML={{ __html: inline(s) }} />);
    }
  }
  flushList();
  return <div className="md-view">{out}</div>;
}

/* 报告预览/生成/发送弹窗：state = {kind, period} | null */
export default function ReportPreviewModal({ state, onClose }) {
  const { message } = AntApp.useApp();
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(false);
  const [useLlm, setUseLlm] = useState(true);
  const [llmReady, setLlmReady] = useState(false);
  const { kind, period } = state || {};

  const load = useCallback(async () => {
    if (!state) return;
    setData(null);
    try {
      const [view, settings] = await Promise.all([
        api('GET', `/api/report/view?kind=${kind}&period=${period}`),
        api('GET', '/api/settings').catch(() => null),
      ]);
      setData(view);
      const llm = settings?.report?.llm || {};
      const ready = !!(llm.enabled && (llm.has_key || llm.api_key));
      setLlmReady(ready);
      setUseLlm(ready);
    } catch (e) { message.error(e.message); }
  }, [kind, period, message, state]);

  useEffect(() => { if (state) load(); }, [state, load]);

  if (!state) return null;
  const title = kind === 'daily' ? '日报' : '周报';

  const doGenerate = async () => {
    setBusy(true);
    try {
      const body = { kind, period };
      if (llmReady) body.use_llm = !!useLlm;
      const r = await api('POST', '/api/report/generate', body);
      setData({ md: r.md, exists: true, source: r.source });
      message.success(r.source === 'llm' ? '已生成（LLM 润色）' : '已生成（模板）');
    } catch (e) { message.error(e.message); }
    setBusy(false);
  };

  const doCopy = async (fmt = 'md') => {
    if (!data?.md) return;
    try {
      await navigator.clipboard.writeText(fmt === 'plain' ? mdToPlain(data.md) : data.md);
      message.success(fmt === 'plain' ? '已复制纯文本' : '已复制 Markdown');
    } catch { message.error('复制失败'); }
  };

  const doSend = async () => {
    setBusy(true);
    try {
      const r = await api('POST', '/api/report/send', { kind, period });
      if (r.result === 'ok') message.success('邮件已发送');
      else message.error(`发送失败：${r.result}`);
    } catch (e) { message.error(e.message); }
    setBusy(false);
  };

  return (
    <Modal
      open={!!state} onCancel={onClose} width={760}
      title={`${title} · ${period}${data?.exists === false ? '（预览）' : ''}`}
      footer={
        <Space wrap>
          {llmReady && (
            <Tooltip title="关闭则本次只用模板，不调用大模型">
              <span style={{ display: 'inline-flex', alignItems: 'center', gap: 6 }}>
                <Switch size="small" checked={useLlm} disabled={busy} onChange={setUseLlm} />
                <span style={{ fontSize: 12, color: 'var(--text2)' }}>LLM 润色</span>
              </span>
            </Tooltip>
          )}
          <Button icon={<ReloadOutlined />} onClick={load}>刷新</Button>
          <Dropdown.Button
            icon={<DownOutlined />}
            onClick={() => doCopy('md')}
            disabled={!data}
            menu={{
              items: [{ key: 'plain', label: '复制纯文本' }, { key: 'md', label: '复制 Markdown' }],
              onClick: ({ key }) => doCopy(key),
            }}
          >
            <CopyOutlined /> 复制
          </Dropdown.Button>
          <Button icon={<MailOutlined />} onClick={doSend} loading={busy}>邮件发送</Button>
          <Button type="primary" icon={<FileTextOutlined />} onClick={doGenerate} loading={busy}>
            {data?.exists ? '重新生成' : '生成保存'}
          </Button>
        </Space>
      }
    >
      {data ? <Markdown text={data.md} /> : <PageLoading minHeight={100} />}
    </Modal>
  );
}
