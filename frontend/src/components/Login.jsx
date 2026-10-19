import React, { useState } from 'react';
import { Card, Input, Button, Space, Typography, App as AntApp } from 'antd';
import { api } from '../lib/api.js';
import BrandMark from './BrandMark.jsx';

export default function Login({ onOk }) {
  const { message } = AntApp.useApp();
  const [password, setPassword] = useState('');
  const [loading, setLoading] = useState(false);

  const submit = async () => {
    if (!password) return;
    setLoading(true);
    try {
      await api('POST', '/api/login', { password });
      onOk();
    } catch (e) {
      message.error(e.message);
    }
    setLoading(false);
  };

  return (
    <div className="login-bg">
      <Card className="login-card" style={{ width: 340, textAlign: 'center' }} styles={{ body: { padding: '32px 28px' } }}>
        <Space direction="vertical" size={14} style={{ width: '100%' }}>
          <BrandMark size={52} />
          <Typography.Text strong style={{ fontSize: 18 }}>
            <span style={{ fontFamily: 'var(--font-brand-cn)', fontWeight: 500, letterSpacing: '.04em' }}>日迹</span>
            <span style={{ fontFamily: 'var(--font-brand-en)', fontWeight: 400, marginLeft: 6 }}>Daymark</span>
          </Typography.Text>
          <Typography.Text type="secondary">此面板已开启访问密码</Typography.Text>
          <Input.Password
            placeholder="访问密码"
            value={password}
            onChange={(e) => setPassword(e.target.value)}
            onPressEnter={submit}
            autoFocus
          />
          <Button type="primary" block loading={loading} onClick={submit}>进入</Button>
        </Space>
      </Card>
    </div>
  );
}
