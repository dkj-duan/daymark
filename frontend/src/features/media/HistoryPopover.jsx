import React, { useState } from 'react';
import { Popover, Tooltip } from 'antd';
import {
  ClearOutlined, DownOutlined, FolderOpenOutlined, HistoryOutlined,
  RedoOutlined, RollbackOutlined, UndoOutlined,
} from '@ant-design/icons';
import './HistoryPopover.css';

/**
 * 图片 / 视频共用的紧凑操作历史胶囊 + 悬浮时间线弹层。
 * - mode="steps"：图片处理撤销/重做步骤栈（支持跳步、撤销、重做、恢复原图）
 * - mode="records"：视频处理本次会话已完成的操作记录（支持快捷打开输出目录、清空）
 * 始终保持单行固定高度，步骤再多也绝不换行、不顶掉工作区布局。
 */
export default function HistoryPopover({
  mode = 'steps',
  /* mode="steps" */
  steps = [],
  activeIdx = 0,
  canUndo = false,
  canRedo = false,
  hasModified = false,
  onJump,
  onUndo,
  onRedo,
  onRestore,
  /* mode="records" */
  records = [],
  onOpenDir,
  onClearRecords,
}) {
  const [open, setOpen] = useState(false);

  if (mode === 'steps') {
    const visibleSteps = steps.slice(1);
    if (!visibleSteps.length) return null;
    const total = visibleSteps.length;
    const curStepNum = Math.max(0, Math.min(activeIdx, total));
    const curLabel = steps[activeIdx]?.label || '原图';

    const content = (
      <div className="med-hist-pop">
        <div className="med-hist-pop-head">
          <span>操作历史</span>
          <span>第 {curStepNum} / {total} 步</span>
        </div>
        <div className="med-hist-list" role="listbox" aria-label="处理步骤列表">
          {visibleSteps.map((step, i) => {
            const realIdx = i + 1;
            const isCur = realIdx === activeIdx;
            const isFuture = realIdx > activeIdx;
            return (
              <button
                key={`${realIdx}-${step.label}`}
                type="button"
                role="option"
                aria-selected={isCur}
                className={`med-hist-item${isCur ? ' on' : ''}${isFuture ? ' future' : ''}`}
                onClick={() => {
                  onJump?.(realIdx);
                  setOpen(false);
                }}
              >
                <span className="med-hist-no">#{realIdx}</span>
                <span className="med-hist-lbl" title={step.label}>{step.label}</span>
                {isCur && <span className="med-hist-tag">当前</span>}
              </button>
            );
          })}
        </div>
        <div className="med-hist-pop-foot">
          <div style={{ display: 'inline-flex', gap: 5 }}>
            <button
              type="button"
              className="med-hist-foot-btn"
              disabled={!canUndo}
              onClick={() => onUndo?.()}
              title="撤销 (Ctrl+Z)"
            >
              <UndoOutlined /> 撤销
            </button>
            <button
              type="button"
              className="med-hist-foot-btn"
              disabled={!canRedo}
              onClick={() => onRedo?.()}
              title="重做 (Ctrl+Shift+Z)"
            >
              <RedoOutlined /> 重做
            </button>
          </div>
          {hasModified && (
            <button
              type="button"
              className="med-hist-foot-btn"
              onClick={() => {
                onRestore?.();
                setOpen(false);
              }}
            >
              <RollbackOutlined /> 回到原图
            </button>
          )}
        </div>
      </div>
    );

    return (
      <div className="med-hist-bar" aria-label="处理步骤历史">
        <Popover
          content={content}
          trigger="click"
          placement="bottomRight"
          open={open}
          onOpenChange={setOpen}
        >
          <button
            type="button"
            className={`med-hist-trigger${open ? ' open' : ''}`}
            title={`查看全部 ${total} 步处理历史（当前：${curLabel}）`}
          >
            <HistoryOutlined className="ico" />
            <span>历史</span>
            <span className="cnt">{curStepNum}/{total}</span>
            <span className="cur">{curLabel}</span>
            <DownOutlined className="caret" />
          </button>
        </Popover>
        {hasModified && (
          <button
            type="button"
            className="med-hist-reset"
            onClick={() => onRestore?.()}
            title="恢复为最初导入的原图（可 Ctrl+Z 撤回）"
          >
            <RollbackOutlined /> 原图
          </button>
        )}
      </div>
    );
  }

  /* mode === 'records'（视频处理历史） */
  if (!records.length) return null;

  const content = (
    <div className="med-hist-pop">
      <div className="med-hist-pop-head">
        <span>本次处理历史</span>
        <span>共 {records.length} 条</span>
      </div>
      <div className="med-hist-list">
        {records.map((rec) => (
          <div key={rec.id} className="med-hist-rec">
            <div className="med-hist-rec-main">
              <div className="med-hist-rec-top">
                <span>{rec.label}</span>
                <span className="med-hist-rec-time">{rec.time}</span>
              </div>
              <div className="med-hist-rec-sub" title={rec.path || rec.summary}>
                {rec.summary}{rec.path ? ` · ${rec.path}` : ''}
              </div>
            </div>
            {rec.path && (
              <Tooltip title="打开输出目录">
                <button
                  type="button"
                  className="med-hist-rec-btn"
                  onClick={() => {
                    onOpenDir?.(rec.path);
                    setOpen(false);
                  }}
                  aria-label="打开输出目录"
                >
                  <FolderOpenOutlined />
                </button>
              </Tooltip>
            )}
          </div>
        ))}
      </div>
      <div className="med-hist-pop-foot">
        <span style={{ fontSize: 11, color: 'var(--text3)' }}>仅保留本次会话记录</span>
        <button
          type="button"
          className="med-hist-foot-btn danger"
          onClick={() => {
            onClearRecords?.();
            setOpen(false);
          }}
        >
          <ClearOutlined /> 清空
        </button>
      </div>
    </div>
  );

  return (
    <div className="med-hist-bar" aria-label="视频处理历史">
      <Popover
        content={content}
        trigger="click"
        placement="bottomRight"
        open={open}
        onOpenChange={setOpen}
      >
        <button
          type="button"
          className={`med-hist-trigger${open ? ' open' : ''}`}
          title="查看本次视频处理历史"
        >
          <HistoryOutlined className="ico" />
          <span>历史</span>
          <span className="cnt">{records.length}</span>
          <span className="cur">{records[0]?.label}</span>
          <DownOutlined className="caret" />
        </button>
      </Popover>
    </div>
  );
}
