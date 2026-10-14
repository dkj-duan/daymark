import React, { useCallback, useEffect, useState } from 'react';
import { App as AntApp, Button, Dropdown, Modal, Space, Switch, Tooltip } from 'antd';
import { CopyOutlined, DownOutlined, FileTextOutlined, MailOutlined, ReloadOutlined } from '@ant-design/icons';
import { api } from '../lib/api.js';
import { Markdown } from '../lib/markdown.jsx';
import { PageLoading } from '../lib/ui.jsx';
import ReportDiffConfirm from './ReportDiffConfirm.jsx';
import AiProgress from './AiProgress.jsx';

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

/* 报告预览/生成/发送弹窗：state = {kind, period} | null */
export default function ReportPreviewModal({ state, onClose }) {
  const { message } = AntApp.useApp();
  const [data, setData] = useState(null);
  const [busy, setBusy] = useState(false);
  const [useLlm, setUseLlm] = useState(true);
  const [llmReady, setLlmReady] = useState(false);
  /* LLM 生成后的 Diff 确认：确认才落库 */
  const [diffConfirm, setDiffConfirm] = useState(null);
  /* 仅生成调用期间为 true：进度覆盖层不盖发送/复制等快操作 */
  const [genBusy, setGenBusy] = useState(false);
  const { kind, period } = state || {};

  const load = useCallback(async () => {
    if (!state) return;
    setData(null);
    try {
      const [view, settings, aiStatus] = await Promise.all([
        api('GET', `/api/report/view?kind=${kind}&period=${period}`),
        api('GET', '/api/settings').catch(() => null),
        api('GET', '/api/ai/status').catch(() => null),
      ]);
      setData(view);
      const llm = settings?.report?.llm || {};
      /* 是否配好 Key 以连接注册表为准（/api/ai/status → has_any_key）：
         旧版 report.llm.has_key 在新版「AI 设置」的连接列表下恒为 false */
      const hasKey = aiStatus ? !!aiStatus.has_key : !!(llm.has_key || llm.api_key);
      const ready = !!(llm.enabled && hasKey);
      setLlmReady(ready);
      setUseLlm(ready);
    } catch (e) { message.error(e.message); }
  }, [kind, period, message, state]);

  useEffect(() => { if (state) load(); }, [state, load]);

  if (!state) return null;
  const title = kind === 'daily' ? '日报' : '周报';

  const doGenerate = async () => {
    setBusy(true);
    setGenBusy(true);
    try {
      const body = { kind, period };
      if (llmReady) body.use_llm = !!useLlm;
      /* 周报 + LLM 开着：先出稿不落库，Diff 确认后再 /save（日报固定走模板） */
      if (kind === 'weekly' && llmReady && useLlm) body.preview = true;
      const r = await api('POST', '/api/report/generate', body);
      if (r.preview && r.source === 'llm' && r.template_md && r.md !== r.template_md) {
        setDiffConfirm({ polished: r.md, template: r.template_md, llmError: r.llm_error });
        message.info('已生成润色稿，对比确认后再保存');
        return;
      }
      if (r.preview) {
        await api('POST', '/api/report/save', { kind, period, md: r.md });
      }
      setData({ md: r.md, exists: true, source: r.source });
      message.success(r.source === 'llm' ? '已生成（LLM 润色）' : '已生成（模板）');
      if (r.llm_error) message.warning(`LLM：${r.llm_error}`);
    } catch (e) { message.error(e.message); }
    finally { setBusy(false); setGenBusy(false); }
  };

  const confirmDiff = async (usePolished) => {
    if (!diffConfirm) return;
    const text = usePolished ? diffConfirm.polished : diffConfirm.template;
    setBusy(true);
    try {
      await api('POST', '/api/report/save', { kind, period, md: text });
      setData({ md: text, exists: true, source: usePolished ? 'llm' : 'template' });
      setDiffConfirm(null);
      message.success(usePolished ? '已保存润色稿' : '已保存模板稿');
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
          {llmReady && kind !== 'daily' && (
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
      <div style={{ position: 'relative', minHeight: 160 }}>
        {data ? <Markdown text={data.md} /> : <PageLoading minHeight={100} />}
        {genBusy && <AiProgress title={`正在生成${kind === 'daily' ? '日报' : '周报'}`} />}
      </div>

      <ReportDiffConfirm
        open={!!diffConfirm}
        title={`润色对比 · ${kind === 'daily' ? '日报' : '周报'} ${period}（确认后才保存）`}
        template={diffConfirm?.template}
        polished={diffConfirm?.polished}
        llmError={diffConfirm?.llmError}
        busy={busy}
        onSavePolished={() => confirmDiff(true)}
        onSaveTemplate={() => confirmDiff(false)}
        onCancel={() => { setDiffConfirm(null); message.info('已取消，未保存'); }}
      />
    </Modal>
  );
}
