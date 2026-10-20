/* 更换主密码：当前 / 新 / 确认三段输入；提交交给页面（后端整批重加密）。 */
import React, { useEffect, useState } from 'react';
import { App as AntApp, Input, Modal } from 'antd';
import { MASTER_MIN } from './constants.js';

export default function ChangeMasterModal({ open, onCancel, onSubmit }) {
  const { message } = AntApp.useApp();
  const [current, setCurrent] = useState('');
  const [next, setNext] = useState('');
  const [confirm, setConfirm] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!open) return;
    setCurrent('');
    setNext('');
    setConfirm('');
  }, [open]);

  const reset = () => {
    setCurrent('');
    setNext('');
    setConfirm('');
  };

  const submit = async () => {
    if (next.length < MASTER_MIN) {
      message.warning(`新主密码至少 ${MASTER_MIN} 位`);
      return;
    }
    if (next !== confirm) {
      message.warning('两次输入的新主密码不一致');
      return;
    }
    setBusy(true);
    try {
      const ok = await onSubmit?.({ current, next });
      if (ok) reset();
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      title="修改主密码"
      open={open}
      confirmLoading={busy}
      okText="更换主密码"
      cancelText="取消"
      onOk={submit}
      onCancel={() => { if (!busy) { reset(); onCancel?.(); } }}
      maskClosable={!busy}
    >
      <div className="pw-form">
        <div className="pw-form-tip">
          更换会把全部密码用新主密码重新加密；新主密码同样无法找回。
        </div>
        <label className="pw-label" htmlFor="pw-cur">当前主密码</label>
        <Input.Password id="pw-cur" value={current} autoComplete="current-password"
          onChange={(e) => setCurrent(e.target.value)} />
        <label className="pw-label" htmlFor="pw-new">新主密码</label>
        <Input.Password id="pw-new" value={next} autoComplete="new-password"
          placeholder={`至少 ${MASTER_MIN} 位`} onChange={(e) => setNext(e.target.value)} />
        <label className="pw-label" htmlFor="pw-new2">确认新主密码</label>
        <Input.Password id="pw-new2" value={confirm} autoComplete="new-password"
          onChange={(e) => setConfirm(e.target.value)} />
      </div>
    </Modal>
  );
}
