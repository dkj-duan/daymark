import React from 'react';
import { Input, InputNumber, Modal, Radio, Space } from 'antd';

/* 主机新建/编辑弹窗。表单状态在父级（hostModal），这里纯受控渲染：
   编辑时密码留空 = 保留原密码（后端约定，见 api_ssh.ssh_host_save）。 */
export default function SshHostModal({ form, hosts, onChange, onSave, onClose }) {
  return (
    <Modal title={form?.id ? '编辑连接' : '新建连接'}
      open={!!form} onOk={onSave} onCancel={onClose}
      okText="保存" cancelText="取消" zIndex={1100} destroyOnClose>
      {form && (
        <Space direction="vertical" style={{ width: '100%' }} size={10}>
          <Space style={{ width: '100%' }} size={8}>
            <Input style={{ flex: 1 }} placeholder="连接名称（如：生产机）"
              value={form.name}
              onChange={(e) => onChange((f) => ({ ...f, name: e.target.value }))} />
            <InputNumber style={{ width: 90 }} min={1} max={65535}
              value={form.port}
              onChange={(v) => onChange((f) => ({ ...f, port: v || 22 }))} />
          </Space>
          <Input list="ssh-group-names" placeholder="分组（可留空，如：生产环境）"
            value={form.group_name || ''}
            onChange={(e) => onChange((f) => ({ ...f, group_name: e.target.value }))} />
          <datalist id="ssh-group-names">
            {[...new Set(hosts.map((h) => (h.group_name || '').trim())
              .filter(Boolean))].map((g) => (
              <option key={g} value={g} />
            ))}
          </datalist>
          <Input placeholder="主机地址（IP 或域名）" value={form.host}
            onChange={(e) => onChange((f) => ({ ...f, host: e.target.value }))} />
          <Input placeholder="用户名" value={form.username}
            onChange={(e) => onChange((f) => ({ ...f, username: e.target.value }))} />
          <Radio.Group value={form.auth_type} buttonStyle="solid"
            optionType="button"
            onChange={(e) => onChange((f) => ({ ...f, auth_type: e.target.value }))}
            options={[{ value: 'password', label: '密码登录' },
              { value: 'key', label: '私钥登录' }]} />
          {form.auth_type === 'password' ? (
            <Input.Password placeholder="密码（保存在本机，不会上传）"
              value={form.password || ''}
              onChange={(e) => onChange((f) => ({ ...f, password: e.target.value }))} />
          ) : (
            <Input placeholder="私钥路径（如 C:\\Users\\你\\.ssh\\id_rsa）"
              value={form.key_path}
              onChange={(e) => onChange((f) => ({ ...f, key_path: e.target.value }))} />
          )}
        </Space>
      )}
    </Modal>
  );
}
