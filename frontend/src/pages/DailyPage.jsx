import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  App as AntApp, Button, DatePicker, Input, Modal, Popconfirm, Segmented, Space, Tag, Tooltip,
} from 'antd';
import {
  AppstoreOutlined, BranchesOutlined, CheckSquareOutlined, CopyOutlined,
  DeleteOutlined, EditOutlined, FileTextOutlined, FormOutlined,
  PlusOutlined, UnorderedListOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../lib/api.js';
import EntryModal from '../components/EntryModal.jsx';
import PageHead from '../components/PageHead.jsx';
import { useFocusScroll } from '../components/TabSearch.jsx';
import { Hi } from '../lib/search.jsx';
import { PageEmpty, BackToTop } from '../lib/ui.jsx';

const NOTE_COLORS = ['#fff9c4', '#e8f4fd', '#fde8ef', '#e6f7e9', '#f1ecfd', '#fff2e3'];
const NOTE_ROTS = [-0.9, 0.7, -0.6, 1.0, -1.0, 0.5];
const LAYOUT_KEY = 'daymark_daily_layout_v1';

function loadLayout() {
  try {
    return localStorage.getItem(LAYOUT_KEY) === 'list' ? 'list' : 'notes';
  } catch { return 'notes'; }
}

function parseQuickEntry(raw) {
  const text = String(raw || '').trim();
  const tags = [];
  const cleaned = text.replace(/(^|\s)#([^\s#]{1,20})/g, (m, pre, t) => {
    if (!tags.includes(t)) tags.push(t);
    return pre;
  }).replace(/\s+/g, ' ').trim();
  return { content: cleaned || text, tags };
}

function DailySkeleton({ layout }) {
  if (layout === 'list') {
    return (
      <div className="daily-skel-list" aria-label="正在加载日报记录">
        {[0, 1, 2, 3].map((i) => (
          <div key={i} className="daily-skel-row">
            <span className="daily-skel-bar w-32" />
            <span className="daily-skel-bar thin w-72" />
          </div>
        ))}
      </div>
    );
  }
  return (
    <div className="daily-skel-grid" aria-label="正在加载日报记录">
      {[0, 1, 2, 3].map((i) => (
        <div key={i} className="daily-skel-card">
          <span className="daily-skel-bar w-50" />
          <span className="daily-skel-bar thin w-85" />
          <span className="daily-skel-bar thin w-64" />
        </div>
      ))}
    </div>
  );
}

