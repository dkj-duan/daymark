import React from 'react';
import { Checkbox, Input, Modal } from 'antd';
import { SearchOutlined } from '@ant-design/icons';

export default function LlmBatchImportModal({
  open, onCancel, onOk, query, onQueryChange, picked, onPickedChange, models,
}) {
  return (
    <Modal
      open={open}
      title="从已拉取列表批量导入模型"
      width={540}
      okText={`保存目录（${picked.length}）`}
      onOk={onOk}
      onCancel={onCancel}
    >
      <div className="llm-import">
        <Input
          allowClear
          prefix={<SearchOutlined style={{ color: 'var(--text3)' }} />}
          placeholder="过滤模型 ID…"
          value={query}
          onChange={(e) => onQueryChange(e.target.value)}
        />
        <div className="llm-import-list">
          <Checkbox.Group
            value={picked}
            onChange={onPickedChange}
            style={{ display: 'flex', flexDirection: 'column', gap: 6, width: '100%' }}
          >
            {models.map((id) => (
              <Checkbox key={id} value={id} style={{ marginInlineStart: 0 }}>
                <code style={{ fontSize: 12.5 }}>{id}</code>
              </Checkbox>
            ))}
          </Checkbox.Group>
          {!models.length && (
            <div style={{ textAlign: 'center', color: 'var(--text3)', padding: '20px 0' }}>无匹配模型</div>
          )}
        </div>
      </div>
    </Modal>
  );
}
