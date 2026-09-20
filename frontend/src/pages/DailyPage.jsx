import React, { useCallback, useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, DatePicker, Modal, Popconfirm, Space, Tooltip } from 'antd';
import { DeleteOutlined, EditOutlined, FileTextOutlined, PlusOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../api.js';
import EntryModal from '../EntryModal.jsx';
import { PageLoading, PageEmpty, BackToTop } from '../ui.jsx';

/* 贴纸配色与微倾斜（按条目 id 伪随机分配，视觉自然） */
const NOTE_COLORS = ['#fff9c4', '#e8f4fd', '#fde8ef', '#e6f7e9', '#f1ecfd', '#fff2e3'];
const NOTE_ROTS = [-1.1, 0.9, -0.7, 1.3, -1.4, 0.6];

export default function DailyPage({ initialDay }) {
  const { message } = AntApp.useApp();
  const [day, setDay] = useState(initialDay ? dayjs(initialDay) : dayjs());
  const [entries, setEntries] = useState(null);
  const [modal, setModal] = useState(null);   // EntryModal state
  const [detail, setDetail] = useState(null); // 查看详情的条目
  const listRef = useRef(null);

  const load = useCallback(async () => {
    try {
      const d = await api('GET', `/api/report/entries?day=${day.format('YYYY-MM-DD')}&order=asc&page_size=200`);
      setEntries(d.entries);
    } catch (e) { message.error(e.message); }
  }, [day, message]);

  useEffect(() => {
    if (initialDay && initialDay !== day.format('YYYY-MM-DD')) setDay(dayjs(initialDay));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialDay]);
  useEffect(() => { load(); }, [load]);

  const del = async (e) => {
    try {
      await api('DELETE', `/api/report/entries/${e.id}`);
      message.success('已删除');
      setDetail(null);
      load();
    } catch (err) { message.error(err.message); }
  };

  const noteCard = (e, i) => {
    const isGit = e.source === 'git';
    const color = isGit ? 'var(--note-git)' : NOTE_COLORS[(e.id || i) % NOTE_COLORS.length];
    const rot = NOTE_ROTS[(e.id || i) % NOTE_ROTS.length];
    return (
      <div
        key={e.id}
        className={`note-card${isGit ? ' is-git' : ''}`}
        data-source={e.source}
        style={{ '--note': color, '--r': rot + 'deg' }}
        onClick={() => setDetail(e)}
      >
        <div className="note-actions" onClick={(ev) => ev.stopPropagation()}>
          <Tooltip title="编辑">
            <Button type="text" size="small" icon={<EditOutlined />} onClick={() => setModal({ entry: e })} />
          </Tooltip>
          <Popconfirm title="删除这条记录？" onConfirm={() => del(e)}>
            <Button type="text" size="small" danger icon={<DeleteOutlined />} />
          </Popconfirm>
        </div>
        <div className="e-head">
          <FileTextOutlined style={{ color: isGit ? '#f59e0b' : '#2563eb' }} />
          <span className="e-title">{e.title || '（无主题）'}</span>
        </div>
        <div className="e-content">{e.content}</div>
        <div className="e-foot">
          {isGit
            ? <span className="e-tag">Git · {e.project_name || '已删除项目'}</span>
            : (e.tags || '').split(',').filter(Boolean).map((t) => <span key={t} className="e-tag">#{t}</span>)}
          <span style={{ marginLeft: 'auto' }}>{e.day.slice(5)}</span>
        </div>
      </div>
    );
  };

  const manual = (entries ?? []).filter((e) => e.source === 'manual');
  const git = (entries ?? []).filter((e) => e.source === 'git');

  return (
    <div className="page-screen has-back-top" style={{ maxWidth: 980, margin: '0 auto' }}>
      <div className="fit-none" style={{ display: 'flex', alignItems: 'center', gap: 12, margin: '10px 0 14px' }}>
        <span className="page-title" style={{ margin: 0 }}>日报<span className="sub">快速记录今天的工作与思考</span></span>
        <span style={{ flex: 1 }} />
        <DatePicker allowClear={false} value={day} onChange={(v) => v && setDay(v)} format="YYYY年MM月DD日 dddd" />
        <Button type="primary" icon={<PlusOutlined />} onClick={() => setModal({})}>新增日报</Button>
      </div>

      {entries === null ? (
        <PageLoading minHeight={160} />
      ) : entries.length === 0 ? (
        <PageEmpty description="这一天还没有记录，快随手记一条吧" minHeight={70} />
      ) : (
        <div className="entry-list notes" ref={listRef}>
          {manual.length > 0 && <div className="entry-day-head">我的记录（{manual.length}）</div>}
          {manual.map(noteCard)}
          {git.length > 0 && <div className="entry-day-head">Git 提交（{git.length}）</div>}
          {git.map(noteCard)}
        </div>
      )}

      <BackToTop containerRef={listRef} />

      <EntryModal state={modal} onClose={() => setModal(null)} onSaved={load} />

      <Modal
        open={!!detail} onCancel={() => setDetail(null)} width={640}
        title={detail ? (detail.title || '日报详情') : ''}
        footer={
          <Space>
            <Button onClick={() => { setModal({ entry: detail }); setDetail(null); }}>编辑</Button>
            <Popconfirm title="删除这条记录？" onConfirm={() => detail && del(detail)}>
              <Button danger>删除</Button>
            </Popconfirm>
            <Button type="primary" onClick={() => setDetail(null)}>关闭</Button>
          </Space>
        }
      >
        {detail && (
          <div>
            <Space size={8} wrap style={{ marginBottom: 12 }}>
              <Button size="small" style={{ color: 'var(--primary)', borderColor: '#c9d8f5' }}>{detail.day}</Button>
              {detail.source === 'git'
                ? <span className="e-tag" style={{ padding: '2px 10px', background: 'var(--surface-3)', borderRadius: 99 }}>Git · {detail.project_name || '已删除项目'}</span>
                : (detail.tags || '').split(',').filter(Boolean).map((t) => <span key={t} className="e-tag" style={{ padding: '2px 10px', background: 'var(--orange-bg)', borderRadius: 99 }}>#{t}</span>)}
            </Space>
            <div style={{ fontSize: 13.5, lineHeight: 1.8, whiteSpace: 'pre-wrap', color: 'var(--text2)' }}>
              {detail.content}
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
