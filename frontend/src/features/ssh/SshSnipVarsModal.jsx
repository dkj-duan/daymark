import React, { useEffect, useState } from 'react';
import { Input, Modal } from 'antd';
import { extractSnipVars, renderSnipVars } from './sshEnv.js';

/**
 * 快捷命令变量填写弹窗（如 `systemctl status {{service}}`）。
 */
export default function SshSnipVarsModal({ pending, onCancel, onConfirm }) {
  const [values, setValues] = useState({});
  const vars = pending ? extractSnipVars(pending.command) : [];

  useEffect(() => {
    if (!pending) return;
    const init = {};
    extractSnipVars(pending.command).forEach((k) => { init[k] = ''; });
    setValues(init);
  }, [pending]);

  const preview = pending ? renderSnipVars(pending.command, values) : '';

  const submit = () => {
    if (!pending) return;
    onConfirm(preview);
  };

  return (
    <Modal
      title={pending ? `填写参数 · ${pending.name || '快捷命令'}` : '填写参数'}
      open={!!pending}
      onCancel={onCancel}
      onOk={submit}
      okText="发送命令"
      cancelText="取消"
      width={460}
      destroyOnClose
    >
      <div className="ssh-form">
        {vars.map((k, idx) => (
          <div className="ssh-form-item" key={k}>
            <label>{k}</label>
            <Input
              autoFocus={idx === 0}
              placeholder={`输入 ${k}`}
              value={values[k] || ''}
              onChange={(e) => setValues((prev) => ({ ...prev, [k]: e.target.value }))}
              onPressEnter={submit}
            />
          </div>
        ))}
        <div className="ssh-form-item">
          <label>命令预览</label>
          <code className="ssh-vars-preview">{preview}</code>
        </div>
      </div>
    </Modal>
  );
}
