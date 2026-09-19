import React, { useCallback, useEffect, useState } from 'react';
import { App as AntApp, Button, Empty, Tag } from 'antd';
import { CopyOutlined, FileTextOutlined, ReloadOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../api.js';
import { fmtTime } from '../util.js';
import ReportPreviewModal from '../ReportPreviewModal.jsx';
import { Markdown } from '../ReportPreviewModal.jsx';

/* 周边自动生成：本周周报（一键生成）+ 生成记录 */
export default function GeneratePage() {
  const { message } = AntApp.useApp();
  const [records, setRecords] = useState(null);
  const [md, setMd] = useState(null);       // 左侧当前周报 markdown
  const [weekPeriod, setWeekPeriod] = useState('');
  const [busy, setBusy] = useState(false);
  const [preview, setPreview] = useState(null);

  const monday = dayjs().startOf('week').add(1, 'day');
  const period = monday.format('YYYY-MM-DD');
  const rangeText = `${period} ~ ${monday.add(6, 'day').format('YYYY-MM-DD')}`;

  const load = useCallback(async () => {
    try {
      const [list, view] = await Promise.all([
        api('GET', '/api/report/list?kind=weekly'),
        api('GET', `/api/report/view?kind=weekly&period=${period}`),
      ]);
      setRecords(list.reports);
      setWeekPeriod(period);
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

  return (
    <div className="gen-page">
      {/* 左：本周周报 */}
      <div className="card">
        <div className="card-head">
          <span className="card-title"><span className="ico ico-purple">✦</span>本周周报</span>
          <span className="tag-soft blue" style={{ fontVariantNumeric: 'tabular-nums' }}>{rangeText}</span>
          <span style={{ flex: 1 }} />
          <Button
            icon={<CopyOutlined />} disabled={!md?.md?.trim()}
            onClick={async () => {
              try {
                await navigator.clipboard.writeText(md.md);
                message.success('周报已复制到剪贴板');
              } catch { message.error('复制失败'); }
            }}
          >
            复制
          </Button>
          <Button type="primary" icon={<ReloadOutlined />} loading={busy} onClick={generate}>一键生成</Button>
        </div>
        {md === null ? (
          <div style={{ padding: 70, textAlign: 'center', color: '#8fa0b8' }}>加载中…</div>
        ) : (
          <div className="md-body">
            {!md.exists && (
              <div style={{ marginBottom: 10 }}>
                <Tag color="processing">预览草稿 · 点击「一键生成」保存</Tag>
              </div>
            )}
            <Markdown text={md.md} />
          </div>
        )}
      </div>

      {/* 右：生成记录 */}
      <div className="card">
        <div className="card-head">
          <span className="card-title">生成记录</span>
          <span className="card-link" onClick={load}>刷新</span>
        </div>
        <div className="recent-list" style={{ padding: '8px 12px 14px' }}>
          {records === null ? (
            <div style={{ padding: 40, textAlign: 'center', color: '#8fa0b8' }}>加载中…</div>
          ) : records.length === 0 ? (
            <Empty style={{ padding: '40px 0' }} imageStyle={{ height: 70 }} description="还没有生成过周报" />
          ) : records.map((r) => (
            <div key={r.period} className="gen-rec-item" onClick={() => setPreview({ kind: r.kind, period: r.period })}>
              <span className="gi-ico ico-purple" style={{ width: 34, height: 34, borderRadius: 9 }}><FileTextOutlined /></span>
              <div>
                <div style={{ fontSize: 13, fontWeight: 600 }}>
                  {r.kind === 'weekly' ? '周报' : '日报'} · {r.period}
                </div>
                <div style={{ fontSize: 11.5, color: 'var(--text3)' }}>生成于 {fmtTime(r.created_at)}</div>
              </div>
              <span style={{ marginLeft: 'auto' }}><Tag color="success">已生成</Tag></span>
            </div>
          ))}
        </div>
      </div>

      <ReportPreviewModal state={preview} onClose={() => { setPreview(null); load(); }} />
    </div>
  );
}
