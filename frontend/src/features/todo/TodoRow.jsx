/* 单条待办行：点击选中进入右侧工作台，支持行内子任务展开、标签直筛与顺延快捷键 */
import React from 'react';
import { Button, Checkbox, Input, Popconfirm, Tooltip } from 'antd';
import {
  CalendarOutlined, CheckOutlined, ClockCircleOutlined, CloseOutlined, DeleteOutlined,
  EditOutlined, FolderOutlined, PlusOutlined, PushpinFilled, PushpinOutlined,
  RightOutlined, StopOutlined, ThunderboltOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { PRIORITY, REPEAT_LABEL, dueInfo, parseSubtasks } from './todoHelpers.js';

function SubtaskRow({ it, disabled, onToggle, onDelete }) {
  return (
    <div className="todo-sub">
      <Checkbox
        checked={!!it.done}
        disabled={disabled}
        onChange={() => onToggle(it.id)}
      />
      <span className={`todo-sub-title${it.done ? ' done' : ''}`}>{it.title}</span>
      <Tooltip title="删除子任务">
        <Button
          size="small"
          type="text"
          danger
          icon={<DeleteOutlined />}
          disabled={disabled}
          onClick={() => onDelete(it.id)}
        />
      </Tooltip>
    </div>
  );
}

const TodoRow = React.memo(function TodoRow({
  it, now, selected, expanded, batchMode, batchChecked, projects = [],
  onSelect, onBatchToggle, onToggleExpand, onToggle, onPin, onDelete,
  onEdit, onSnoozeTomorrow, onTagClick, onProjectClick, onProjectUnlink, onSubToggle, onSubAdd, onSubDelete,
  onEndRepeat, busy, out,
}) {
  const subs = parseSubtasks(it);
  const subDone = subs.filter((s) => s.done).length;
  const open = expanded.has(it.id);
  const due = dueInfo(it, now);
  const pri = PRIORITY[it.priority] || PRIORITY[1];
  const priHigh = !it.done && it.priority === 2;
  const tagItems = (it.tags || '').split(',').filter(Boolean);

  return (
    <div
      className={
        `todo-row${it.pinned ? ' pinned' : ''}${it.done ? ' done' : ''}`
        + `${priHigh ? ' pri-high' : ''}${selected ? ' selected' : ''}${out ? ' is-out' : ''}`
      }
      onClick={() => (batchMode ? onBatchToggle?.(it.id) : onSelect?.(it))}
      role="button"
      tabIndex={0}
      onKeyDown={(e) => {
        if (e.target !== e.currentTarget) return;
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          if (batchMode) onBatchToggle?.(it.id);
          else onSelect?.(it);
        }
      }}
    >
      <div className="todo-row-main">
        {batchMode ? (
          <span className="todo-batch-cb" onClick={(e) => e.stopPropagation()}>
            <Checkbox
              checked={!!batchChecked}
              onChange={() => onBatchToggle?.(it.id)}
              aria-label={`选择 ${it.title}`}
            />
          </span>
        ) : (
          <Tooltip title={it.done ? '标记为未完成' : (it.repeat ? '完成并滚动到下次' : '标记为已完成')}>
            <button
              type="button"
              className="todo-check-btn"
              aria-label={it.done ? '标记未完成' : '标记完成'}
              disabled={busy}
              onClick={(e) => { e.stopPropagation(); onToggle(it); }}
            >
              {it.done && <CheckOutlined />}
            </button>
          </Tooltip>
        )}

        <div className="todo-row-body">
          <div className="todo-title-line">
            {it.pinned && <PushpinFilled className="todo-pin-dot" title="已置顶" />}
            <span className={`todo-title${it.done ? ' done' : ''}`}>{it.title}</span>
            {it.priority !== 1 && (
              <span className={`todo-pri ${pri.cls}`}>{pri.label}</span>
            )}
            {it.repeat && (
              <span className="todo-repeat">{REPEAT_LABEL[it.repeat] || it.repeat}</span>
            )}
            {subs.length > 0 && (
              <Tooltip title={open ? '收起子任务' : '展开子任务'}>
                <button
                  type="button"
                  className={`todo-sub-count${subDone === subs.length ? ' all' : ''}`}
                  onClick={(e) => { e.stopPropagation(); onToggleExpand(it.id); }}
                >
                  <RightOutlined className={`todo-sub-caret${open ? ' open' : ''}`} />
                  {subDone}/{subs.length}
                </button>
              </Tooltip>
            )}
          </div>

          {(due || tagItems.length > 0 || projects.length > 0 || (it.remind_at && !it.done) || it.notes) && (
            <div className="todo-meta-line">
              {due && (
                <span className={`todo-due${due.overdue ? ' overdue' : due.today ? ' today' : ''}`}>
                  <ClockCircleOutlined /> {due.overdue ? '已逾期 · ' : ''}{due.text}
                </span>
              )}
              {projects.map((p) => (
                <span key={`p-${p.id}`} className="proj-tag-pill is-sm" onClick={(e) => e.stopPropagation()}>
                  <Tooltip title={`所属项目：${p.name}（点击进入项目视图）`}>
                    <button
                      type="button"
                      className="proj-tag-pill-main"
                      onClick={(e) => { e.stopPropagation(); onProjectClick?.(p.id); }}
                    >
                      <FolderOutlined /><span>{p.name}</span>
                    </button>
                  </Tooltip>
                  {onProjectUnlink && (
                    <Tooltip title={`取消关联「${p.name}」`}>
                      <button
                        type="button"
                        className="proj-tag-pill-x"
                        aria-label={`取消关联 ${p.name}`}
                        onClick={(e) => { e.stopPropagation(); onProjectUnlink(p.id); }}
                      >
                        <CloseOutlined />
                      </button>
                    </Tooltip>
                  )}
                </span>
              ))}
              {tagItems.map((t) => (
                <Tooltip title={`按 #${t} 筛选`} key={t}>
                  <button
                    type="button"
                    className="todo-tag is-btn"
                    onClick={(e) => { e.stopPropagation(); onTagClick?.(t); }}
                  >
                    #{t}
                  </button>
                </Tooltip>
              ))}
              {it.remind_at && !it.done && (
                <span className="todo-remind">
                  <ThunderboltOutlined /> {dayjs(it.remind_at).format('M/D HH:mm')}
                </span>
              )}
              {it.notes && <span className="todo-notes" title={it.notes}>{it.notes}</span>}
            </div>
          )}

          {open && (
            <div className="todo-subs" onClick={(e) => e.stopPropagation()}>
              {subs.map((s) => (
                <SubtaskRow
                  key={s.id}
                  it={s}
                  disabled={busy}
                  onToggle={(sid) => onSubToggle(it, sid)}
                  onDelete={(sid) => onSubDelete(it, sid)}
                />
              ))}
              <Input
                size="small"
                className="todo-sub-add"
                placeholder="添加子任务，回车确认…"
                prefix={<PlusOutlined style={{ color: 'var(--text3)' }} />}
                disabled={busy}
                onPressEnter={(e) => {
                  const v = e.target.value.trim();
                  if (v) { onSubAdd(it, v); e.target.value = ''; }
                }}
              />
            </div>
          )}
        </div>
      </div>

      {!batchMode && (
        <div className="todo-row-acts" onClick={(e) => e.stopPropagation()}>
          {!it.done && (
            <Tooltip title="顺延到明天">
              <Button
                size="small"
                type="text"
                icon={<CalendarOutlined />}
                disabled={busy}
                onClick={() => onSnoozeTomorrow?.(it)}
                aria-label="顺延到明天"
              />
            </Tooltip>
          )}
          <Tooltip title={it.pinned ? '取消置顶' : '置顶'}>
            <Button
              size="small"
              type="text"
              icon={it.pinned ? <PushpinFilled style={{ color: 'var(--primary)' }} /> : <PushpinOutlined />}
              onClick={() => onPin(it)}
              aria-label={it.pinned ? '取消置顶' : '置顶'}
            />
          </Tooltip>
          <Tooltip title="完整编辑">
            <Button
              size="small"
              type="text"
              icon={<EditOutlined />}
              onClick={() => onEdit(it)}
              aria-label="完整编辑"
            />
          </Tooltip>
          {it.repeat && !it.done && (
            <Popconfirm
              title="结束这个重复任务？"
              description="将标记为已完成并停止重复，不会删除记录。"
              okText="结束重复"
              cancelText="取消"
              onConfirm={() => onEndRepeat(it)}
            >
              <Tooltip title="结束重复">
                <Button size="small" type="text" icon={<StopOutlined />} disabled={busy} aria-label="结束重复" />
              </Tooltip>
            </Popconfirm>
          )}
          <Popconfirm
            title="删除这条待办？"
            okText="删除"
            cancelText="取消"
            onConfirm={() => onDelete(it)}
          >
            <Tooltip title="删除">
              <Button size="small" type="text" danger icon={<DeleteOutlined />} aria-label="删除" />
            </Tooltip>
          </Popconfirm>
        </div>
      )}
    </div>
  );
});

export default TodoRow;
