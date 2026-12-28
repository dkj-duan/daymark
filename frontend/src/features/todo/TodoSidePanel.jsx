/* 待办右侧工作台：选中任务时原位实时编辑（标题/优先级/改期/标签/子任务/备注/联动）；
   未选中时展示「今日专注概览」（关键计数、7 天趋势图、标签墙与最近完成）。 */
import React, { useEffect, useMemo, useState } from 'react';
import { Button, Checkbox, Input, Popconfirm, Segmented, Select, Tooltip } from 'antd';
import {
  CheckOutlined, ClockCircleOutlined, CloseOutlined, DeleteOutlined,
  EditOutlined, FileTextOutlined, FormOutlined, PlusOutlined,
  PushpinFilled, PushpinOutlined, RollbackOutlined, StopOutlined,
  TagOutlined, ThunderboltOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { fmtAgo } from '../../lib/util.js';
import {
  PRIORITY, REPEAT_LABEL, duePresets, dueRelText, leadLabel, parseSubtasks, todoStatus,
} from './todoHelpers.js';
import ProjectTagPicker from '../../components/ProjectTagPicker.jsx';

const WEEKDAY_CN = ['日', '一', '二', '三', '四', '五', '六'];

function TodoInspector({
  it, allTags, busy, onClose, onQuickUpdate, onToggle, onEdit, onDelete, onPin,
  onEndRepeat, onSubToggle, onSubAdd, onSubDelete, onOpenSource, onToNote, onToDaily,
  onOpenProject, onProjectsChanged, projectLinksRev,
}) {
  const [titleDraft, setTitleDraft] = useState(it.title || '');
  const [notesDraft, setNotesDraft] = useState(it.notes || '');
  const [subInput, setSubInput] = useState('');

  useEffect(() => {
    setTitleDraft(it.title || '');
    setNotesDraft(it.notes || '');
    setSubInput('');
  }, [it.id, it.title, it.notes]);

  const subs = parseSubtasks(it);
  const subDone = subs.filter((s) => s.done).length;
  const pct = subs.length ? Math.round((subDone / subs.length) * 100) : 0;
  const status = todoStatus(it);
  const fmt = (v) => (v ? dayjs(v).format('YYYY-MM-DD HH:mm') : '—');
  const rel = it.due_at && !it.done ? dueRelText(it.due_at) : null;
  const lead = leadLabel(it.remind_at, it.due_at);
  const tagList = (it.tags || '').split(',').filter(Boolean);
  const presets = useMemo(() => duePresets().slice(1, 5), []);

  const commitTitle = () => {
    const v = titleDraft.trim();
    if (!v) { setTitleDraft(it.title || ''); return; }
    if (v !== (it.title || '')) onQuickUpdate?.(it, { title: v });
  };

  const commitNotes = () => {
    const v = notesDraft.trim();
    if (v !== (it.notes || '').trim()) onQuickUpdate?.(it, { notes: v });
  };

  const applyDuePreset = (momentVal) => {
    if (!momentVal) {
      onQuickUpdate?.(it, { due_at: null, remind_at: null });
      return;
    }
    const dueMs = momentVal.valueOf();
    const remindMs = Math.max(Date.now(), momentVal.subtract(2, 'hour').valueOf());
    onQuickUpdate?.(it, { due_at: dueMs, remind_at: remindMs });
  };

  const addSub = () => {
    const v = subInput.trim();
    if (!v) return;
    onSubAdd?.(it, v);
    setSubInput('');
  };

  return (
    <div className="td-inspector">
      <div className="td-insp-head">
        <div className="tdd-status-row">
          <span className={`todo-detail-status ${status.cls}`}>{status.label}</span>
          {it.repeat && <span className="todo-repeat">{REPEAT_LABEL[it.repeat] || it.repeat}</span>}
          {it.pinned && <span className="tdd-pin"><PushpinFilled /> 置顶</span>}
        </div>
        <Tooltip title="返回今日概览">
          <Button
            size="small"
            type="text"
            icon={<CloseOutlined />}
            onClick={onClose}
            aria-label="关闭详情返回概览"
          />
        </Tooltip>
      </div>

      <div className="td-insp-scroll">
        <Input.TextArea
          className={`td-insp-title${it.done ? ' done' : ''}`}
          value={titleDraft}
          maxLength={200}
          autoSize={{ minRows: 1, maxRows: 4 }}
          variant="borderless"
          placeholder="待办标题"
          onChange={(e) => setTitleDraft(e.target.value)}
          onBlur={commitTitle}
          onPressEnter={(e) => {
            if (!e.shiftKey) { e.preventDefault(); e.currentTarget.blur(); }
          }}
        />

        <div className="td-insp-row">
          <span className="td-insp-lbl">优先级</span>
          <Segmented
            size="small"
            value={it.priority ?? 1}
            disabled={busy}
            onChange={(v) => onQuickUpdate?.(it, { priority: v })}
            options={[
              { value: 0, label: '低' },
              { value: 1, label: '中' },
              { value: 2, label: '高' },
            ]}
          />
        </div>

        <div className={`tdd-due${it.due_at ? '' : ' none'}${status.cls === 'overdue' ? ' over' : ''}`}>
          <ClockCircleOutlined className="tdd-due-ico" />
          <div className="tdd-due-main">
            <b>{it.due_at ? fmt(it.due_at) : '无截止时间'}</b>
            <span>
              {rel ? rel.text : (it.due_at ? `截止 ${fmt(it.due_at)}` : '点击下方可快速设定截止')}
            </span>
          </div>
          {lead && <span className="tdd-remind"><ThunderboltOutlined /> {lead}</span>}
        </div>

        {!it.done && (
          <div className="td-insp-resched">
            {presets.map((p) => (
              <button
                key={p.key}
                type="button"
                className={`td-chip${it.due_at && dayjs(it.due_at).isSame(p.v, 'minute') ? ' on' : ''}`}
                onClick={() => applyDuePreset(p.v)}
              >
                {p.label}
              </button>
            ))}
            <button
              type="button"
              className={`td-chip${!it.due_at ? ' on' : ''}`}
              onClick={() => applyDuePreset(null)}
            >
              无日期
            </button>
            <button
              type="button"
              className="td-chip"
              onClick={() => onEdit?.(it)}
            >
              自定义…
            </button>
          </div>
        )}

        <div className="td-insp-sec">
          <div className="td-insp-sec-head">
            <span>所属项目</span>
            <small>支持点 × 随时取消关联</small>
          </div>
          <ProjectTagPicker
            key={`${it.id}:${projectLinksRev || 0}`}
            kind="todo"
            entityId={it.id}
            mode="select"
            size="small"
            go={onOpenProject}
            onChanged={onProjectsChanged}
          />
        </div>

        <div className="td-insp-sec">
          <div className="td-insp-sec-head">
            <span>标签</span>
          </div>
          <Select
            mode="tags"
            size="small"
            style={{ width: '100%' }}
            value={tagList}
            placeholder="输入标签回车添加…"
            options={(allTags || []).map((t) => ({ value: t, label: `#${t}` }))}
            onChange={(next) => onQuickUpdate?.(it, { tags: next.join(',') })}
            maxTagCount={6}
          />
        </div>

        <div className="td-insp-sec">
          <div className="td-insp-sec-head">
            <span>子任务</span>
            {subs.length > 0 && <small>{subDone}/{subs.length} ({pct}%)</small>}
          </div>
          {subs.length > 0 && (
            <div className="tdd-progress"><i style={{ width: `${pct}%` }} /></div>
          )}
          <div className="td-insp-subs">
            {subs.map((s) => (
              <div key={s.id} className="todo-sub">
                <Checkbox
                  checked={!!s.done}
                  disabled={busy}
                  onChange={() => onSubToggle?.(it, s.id)}
                />
                <span className={`todo-sub-title${s.done ? ' done' : ''}`}>{s.title}</span>
                <Tooltip title="删除子任务">
                  <Button
                    size="small"
                    type="text"
                    danger
                    icon={<DeleteOutlined />}
                    disabled={busy}
                    onClick={() => onSubDelete?.(it, s.id)}
                  />
                </Tooltip>
              </div>
            ))}
            <Input
              size="small"
              value={subInput}
              onChange={(e) => setSubInput(e.target.value)}
              placeholder="添加子任务，回车确认…"
              prefix={<PlusOutlined style={{ color: 'var(--text3)' }} />}
              disabled={busy}
              onPressEnter={addSub}
            />
          </div>
        </div>

        <div className="td-insp-sec">
          <div className="td-insp-sec-head">
            <span>备注</span>
            <small>失焦自动保存</small>
          </div>
          <Input.TextArea
            className="td-insp-notes"
            value={notesDraft}
            maxLength={2000}
            autoSize={{ minRows: 3, maxRows: 8 }}
            placeholder="补充背景、链接或关键点…"
            onChange={(e) => setNotesDraft(e.target.value)}
            onBlur={commitNotes}
          />
        </div>

        <div className="td-insp-links">
          {it.source_note_uid && (
            <Button size="small" icon={<FileTextOutlined />} onClick={() => onOpenSource?.(it.source_note_uid)}>
              打开来源笔记
            </Button>
          )}
          <Tooltip title="将标题、备注和子任务生成一篇笔记">
            <Button size="small" icon={<FileTextOutlined />} onClick={() => onToNote?.(it)}>
              转为笔记
            </Button>
          </Tooltip>
          <Tooltip title="作为一条记录写入今日日报">
            <Button size="small" icon={<FormOutlined />} onClick={() => onToDaily?.(it)}>
              记入今日日报
            </Button>
          </Tooltip>
        </div>

        <div className="tdd-meta">
          <span>创建 {fmt(it.created_at)}</span>
          {it.completed_at && <span>完成 {fmt(it.completed_at)}</span>}
          <span>更新 {fmt(it.updated_at)}</span>
        </div>
      </div>

      <div className="td-insp-foot">
        <Button
          type={it.done ? 'default' : 'primary'}
          icon={<CheckOutlined />}
          disabled={busy}
          onClick={() => onToggle?.(it)}
          style={{ flex: 1 }}
        >
          {it.done ? '标记未完成' : (it.repeat ? '完成本次' : '标记完成')}
        </Button>
        <Tooltip title="完整表单编辑（提醒/重复规则）">
          <Button icon={<EditOutlined />} onClick={() => onEdit?.(it)} aria-label="完整表单编辑" />
        </Tooltip>
        <Tooltip title={it.pinned ? '取消置顶' : '置顶'}>
          <Button
            icon={it.pinned ? <PushpinFilled style={{ color: 'var(--primary)' }} /> : <PushpinOutlined />}
            disabled={busy}
            onClick={() => onPin?.(it)}
            aria-label={it.pinned ? '取消置顶' : '置顶'}
          />
        </Tooltip>
        {it.repeat && !it.done && (
          <Popconfirm
            title="结束这个重复任务？"
            description="将标记为已完成并停止重复，不会删除记录。"
            okText="结束重复"
            cancelText="取消"
            onConfirm={() => onEndRepeat?.(it)}
          >
            <Tooltip title="结束重复">
              <Button icon={<StopOutlined />} disabled={busy} aria-label="结束重复" />
            </Tooltip>
          </Popconfirm>
        )}
        <Popconfirm title="删除这条待办？" okText="删除" cancelText="取消" onConfirm={() => onDelete?.(it)}>
          <Tooltip title="删除">
            <Button danger icon={<DeleteOutlined />} aria-label="删除" />
          </Tooltip>
        </Popconfirm>
      </div>
    </div>
  );
}

function TodoOverviewPanel({
  counts, overdueNow, week, weekDone, weekMax, todayKey,
  tagStats, activeTag, recentDone, onSelectView, onSelectTag, onSelectItem, onRestoreDone,
}) {
  // 始终补齐近 7 天完整序列（避免仅 1 天数据时右侧大面积留白）
  const series = useMemo(() => {
    const byDay = new Map((week?.series || []).map((s) => [s.day, s]));
    const base = dayjs(todayKey || undefined);
    const out = [];
    for (let i = 6; i >= 0; i -= 1) {
      const day = base.subtract(i, 'day').format('YYYY-MM-DD');
      const hit = byDay.get(day);
      out.push(hit || { day, todos_done: 0 });
    }
    return out;
  }, [week?.series, todayKey]);
  return (
    <div className="td-overview">
      <div className="td-ov-head">
        <span className="td-ov-title">今日专注概览</span>
        <span className="td-ov-sub">点击左侧任意待办可原位编辑</span>
      </div>

      <div className="td-ov-kpis">
        <button type="button" className="td-kpi" onClick={() => onSelectView('today')}>
          <span className="td-kpi-val is-primary">{counts.today}</span>
          <span className="td-kpi-lbl">今日待办</span>
        </button>
        <button
          type="button"
          className={`td-kpi${overdueNow > 0 ? ' is-warn' : ''}`}
          onClick={() => onSelectView('today')}
        >
          <span className={`td-kpi-val${overdueNow > 0 ? ' is-red' : ''}`}>{overdueNow}</span>
          <span className="td-kpi-lbl">已逾期</span>
        </button>
        <div className="td-kpi is-static">
          <span className="td-kpi-val is-green">{weekDone}</span>
          <span className="td-kpi-lbl">本周完成</span>
        </div>
        <button type="button" className="td-kpi" onClick={() => onSelectView('done')}>
          <span className="td-kpi-val">{counts.done}</span>
          <span className="td-kpi-lbl">累计完成</span>
        </button>
      </div>

      <div className="td-ov-sec">
        <div className="td-ov-sec-head">
          <span>近 7 天完成节奏</span>
          <b>{weekDone} 项</b>
        </div>
        <div className="td-ov-chart">
          {series.length > 0 ? series.map((s) => {
            const d = dayjs(s.day);
            const hPct = s.todos_done > 0 ? Math.max(14, Math.round((s.todos_done / weekMax) * 100)) : 6;
            const isToday = s.day === todayKey;
            return (
              <Tooltip key={s.day} title={`${s.day}（周${WEEKDAY_CN[d.day()]}）· 完成 ${s.todos_done} 项`}>
                <div className={`td-ov-col${isToday ? ' is-today' : ''}`}>
                  <span className="td-ov-col-num">{s.todos_done || ''}</span>
                  <div className="td-ov-col-track">
                    <i
                      className={`td-ov-col-bar${s.todos_done > 0 ? ' on' : ''}${isToday ? ' today' : ''}`}
                      style={{ height: `${hPct}%` }}
                    />
                  </div>
                  <span className="td-ov-col-day">{isToday ? '今' : WEEKDAY_CN[d.day()]}</span>
                </div>
              </Tooltip>
            );
          }) : (
            <div className="td-ov-empty">暂无统计数据</div>
          )}
        </div>
      </div>

      {tagStats.length > 0 && (
        <div className="td-ov-sec">
          <div className="td-ov-sec-head">
            <span><TagOutlined /> 标签筛选</span>
            {activeTag && (
              <button type="button" className="td-ov-clear" onClick={() => onSelectTag('')}>
                清除
              </button>
            )}
          </div>
          <div className="td-ov-tags">
            {tagStats.map((t) => {
              const on = activeTag === t.tag;
              return (
                <button
                  key={t.tag}
                  type="button"
                  className={`td-ov-tag${on ? ' active' : ''}`}
                  onClick={() => onSelectTag(on ? '' : t.tag)}
                >
                  <span>#{t.tag}</span>
                  <em>{t.count}</em>
                </button>
              );
            })}
          </div>
        </div>
      )}

      <div className="td-ov-sec td-ov-recent-sec">
        <div className="td-ov-sec-head">
          <span>最近完成</span>
          {counts.done > 0 && (
            <button type="button" className="td-ov-clear" onClick={() => onSelectView('done')}>
              全部 ({counts.done})
            </button>
          )}
        </div>
        {recentDone.length === 0 ? (
          <div className="td-ov-empty">完成待办后会记录在这里</div>
        ) : (
          <div className="td-ov-recent-list">
            {recentDone.slice(0, 5).map((t) => (
              <div
                key={t.id}
                className="td-ov-recent-row"
                role="button"
                tabIndex={0}
                onClick={() => onSelectItem?.(t)}
                onKeyDown={(e) => {
                  if (e.target !== e.currentTarget) return;
                  if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); onSelectItem?.(t); }
                }}
              >
                <CheckOutlined className="td-ov-rec-ico" />
                <span className="td-ov-rec-title" title={t.title}>{t.title}</span>
                {t.completed_at && <span className="td-ov-rec-time">{fmtAgo(t.completed_at)}</span>}
                <Tooltip title="恢复为未完成">
                  <Button
                    size="small"
                    type="text"
                    className="td-ov-rec-undo"
                    icon={<RollbackOutlined />}
                    onClick={(e) => { e.stopPropagation(); onRestoreDone?.(t); }}
                    aria-label="恢复为未完成"
                  />
                </Tooltip>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

export default function TodoSidePanel(props) {
  const { item } = props;
  if (item) {
    return (
      <TodoInspector
        it={item}
        allTags={props.allTags}
        busy={props.busy}
        onClose={props.onClose}
        onQuickUpdate={props.onQuickUpdate}
        onToggle={props.onToggle}
        onEdit={props.onEdit}
        onDelete={props.onDelete}
        onPin={props.onPin}
        onEndRepeat={props.onEndRepeat}
        onSubToggle={props.onSubToggle}
        onSubAdd={props.onSubAdd}
        onSubDelete={props.onSubDelete}
        onOpenSource={props.onOpenSource}
        onToNote={props.onToNote}
        onToDaily={props.onToDaily}
        onOpenProject={props.onOpenProject}
        onProjectsChanged={props.onProjectsChanged}
        projectLinksRev={props.projectLinksRev}
      />
    );
  }
  return (
    <TodoOverviewPanel
      counts={props.counts}
      overdueNow={props.overdueNow}
      week={props.week}
      weekDone={props.weekDone}
      weekMax={props.weekMax}
      todayKey={props.todayKey}
      tagStats={props.tagStats}
      activeTag={props.activeTag}
      recentDone={props.recentDone}
      onSelectView={props.onSelectView}
      onSelectTag={props.onSelectTag}
      onSelectItem={props.onSelectItem}
      onRestoreDone={props.onRestoreDone}
    />
  );
}
