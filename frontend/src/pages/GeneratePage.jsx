import React, { useCallback, useEffect, useState } from 'react';
import { App as AntApp, Button, Dropdown, Tag, Tooltip } from 'antd';
import {
  CopyOutlined, DownOutlined, FileTextOutlined, MailOutlined,
  ReloadOutlined, SnippetsOutlined, SendOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import isoWeek from 'dayjs/plugin/isoWeek';
import { api } from '../api.js';
import { fmtTime } from '../util.js';
import { PageLoading, PageEmpty } from '../ui.jsx';
import ReportPreviewModal, { Markdown } from '../ReportPreviewModal.jsx';

dayjs.extend(isoWeek);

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

/* 周报：顶栏周期 + 主文档区 + 右侧生成记录时间线 */
export default function GeneratePage() {
  const { message } = AntApp.useApp();
  const [records, setRecords] = useState(null);
  const [md, setMd] = useState(null);
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState(null);

  const monday = dayjs().startOf('isoWeek');
  const sunday = monday.add(6, 'day');
  const period = monday.format('YYYY-MM-DD');
  const rangeText = `${period} ~ ${sunday.format('YYYY-MM-DD')}`;
  const dayInWeek = dayjs().diff(monday, 'day') + 1;

  const load = useCallback(async () => {
    try {
      const [list, view] = await Promise.all([
        api('GET', '/api/report/list?kind=weekly'),
        api('GET', `/api/report/view?kind=weekly&period=${period}`),
      ]);
      setRecords(list.reports);
      setMd({ md: view.md, exists: view.exists });
    } catch (e) { message.error(e.message); }
  }, [period, message]);

  useEffect(() => { load(); }, [load]);

  const generate = async () => {
    setBusy(true);
    try {
      const r = await api('POST', '/api/report/generate', { kind: 'weekly', period });
      setMd({ md: r.md, exists: true });
      message.success(r.source === 'llm' ? '周报已生成（LLM 润色）' : '周报已生成');
      const list = await api('GET', '/api/report/list?kind=weekly');
      setRecords(list.reports);
    } catch (e) { message.error(e.message); }
    setBusy(false);
  };

  const copy = async (fmt = 'md') => {
    if (!md?.md) return;
    try {
      await navigator.clipboard.writeText(fmt === 'plain' ? mdToPlain(md.md) : md.md);
      message.success(fmt === 'plain' ? '已复制纯文本' : '周报已复制到剪贴板');
    } catch { message.error('复制失败'); }
  };

  const sendMail = async () => {
    setBusy(true);
    try {
      const r = await api('POST', '/api/report/send', { kind: 'weekly', period });
      if (r.result === 'ok') message.success('邮件已发送');
      else message.error(`发送失败：${r.result}`);
    } catch (e) { message.error(e.message); }
    setBusy(false);
  };

  return (
    <div className="page-screen gen-screen">
      {/* 周期横幅 */}
      <div className="gen-banner fit-none">
        <div className="gen-banner-main">
          <span className="ico ico-purple gen-banner-ico"><SnippetsOutlined /></span>
          <div>
            <div className="gen-banner-title">本周周报</div>
            <div className="gen-banner-range">{rangeText} · 第 {dayInWeek} / 7 天</div>
          </div>
          <div className="week-dots" aria-label="本周进度">
            {[1, 2, 3, 4, 5, 6, 7].map((d) => (
              <span key={d} className={`week-dot${d <= dayInWeek ? ' on' : ''}`} title={`第 ${d} 天`} />
            ))}
          </div>
        </div>
        <div className="gen-banner-status">
          {!md ? (
            <span className="tag-soft gray">加载中</span>
          ) : md.exists ? (
            <span className="tag-soft green">已生成存档</span>
          ) : (
            <span className="tag-soft blue">预览草稿 · 未保存</span>
          )}
        </div>
        <div className="gen-banner-actions">
          <Dropdown.Button
            icon={<DownOutlined />}
            onClick={() => copy('md')}
            disabled={!md?.md?.trim()}
            menu={{
              items: [
                { key: 'md', label: '复制 Markdown' },
                { key: 'plain', label: '复制纯文本' },
              ],
              onClick: ({ key }) => copy(key),
            }}
          >
            <CopyOutlined /> 复制
          </Dropdown.Button>
          <Tooltip title="需在设置中配置 SMTP 邮件">
            <Button icon={<MailOutlined />} loading={busy} disabled={!md?.exists} onClick={sendMail}>
              邮件发送
            </Button>
          </Tooltip>
          <Button type="primary" icon={<SendOutlined />} loading={busy} onClick={generate}>
            一键生成
          </Button>
          <Button icon={<ReloadOutlined />} onClick={load} aria-label="刷新" />
        </div>
      </div>

      <div className="gen-layout">
        {/* 主文档 */}
        <div className="card gen-doc">
          <div className="gen-doc-head">
            <span className="card-title">
              <span className="ico ico-purple"><FileTextOutlined /></span>
              周报正文
            </span>
            {!md?.exists && md && (
              <Tag color="processing" style={{ marginLeft: 10 }}>草稿预览</Tag>
            )}
          </div>
          {md === null ? (
            <PageLoading minHeight={160} />
          ) : (
            <div className="md-body gen-doc-body">
              <Markdown text={md.md} />
            </div>
          )}
        </div>

        {/* 历史记录 */}
        <div className="card gen-history">
          <div className="gen-doc-head">
            <span className="card-title">生成记录</span>
            <span className="card-link" onClick={load}>刷新</span>
          </div>
          <div className="gen-timeline">
            {records === null ? (
              <PageLoading minHeight={80} />
            ) : records.length === 0 ? (
              <PageEmpty description="还没有生成过周报，点上方「一键生成」" minHeight={28} />
            ) : records.map((r, i) => (
              <div
                key={r.period}
                className="gen-timeline-item"
                style={{ animationDelay: `${i * 0.04}s` }}
                onClick={() => setPreview({ kind: r.kind, period: r.period })}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => { if (e.key === 'Enter') setPreview({ kind: r.kind, period: r.period }); }}
              >
                <span className="gt-dot" />
                <div className="gt-body">
                  <div className="gt-title">{r.kind === 'weekly' ? '周报' : '日报'} · {r.period}</div>
                  <div className="gt-meta">生成于 {fmtTime(r.created_at)}</div>
                </div>
                <span className="gt-badge">查看</span>
              </div>
            ))}
          </div>
          <div className="gen-history-foot">
            点击记录可打开完整预览，并支持重新生成 / 邮件发送
          </div>
        </div>
      </div>

      <ReportPreviewModal state={preview} onClose={() => { setPreview(null); load(); }} />
    </div>
  );
}
