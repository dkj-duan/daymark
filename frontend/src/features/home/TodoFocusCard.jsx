import React from 'react';
import {
  ArrowRightOutlined, CheckOutlined, CheckSquareOutlined, ClockCircleOutlined, PlusOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';

export default function TodoFocusCard({
  now,
  todos,
  todoToday,
  overdue,
  hiddenTodos,
  removingTodoId,
  onFocusAdd,
  onToggle,
  go,
}) {
  return (
    <section className={`hm-panel hm-todo hm-enter${overdue ? ' warn' : ''}${todos.length === 0 ? ' is-empty' : ''}`} style={{ '--d': '75ms' }}>
      <div className="hm-panel-head">
        <div className="hm-panel-title-wrap">
          <h2>
            <CheckSquareOutlined />
            今日待办
            {todoToday > 0 && <i className="hm-badge">{todoToday}</i>}
            {overdue > 0 && <i className="hm-badge warn">{overdue} 逾期</i>}
          </h2>
        </div>
        <div className="hm6-panel-acts">
          {onFocusAdd && todos.length > 0 && (
            <button type="button" className="hm-chip-btn" onClick={onFocusAdd}>
              <PlusOutlined /> 新建
            </button>
          )}
          <button type="button" className="hm-link" onClick={() => go('#/todo')}>
            管理 <ArrowRightOutlined />
          </button>
        </div>
      </div>

      <div className="hm-todo-list">
        {todos.length === 0 ? (
          <div className="hm-todo-empty">
            <span className="hm-todo-empty-ico"><CheckOutlined /></span>
            <span>今日待办已清空，保持专注</span>
            {onFocusAdd && (
              <button type="button" className="hm-empty-btn ghost" onClick={onFocusAdd}>
                <PlusOutlined /> 记一条待办
              </button>
            )}
          </div>
        ) : todos.map((t) => {
          const isOverdue = !t.done && t.due_at && t.due_at < Date.now();
          const d = t.due_at ? dayjs(t.due_at) : null;
          return (
            <div
              key={t.id}
              className={`hm-todo-row${t.done ? ' done' : ''}${removingTodoId === t.id ? ' out' : ''}`}
            >
              <button
                type="button"
                className="hm-check"
                aria-label={t.done ? '取消完成' : '完成'}
                onClick={() => onToggle(t)}
              >
                {t.done && <CheckOutlined />}
              </button>
              <div className="hm-todo-main">
                <div className="hm-todo-title">{t.title}</div>
                {(t.priority === 2 || d) && (
                  <div className="hm-todo-meta">
                    {t.priority === 2 && <em className="hi">高</em>}
                    {d && (
                      <span className={isOverdue ? 'bad' : ''}>
                        <ClockCircleOutlined />
                        {d.isSame(now, 'day') ? d.format('HH:mm') : d.format('M/D HH:mm')}
                      </span>
                    )}
                  </div>
                )}
              </div>
            </div>
          );
        })}
      </div>

      {hiddenTodos > 0 && (
        <button type="button" className="hm-todo-more" onClick={() => go('#/todo')}>
          还有 {hiddenTodos} 项待办 <ArrowRightOutlined />
        </button>
      )}
    </section>
  );
}
