/* 一次执行记录的详情视图（结果弹窗、历史弹窗共用这一份，别再各写一套）：
   状态/触发/耗时 → 错误 → 逐节点步骤（重试次数、复用产出等细节都在 steps 里）
   → 最终结果（按内容智能渲染，可复制）。 */
import React from 'react';
import { Button, Tag } from 'antd';
import { CopyOutlined } from '@ant-design/icons';
import AutoResult from './AutoResult.jsx';
import { fmtAgo, fmtDuration } from '../lib/util.js';

const RUN_TAG = { ok: 'success', failed: 'error', running: 'processing', skipped: 'default' };
const RUN_TEXT = { ok: '成功', failed: '失败', running: '执行中', skipped: '已跳过' };
const NODE_TAG = { ok: 'success', failed: 'error', running: 'processing', skipped: 'default' };
const TRIGGER_TEXT = { manual: '手动', schedule: '定时', resume: '续跑', launcher: '启动器' };

export function triggerText(trigger) {
  return TRIGGER_TEXT[trigger] || trigger || '手动';
}

export default function AutoRunView({ run, onCopy }) {
  if (!run) return null;
  const steps = run.steps || [];
  return (
    <>
      <div className="auto-run-head">
        <Tag color={RUN_TAG[run.status] || 'default'}>
          {RUN_TEXT[run.status] || run.status}
        </Tag>
        <span className="auto-run-sub">
          {triggerText(run.trigger)}执行 · {fmtAgo(run.started_at)}
          {run.finished_at
            ? ` · 耗时 ${fmtDuration(run.finished_at - run.started_at)}`
            : ''}
          {steps.length ? ` · ${steps.length} 步` : ''}
        </span>
      </div>

      {run.error ? <div className="auto-run-error">{run.error}</div> : null}

      {steps.length > 0 && (
        <div className="auto-steps">
          {steps.map((step, index) => (
            <div className="auto-step" key={`${step.node_id || 'x'}-${index}`}>
              <div className="auto-step-head">
                <Tag color={NODE_TAG[step.status] || 'default'}>
                  {RUN_TEXT[step.status] || step.status || '—'}
                </Tag>
                <span>{step.title || step.type || '步骤'}</span>
                {step.ms ? <span className="auto-step-ms">{step.ms} ms</span> : null}
              </div>
              {(step.detail || step.result || step.error) && (
                <div className="auto-step-body">
                  {step.detail ? (
                    <>
                      <span className="auto-step-key">输入</span>
                      <span className="auto-step-val">{step.detail}</span>
                    </>
                  ) : null}
                  {step.result ? (
                    <>
                      <span className="auto-step-key">产出</span>
                      <span className="auto-step-val">{step.result}</span>
                    </>
                  ) : null}
                  {step.error ? (
                    <>
                      <span className="auto-step-key auto-step-key-err">错误</span>
                      <span className="auto-step-val auto-step-val-err">{step.error}</span>
                    </>
                  ) : null}
                </div>
              )}
            </div>
          ))}
        </div>
      )}

      {run.output_md ? (
        <>
          <div className="auto-out-head">
            <span>最终结果</span>
            <Button size="small" type="text" icon={<CopyOutlined />}
              onClick={() => onCopy?.(run.output_md)}>复制</Button>
          </div>
          <AutoResult text={run.output_md} />
        </>
      ) : null}
    </>
  );
}
