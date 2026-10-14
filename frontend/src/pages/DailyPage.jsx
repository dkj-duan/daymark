import React, { useCallback, useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, DatePicker, Modal, Popconfirm, Space, Tag, Tooltip } from 'antd';
import {
  CheckSquareOutlined, DeleteOutlined, EditOutlined,
  FileTextOutlined, PlusOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../lib/api.js';
import EntryModal from '../components/EntryModal.jsx';
import PageHead from '../components/PageHead.jsx';
import { useFocusScroll } from '../components/TabSearch.jsx';
import { Hi } from '../lib/search.jsx';
import { PageLoadingDeferred, PageEmpty, BackToTop } from '../lib/ui.jsx';

/* 贴纸配色与微倾斜（按条目 id 伪随机分配，视觉自然） */
const NOTE_COLORS = ['#fff9c4', '#e8f4fd', '#fde8ef', '#e6f7e9', '#f1ecfd', '#fff2e3'];
const NOTE_ROTS = [-1.1, 0.9, -0.7, 1.3, -1.4, 0.6];

export default function DailyPage({ initialDay, embedded = false, day: dayProp,
                                    focus = null, hl = '' }) {
  const { message } = AntApp.useApp();
  const [ownDay, setOwnDay] = useState(initialDay ? dayjs(initialDay) : dayjs());
  const day = embedded ? dayProp : ownDay;
  const [entries, setEntries] = useState(null);
  const [doneTodos, setDoneTodos] = useState([]);
  const [modal, setModal] = useState(null);   // EntryModal state
  const [detail, setDetail] = useState(null); // 查看详情的条目
  const listRef = useRef(null);

  /* 从全局搜索或页内搜索点进来时，滚到那一条（描边由父级控制时长） */
  useFocusScroll(focus, [entries]);

  const load = useCallback(async () => {
    const dayStr = day.format('YYYY-MM-DD');
    try {
      const [d, st] = await Promise.all([
        api('GET', `/api/report/entries?day=${dayStr}&order=asc&page_size=200`),
        api('GET', `/api/stats?range=custom&start=${dayStr}&end=${dayStr}`).catch(() => null),
      ]);
      setEntries(d.entries);
      setDoneTodos(st?.completed_todos || []);
    } catch (e) { message.error(e.message); }
  }, [day, message]);

  useEffect(() => {
    if (embedded) return;
    if (initialDay && initialDay !== ownDay.format('YYYY-MM-DD')) setOwnDay(dayjs(initialDay));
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
    /* 纯内容条目（速记没写主题）：内容整段当卡片主体、最多 4 行——
       数据长时也多露几行，不再挤成一行省略号；点开详情看全文。
       有主题的照旧：标题一行 + 正文区。 */
    const noTitle = !e.title;
    const label = e.title || '（无主题）';
    return (
      <div
        key={e.id}
        id={`focus-entry-${e.id}`}
        className={`note-card${isGit ? ' is-git' : ''}${focus === `entry-${e.id}` ? ' focus-hit' : ''}`}
        data-source={e.source}
        style={{ '--note': color, '--r': rot + 'deg' }}
        onClick={() => setDetail(e)}
      >
        <div className="note-actions" onClick={(ev) => ev.stopPropagation()}>
          <Tooltip title="编辑">
            <Button type="text" size="small" icon={<EditOutlined />} onClick={() => setModal({ entry: e })} />
          </Tooltip>
          <Popconfirm title="删除这条记录？" okText="删除" cancelText="取消"
            okButtonProps={{ danger: true }} onConfirm={() => del(e)}>
            <Button type="text" size="small" danger icon={<DeleteOutlined />} />
          </Popconfirm>
        </div>
        <div className="e-head">
          <FileTextOutlined style={{ color: isGit ? 'var(--orange)' : 'var(--primary)' }} />
          <span className={`e-title${noTitle ? ' flow' : ''}`}>
            <Hi text={noTitle ? (e.content || label) : label} q={hl} />
          </span>
        </div>
        {!noTitle && e.content && e.content !== e.title && (
          <div className="e-content"><Hi text={e.content} q={hl} /></div>
        )}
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
  /* 待办自动写入（含重复滚动）：只进「完成待办」，不进「我的记录」 */
  const todoFromEntries = (entries ?? []).filter((e) => e.source === 'todo');
  const todoCards = [
    ...doneTodos.map((t) => ({
      id: `done-${t.id}`,
      title: t.title,
      content: t.notes || '',
      tags: t.tags || '',
      source: 'todo',
      day: day.format('YYYY-MM-DD'),
    })),
    ...todoFromEntries.map((e) => ({
      id: e.id,
      title: e.title,
      content: e.content || '',
      tags: e.tags || '',
      source: 'todo',
      day: e.day,
    })),
  ];
  const isEmpty = (entries ?? []).length === 0 && todoCards.length === 0;

  return (
    <div className={`page-screen has-back-top${embedded ? ' rec-child' : ' rec-capped'}`}>
      {embedded ? (
        <div className="fit-none child-bar">
          <span className="cb-sub">
            {(entries ?? []).length ? `这一天 ${(entries ?? []).length} 条记录` : '这一天还没有记录'}
          </span>
          <span className="cb-gap" />
          <Button type="primary" icon={<PlusOutlined />} onClick={() => setModal({})}>
            新增记录
          </Button>
        </div>
      ) : (
        <PageHead
          icon={<FileTextOutlined />}
          title="日报"
          sub="快速记录今天的工作与思考"
          tools={(
            <DatePicker allowClear={false} value={day} onChange={(v) => v && setOwnDay(v)} format="YYYY年MM月DD日 dddd" />
          )}
          acts={(
            <Button type="primary" icon={<PlusOutlined />} onClick={() => setModal({})}>新增日报</Button>
          )}
        />
      )}

      {entries === null ? (
        <PageLoadingDeferred minHeight={160} />
      ) : isEmpty ? (
        <PageEmpty description="这一天还没有记录，快随手记一条吧" minHeight={70} />
      ) : (
        <div className="entry-list notes" ref={listRef}>
          {todoCards.length > 0 && (
            <>
              <div className="entry-day-head">完成待办（{todoCards.length}）</div>
              {todoCards.map((t, i) => (
                <div
                  key={t.id}
                  className="note-card is-todo"
                  style={{ '--note': NOTE_COLORS[i % NOTE_COLORS.length], '--r': (NOTE_ROTS[i % NOTE_ROTS.length] || 0) + 'deg' }}
                >
                  <div className="e-head">
                    <CheckSquareOutlined style={{ color: 'var(--green)' }} />
                    <span className="e-title">{t.title}</span>
                  </div>
                  {t.content && t.content !== t.title && (
                    <div className="e-content">{t.content}</div>
                  )}
                  {(t.tags || '').split(',').filter(Boolean).map((tag) => (
                    <span key={tag} className="e-tag" style={{ marginRight: 6 }}>#{tag}</span>
                  ))}
                  <div className="e-foot">
                    <span className="e-tag" style={{ color: 'var(--green)' }}>待办完成</span>
                    <span style={{ marginLeft: 'auto' }}>{(t.day || '').slice(5)}</span>
                  </div>
                </div>
              ))}
            </>
          )}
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
            <Popconfirm title="删除这条记录？" okText="删除" cancelText="取消"
              okButtonProps={{ danger: true }} onConfirm={() => detail && del(detail)}>
              <Button danger>删除</Button>
            </Popconfirm>
            <Button type="primary" onClick={() => setDetail(null)}>关闭</Button>
          </Space>
        }
      >
        {detail && (
          <div>
            <Space size={8} wrap style={{ marginBottom: 12 }}>
              <Tag className="tag-soft blue">{detail.day}</Tag>
              {detail.source === 'git'
                ? <span className="e-tag" style={{ padding: '2px 10px', background: 'var(--surface-3)', borderRadius: 99 }}>Git · {detail.project_name || '已删除项目'}</span>
                : (detail.tags || '').split(',').filter(Boolean).map((t) => <span key={t} className="e-tag" style={{ padding: '2px 10px', background: 'var(--orange-bg)', borderRadius: 99 }}>#{t}</span>)}
            </Space>
            <div style={{ fontSize: 13.5, lineHeight: 1.8, whiteSpace: 'pre-wrap', color: 'var(--text2)' }}>
              <Hi text={detail.content} q={hl} />
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