export default function DailyPage({
  initialDay, embedded = false, day: dayProp, focus = null, hl = '', onGoDevlog, onOpenCloseout,
}) {
  const { message } = AntApp.useApp();
  const [ownDay, setOwnDay] = useState(initialDay ? dayjs(initialDay) : dayjs());
  const day = embedded ? dayProp : ownDay;
  const dayStr = day.format('YYYY-MM-DD');

  const [entries, setEntries] = useState(null);
  const [loadedDay, setLoadedDay] = useState('');
  const [doneTodos, setDoneTodos] = useState([]);
  const [modal, setModal] = useState(null);
  const [detail, setDetail] = useState(null);
  const [quickText, setQuickText] = useState('');
  const [quickBusy, setQuickBusy] = useState(false);
  const [sourceFilter, setSourceFilter] = useState('all'); // 'all' | 'manual' | 'git' | 'todo'
  const [layout, setLayout] = useState(loadLayout);

  const listRef = useRef(null);
  const seqRef = useRef(0);

  useFocusScroll(focus, [entries]);

  const load = useCallback(async () => {
    const seq = ++seqRef.current;
    const targetDay = day.format('YYYY-MM-DD');
    try {
      const [d, st] = await Promise.all([
        api('GET', `/api/report/entries?day=${targetDay}&order=asc&page_size=200`),
        api('GET', `/api/stats?range=custom&start=${targetDay}&end=${targetDay}`).catch(() => null),
      ]);
      if (seq !== seqRef.current) return;
      setEntries(d.entries || []);
      setDoneTodos(st?.completed_todos || []);
      setLoadedDay(targetDay);
    } catch (e) {
      if (seq === seqRef.current) message.error(e.message);
    }
  }, [day, message]);

  useEffect(() => {
    if (embedded) return;
    if (initialDay && initialDay !== ownDay.format('YYYY-MM-DD')) setOwnDay(dayjs(initialDay));
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialDay]);

  useEffect(() => {
    setSourceFilter('all');
    load();
  }, [load]);

  const changeLayout = (v) => {
    setLayout(v);
    try { localStorage.setItem(LAYOUT_KEY, v); } catch { /* ignore */ }
  };

  const quickSubmit = async () => {
    const raw = quickText.trim();
    if (!raw || quickBusy) return;
    const { content, tags } = parseQuickEntry(raw);
    setQuickBusy(true);
    try {
      await api('POST', '/api/report/entries', {
        day: dayStr,
        title: '',
        content,
        tags,
      });
      setQuickText('');
      message.success('已记入当日日报');
      load();
    } catch (e) {
      message.error(e.message || '添加失败');
    } finally {
      setQuickBusy(false);
    }
  };

  const del = async (e) => {
    try {
      await api('DELETE', `/api/report/entries/${e.id}`);
      message.success('已删除');
      setDetail(null);
      load();
    } catch (err) { message.error(err.message); }
  };

  const copyCard = async (text) => {
    try {
      await navigator.clipboard.writeText(text || '');
      message.success('已复制内容');
    } catch {
      message.error('复制失败');
    }
  };

  const manual = useMemo(() => (entries ?? []).filter((e) => e.source === 'manual'), [entries]);
  const git = useMemo(() => (entries ?? []).filter((e) => e.source === 'git'), [entries]);
  const todoCards = useMemo(() => {
    const todoFromEntries = (entries ?? []).filter((e) => e.source === 'todo');
    return [
      ...doneTodos.map((t) => ({
        id: `done-${t.id}`,
        title: t.title,
        content: t.notes || '',
        tags: t.tags || '',
        source: 'todo',
        day: dayStr,
        readonly: true,
      })),
      ...todoFromEntries.map((e) => ({
        id: e.id,
        title: e.title,
        content: e.content || '',
        tags: e.tags || '',
        source: 'todo',
        day: e.day,
        readonly: true,
      })),
    ];
  }, [entries, doneTodos, dayStr]);

  const totalCount = manual.length + git.length + todoCards.length;
  const showManual = sourceFilter === 'all' || sourceFilter === 'manual';
  const showGit = sourceFilter === 'all' || sourceFilter === 'git';
  const showTodo = sourceFilter === 'all' || sourceFilter === 'todo';
  const visibleCount = (showManual ? manual.length : 0)
    + (showGit ? git.length : 0)
    + (showTodo ? todoCards.length : 0);

  const loadingDay = entries === null || loadedDay !== dayStr;

  const renderCard = (e, i) => {
    const isGit = e.source === 'git';
    const isTodo = e.source === 'todo';
    const color = isGit ? 'var(--note-git)' : NOTE_COLORS[(Number(e.id) || i) % NOTE_COLORS.length];
    const rot = NOTE_ROTS[(Number(e.id) || i) % NOTE_ROTS.length];
    const noTitle = !e.title;
    const label = e.title || '（无主题）';
    const fullText = e.title && e.content && e.content !== e.title
      ? `${e.title}\n${e.content}` : (e.content || e.title || '');

    if (layout === 'list') {
      return (
        <div
          key={e.id}
          id={`focus-entry-${e.id}`}
          className={`daily-row${isGit ? ' is-git' : isTodo ? ' is-todo' : ''}${focus === `entry-${e.id}` ? ' focus-hit' : ''}`}
          style={{ '--row-i': Math.min(i, 12) }}
          onClick={() => setDetail(e)}
        >
          <span className={`daily-row-ico${isGit ? ' git' : isTodo ? ' todo' : ' manual'}`}>
            {isGit ? <BranchesOutlined /> : isTodo ? <CheckSquareOutlined /> : <FileTextOutlined />}
          </span>
          <div className="daily-row-main">
            <div className="daily-row-head">
              <span className="daily-row-title">
                <Hi text={noTitle ? (e.content || label) : label} q={hl} />
              </span>
              {isGit && <span className="daily-row-badge git">Git · {e.project_name || '项目'}</span>}
              {isTodo && <span className="daily-row-badge todo">待办完成</span>}
              {!isGit && (e.tags || '').split(',').filter(Boolean).map((t) => (
                <span key={t} className="daily-row-tag">#{t}</span>
              ))}
            </div>
            {!noTitle && e.content && e.content !== e.title && (
              <div className="daily-row-body"><Hi text={e.content} q={hl} /></div>
            )}
          </div>
          <div className="daily-row-acts" onClick={(ev) => ev.stopPropagation()}>
            <Tooltip title="复制内容">
              <Button type="text" size="small" icon={<CopyOutlined />} onClick={() => copyCard(fullText)} />
            </Tooltip>
            {!e.readonly && (
              <>
                <Tooltip title="编辑">
                  <Button type="text" size="small" icon={<EditOutlined />} onClick={() => setModal({ entry: e })} />
                </Tooltip>
                <Popconfirm title="删除这条记录？" okText="删除" cancelText="取消"
                  okButtonProps={{ danger: true }} onConfirm={() => del(e)}>
                  <Tooltip title="删除">
                    <Button type="text" size="small" danger icon={<DeleteOutlined />} />
                  </Tooltip>
                </Popconfirm>
              </>
            )}
          </div>
        </div>
      );
    }

    return (
      <div
        key={e.id}
        id={`focus-entry-${e.id}`}
        className={`note-card${isGit ? ' is-git' : isTodo ? ' is-todo' : ''}${focus === `entry-${e.id}` ? ' focus-hit' : ''}`}
        data-source={e.source}
        style={{ '--note': color, '--r': `${rot}deg`, '--card-i': Math.min(i, 12) }}
        onClick={() => setDetail(e)}
      >
        <div className="note-actions" onClick={(ev) => ev.stopPropagation()}>
          <Tooltip title="复制内容">
            <Button type="text" size="small" icon={<CopyOutlined />} onClick={() => copyCard(fullText)} />
          </Tooltip>
          {!e.readonly && (
            <>
              <Tooltip title="编辑">
                <Button type="text" size="small" icon={<EditOutlined />} onClick={() => setModal({ entry: e })} />
              </Tooltip>
              <Popconfirm title="删除这条记录？" okText="删除" cancelText="取消"
                okButtonProps={{ danger: true }} onConfirm={() => del(e)}>
                <Tooltip title="删除">
                  <Button type="text" size="small" danger icon={<DeleteOutlined />} />
                </Tooltip>
              </Popconfirm>
            </>
          )}
        </div>
        <div className="e-head">
          {isTodo
            ? <CheckSquareOutlined style={{ color: 'var(--green)' }} />
            : isGit
              ? <BranchesOutlined style={{ color: 'var(--orange)' }} />
              : <FileTextOutlined style={{ color: 'var(--primary)' }} />}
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
            : isTodo
              ? <span className="e-tag" style={{ color: 'var(--green)' }}>待办完成</span>
              : (e.tags || '').split(',').filter(Boolean).map((t) => <span key={t} className="e-tag">#{t}</span>)}
          <span style={{ marginLeft: 'auto' }}>{(e.day || dayStr).slice(5)}</span>
        </div>
      </div>
    );
  };

  return (
    <div className={`page-screen has-back-top daily-stage${embedded ? ' rec-child' : ' rec-capped'}`}>
      {!embedded && (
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

      {/* 内联快速记一笔条 + 来源统计筛选 + 视图切换 */}
      <div className="fit-none daily-capture-card">
        <div className="daily-capture-row">
          <Input
            allowClear
            prefix={<PlusOutlined style={{ color: 'var(--primary)' }} />}
            placeholder={`记一笔 ${dayStr === dayjs().format('YYYY-MM-DD') ? '今天' : dayStr} 的进展或想法，支持 #标签，回车即存…`}
            value={quickText}
            maxLength={500}
            disabled={quickBusy}
            onChange={(e) => setQuickText(e.target.value)}
            onPressEnter={quickSubmit}
          />
          <Button
            type="primary"
            loading={quickBusy}
            disabled={!quickText.trim()}
            onClick={quickSubmit}
          >
            快速记录
          </Button>
          <Tooltip title="打开完整表单（支持标题、关联项目与多行详情）">
            <Button icon={<EditOutlined />} onClick={() => setModal({})}>详细录入</Button>
          </Tooltip>
          {onOpenCloseout && <Button onClick={onOpenCloseout}>日报草稿</Button>}
          {onGoDevlog && (
            <Tooltip title="带着当天记录去写开发日志">
              <Button icon={<FormOutlined />} onClick={onGoDevlog}>写开发日志</Button>
            </Tooltip>
          )}
        </div>

        <div className="daily-filter-row">
          <div className="daily-filter-pills" role="group" aria-label="按来源筛选">
            {[
              ['all', '全部', totalCount],
              ['manual', '我的记录', manual.length],
              ['git', 'Git 提交', git.length],
              ['todo', '完成待办', todoCards.length],
            ].map(([key, lbl, cnt]) => (
              <button
                key={key}
                type="button"
                className={`daily-fpill${sourceFilter === key ? ' active' : ''}`}
                onClick={() => setSourceFilter(key)}
              >
                <span>{lbl}</span>
                <em>{cnt}</em>
              </button>
            ))}
          </div>

          <Segmented
            size="small"
            value={layout}
            onChange={changeLayout}
            options={[
              { value: 'notes', icon: <AppstoreOutlined />, label: '便签' },
              { value: 'list', icon: <UnorderedListOutlined />, label: '列表' },
            ]}
          />
        </div>
      </div>

      {loadingDay ? (
        <DailySkeleton layout={layout} />
      ) : visibleCount === 0 ? (
        <div className="daily-empty-box">
          <PageEmpty
            description={totalCount > 0 ? '该分类下暂无记录，点上方「全部」查看' : '这一天还没有记录，在上方输入框回车即可随手记一条'}
            minHeight={70}
          />
          {totalCount > 0 && (
            <Button size="small" onClick={() => setSourceFilter('all')}>查看全部 ({totalCount})</Button>
          )}
        </div>
      ) : (
        <div className={`entry-list ${layout === 'list' ? 'daily-list' : 'notes'}`} ref={listRef}>
          {showTodo && todoCards.length > 0 && (
            <>
              <div className="entry-day-head">完成待办（{todoCards.length}）</div>
              {todoCards.map(renderCard)}
            </>
          )}
          {showManual && manual.length > 0 && (
            <>
              <div className="entry-day-head">我的记录（{manual.length}）</div>
              {manual.map(renderCard)}
            </>
          )}
          {showGit && git.length > 0 && (
            <>
              <div className="entry-day-head">Git 提交（{git.length}）</div>
              {git.map(renderCard)}
            </>
          )}
        </div>
      )}

      <BackToTop containerRef={listRef} />

      <EntryModal state={modal} onClose={() => setModal(null)} onSaved={load} />

      <Modal
        open={!!detail} onCancel={() => setDetail(null)} width={640}
        title={detail ? (detail.title || (detail.source === 'todo' ? '完成待办详情' : '日报详情')) : ''}
        footer={
          <Space>
            <Button icon={<CopyOutlined />} onClick={() => copyCard(detail?.content || detail?.title)}>复制</Button>
            {!detail?.readonly && (
              <>
                <Button onClick={() => { setModal({ entry: detail }); setDetail(null); }}>编辑</Button>
                <Popconfirm title="删除这条记录？" okText="删除" cancelText="取消"
                  okButtonProps={{ danger: true }} onConfirm={() => detail && del(detail)}>
                  <Button danger>删除</Button>
                </Popconfirm>
              </>
            )}
            <Button type="primary" onClick={() => setDetail(null)}>关闭</Button>
          </Space>
        }
      >
        {detail && (
          <div>
            <Space size={8} wrap style={{ marginBottom: 12 }}>
              <Tag className="tag-soft blue">{detail.day}</Tag>
              {detail.source === 'git' ? (
                <span className="e-tag" style={{ padding: '2px 10px', background: 'var(--surface-3)', borderRadius: 99 }}>
                  Git · {detail.project_name || '已删除项目'}
                </span>
              ) : detail.source === 'todo' ? (
                <span className="e-tag" style={{ padding: '2px 10px', background: 'var(--green-bg)', color: 'var(--green)', borderRadius: 99 }}>
                  待办完成
                </span>
              ) : (detail.tags || '').split(',').filter(Boolean).map((t) => (
                <span key={t} className="e-tag" style={{ padding: '2px 10px', background: 'var(--orange-bg)', borderRadius: 99 }}>#{t}</span>
              ))}
            </Space>
            <div style={{ fontSize: 13.5, lineHeight: 1.8, whiteSpace: 'pre-wrap', color: 'var(--text2)' }}>
              <Hi text={detail.content || detail.title} q={hl} />
            </div>
          </div>
        )}
      </Modal>
    </div>
  );
}
