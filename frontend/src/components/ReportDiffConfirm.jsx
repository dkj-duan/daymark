import React from 'react';
import { Modal, Space } from 'antd';
import { CheckOutlined } from '@ant-design/icons';
import { Markdown } from '../lib/markdown.jsx';

/**
 * LLM 润色结果 Diff 确认弹窗（周报 / 开发日志 / 预览弹窗共用）：
 * 左模板原文、右 LLM 润色稿，用户点「保存润色稿 / 改用模板 / 取消」才落库。
 * 受控组件：状态与保存动作都由父级持有。
 */
export default function ReportDiffConfirm({
  open, title, template, polished, llmError, busy,
  onSavePolished, onSaveTemplate, onCancel,
}) {
  return (
    <Modal
      open={open}
      onCancel={onCancel}
      width={1100}
      title={title}
      footer={
        <Space wrap>
          <button type="button" className="gen-pill" onClick={onSaveTemplate} disabled={busy}>改用模板</button>
          <button type="button" className="gen-pill" onClick={onCancel} disabled={busy}>取消</button>
          <button type="button" className="gen-pill solid" onClick={onSavePolished} disabled={busy}>
            <CheckOutlined /><span>保存润色稿</span>
          </button>
        </Space>
      }
    >
      <div className="gen-diff-grid">
        <div className="gen-diff-col">
          <div className="gen-diff-label">模板原文</div>
          <div className="md-body gen-diff-body"><Markdown text={template || ''} /></div>
        </div>
        <div className="gen-diff-col">
          <div className="gen-diff-label gen-diff-label-llm">LLM 润色</div>
          <div className="md-body gen-diff-body"><Markdown text={polished || ''} /></div>
        </div>
      </div>
      {llmError && (
        <div className="gen-diff-warn">提示：{llmError}</div>
      )}
    </Modal>
  );
}
