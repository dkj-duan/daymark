import React from 'react';
import { Input, Modal, Space } from 'antd';

/* 快捷命令片段表单。form 为 {name, command} 或带 id 的编辑态。 */
export default function SshSnipModal({ form, onChange, onSave, onClose }) {
  return (
    <Modal title={form?.id ? '编辑片段' : '新增片段'}
      open={!!form} onOk={onSave} onCancel={onClose}
      okText="保存" cancelText="取消" zIndex={1200} destroyOnClose>
      <Space direction="vertical" style={{ width: '100%' }} size={8}>
        <Input placeholder="名称（如：查磁盘）" value={form?.name || ''}
          onChange={(e) => onChange((f) => ({ ...f, name: e.target.value }))} />
        <Input.TextArea placeholder="命令（如：df -h）" rows={3}
          value={form?.command || ''}
          onChange={(e) => onChange((f) => ({ ...f, command: e.target.value }))} />
      </Space>
    </Modal>
  );
}
