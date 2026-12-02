/* SFTP 操作窗统一展示远端目标。提交期间锁住关闭和重复提交入口。 */
import React, { useRef, useState } from 'react';
import { App as AntApp, Input, Modal } from 'antd';
import { EditOutlined, FileAddOutlined, FolderAddOutlined } from '@ant-design/icons';
import { api } from '../../lib/api.js';

export function SftpActionDialog({ title, path, label, busy, canSubmit = true, onSubmit, onCancel, children }) {
  return (
    <Modal open className="ssh-fm-dialog" title={title} width={440} destroyOnHidden
      maskClosable={false} closable={!busy} keyboard={!busy}
      okText={label} okButtonProps={{ disabled: !canSubmit }} confirmLoading={busy}
      cancelText="取消" cancelButtonProps={{ disabled: busy }}
      onCancel={() => { if (!busy) onCancel(); }} onOk={onSubmit}>
      <div className="ssh-fm-target" title={path}>{path}</div>
      {children}
    </Modal>
  );
}

const actions = {
  dir: { title: '新建文件夹', url: 'mkdir', label: '创建文件夹', icon: <FolderAddOutlined /> },
  file: { title: '新建文件', url: 'touch', label: '创建文件', icon: <FileAddOutlined /> },
  rename: { title: '重命名', url: 'rename', label: '保存名称', icon: <EditOutlined /> },
};

export function SftpNameDialog({ target, sessionId, onClose, onSaved }) {
  const { message } = AntApp.useApp();
  const action = actions[target.kind];
  const [draft, setDraft] = useState(target.name || '');
  const [busy, setBusy] = useState(false);
  const working = useRef(false);
  const name = draft.trim();
  const invalid = !!name && (name === '.' || name === '..' || name.includes('/') || name.includes('\\')
    || name.includes('\u0000') || [...name].length > 255);
  const canSubmit = !!name && !invalid && name !== target.name;
  const submit = async () => {
    if (!canSubmit || working.current) return;
    working.current = true;
    setBusy(true);
    try {
      await api('POST', `/api/ssh/sftp/${action.url}`, {
        session_id: sessionId, name,
        ...(target.kind === 'rename' ? { remote_path: target.path } : { parent: target.path }),
      });
      message.success(`${action.title}成功`);
      onSaved(name);
    } catch (error) {
      message.error(error.message || `${action.title}失败`);
    } finally {
      working.current = false;
      setBusy(false);
    }
  };
  return (
    <SftpActionDialog title={action.title} path={target.path} label={action.label} busy={busy}
      canSubmit={canSubmit} onSubmit={submit} onCancel={onClose}>
      <label className="ssh-fm-field">
        <span>{target.kind === 'rename' ? '新名称' : '名称'}</span>
        <Input aria-label="远端名称" autoFocus value={draft} onFocus={(event) => event.target.select()}
          disabled={busy} status={invalid ? 'error' : undefined} prefix={action.icon}
          onChange={(event) => setDraft(event.target.value)} onPressEnter={submit} />
      </label>
      {invalid && <p className="ssh-fm-field-error">请输入最多 255 字符的单个文件名，避免路径分隔符和「.」「..」。</p>}
    </SftpActionDialog>
  );
}
