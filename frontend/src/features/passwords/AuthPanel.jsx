/* 密码库的未建库 / 锁定 / 缺组件三种入口卡片。
   表单状态由页面持有（提交后立即清空），本组件只负责展示与输入。 */
import React from 'react';
import { Button, Input } from 'antd';
import { LockOutlined, SafetyCertificateOutlined } from '@ant-design/icons';

export default function AuthPanel({
  mode, count = 0, busy = false, error = '', master = '', confirm = '',
  onMaster, onConfirm, onSubmit,
}) {
  if (mode === 'crypto') {
    return (
      <div className="pw-auth-wrap">
        <div className="pw-auth card">
          <span className="pw-auth-ico"><SafetyCertificateOutlined /></span>
          <h2>缺少加密组件</h2>
          <p>密码库需要 cryptography 才能启用；缺包时不会以明文保存。安装后重启应用：</p>
          <pre className="pw-install">pip install cryptography</pre>
        </div>
      </div>
    );
  }
  const setup = mode === 'setup';
  return (
    <div className="pw-auth-wrap">
      <div className="pw-auth card">
        <span className="pw-auth-ico">{setup ? <SafetyCertificateOutlined /> : <LockOutlined />}</span>
        <h2>{setup ? '建立本地密码库' : '打开密码库'}</h2>
        <p>
          {setup
            ? '用一个主密码保护所有账号。主密码不会被保存，忘记后无法找回。'
            : `已保存 ${count || 0} 条密码，输入主密码解锁。`}
        </p>
        {error ? <div className="pw-auth-err">{error}</div> : null}
        <form className="pw-auth-form" onSubmit={onSubmit}>
          <Input.Password
            value={master}
            autoFocus
            autoComplete={setup ? 'new-password' : 'current-password'}
            placeholder={setup ? '设置主密码（至少 8 位）' : '主密码'}
            onChange={(e) => onMaster(e.target.value)}
          />
          {setup ? (
            <Input.Password
              value={confirm}
              autoComplete="new-password"
              placeholder="再输入一次主密码"
              onChange={(e) => onConfirm(e.target.value)}
            />
          ) : null}
          <Button type="primary" htmlType="submit" block loading={busy}>
            {setup ? '建立并解锁' : '解锁'}
          </Button>
        </form>
        <div className="pw-auth-foot">
          AES-256-GCM · scrypt · 密钥只驻内存，离开页面后自动锁定
        </div>
      </div>
    </div>
  );
}
