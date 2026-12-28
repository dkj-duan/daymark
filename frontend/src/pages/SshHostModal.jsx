import React from 'react';
import { Input, InputNumber, Modal, Radio } from 'antd';
import ProjectTagPicker from '../components/ProjectTagPicker.jsx';

/* 主机新建/编辑弹窗。表单状态在父级（hostModal），这里纯受控渲染：
   编辑时密码留空 = 保留原密码（后端约定，见 api_ssh.ssh_host_save）。
   布局约定：必填在上（名称 / 主机:端口 / 用户名:认证 / 凭据），可选靠后（分组）。 */
export default function SshHostModal({ form, hosts, onChange, onSave, onClose }) {
  return (
    <Modal title={form?.id ? '编辑连接' : '新建连接'}
      open={!!form} onOk={onSave} onCancel={onClose}
      okText="保存" cancelText="取消" zIndex={1100} destroyOnClose
      width={460}>
      {form && (
        <div className="ssh-form">
          <div className="ssh-form-item">
            <label>连接名称</label>
            <Input placeholder="如：生产机" value={form.name}
              onChange={(e) => onChange((f) => ({ ...f, name: e.target.value }))} />
          </div>
          <div className="ssh-form-row">
            <div className="ssh-form-item grow">
              <label>主机地址</label>
              <Input placeholder="IP 或域名" value={form.host}
                onChange={(e) => onChange((f) => ({ ...f, host: e.target.value }))} />
            </div>
            <div className="ssh-form-item port">
              <label>端口</label>
              <InputNumber min={1} max={65535} value={form.port}
                onChange={(v) => onChange((f) => ({ ...f, port: v || 22 }))} />
            </div>
          </div>
          <div className="ssh-form-row">
            <div className="ssh-form-item grow">
              <label>用户名</label>
              <Input placeholder="root" value={form.username}
                onChange={(e) => onChange((f) => ({ ...f, username: e.target.value }))} />
            </div>
            <div className="ssh-form-item">
              <label>认证方式</label>
              <Radio.Group value={form.auth_type} buttonStyle="solid"
                optionType="button"
                onChange={(e) => onChange((f) => ({ ...f, auth_type: e.target.value }))}
                options={[{ value: 'password', label: '密码' },
                  { value: 'key', label: '私钥' }]} />
            </div>
          </div>
          {form.auth_type === 'password' ? (
            <div className="ssh-form-item">
              <label>密码</label>
              <Input.Password placeholder="保存在本机，不会上传"
                value={form.password || ''}
                onChange={(e) => onChange((f) => ({ ...f, password: e.target.value }))} />
            </div>
          ) : (
            <div className="ssh-form-item">
              <label>私钥路径</label>
              <Input placeholder="如 C:\Users\你\.ssh\id_rsa" value={form.key_path}
                onChange={(e) => onChange((f) => ({ ...f, key_path: e.target.value }))} />
            </div>
          )}
          <div className="ssh-form-item">
            <label>分组（可选）</label>
            <Input list="ssh-group-names" placeholder="如：生产环境"
              value={form.group_name || ''}
              onChange={(e) => onChange((f) => ({ ...f, group_name: e.target.value }))} />
            <datalist id="ssh-group-names">
              {[...new Set(hosts.map((h) => (h.group_name || '').trim())
                .filter(Boolean))].map((g) => (
                <option key={g} value={g} />
              ))}
            </datalist>
          </div>
          <div className="ssh-form-item">
            <label>所属项目（可选）</label>
            <ProjectTagPicker
              kind="ssh"
              mode="select"
              size="middle"
              value={form.project_ids || []}
              onChange={(ids) => onChange((f) => ({ ...f, project_ids: ids }))}
            />
          </div>
        </div>
      )}
    </Modal>
  );
}
