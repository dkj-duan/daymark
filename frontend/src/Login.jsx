import React, { useState } from 'react';
import { Card, Input, Button, Space, Typography, App as AntApp } from 'antd';
import { api } from './api.js';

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
      <Card style={{ width: 340, textAlign: 'center' }} styles={{ body: { padding: '32px 28px' } }}>
        <Space direction="vertical" size={14} style={{ width: '100%' }}>
          <svg className="brand-logo" viewBox="0 0 32 32" style={{ margin: '0 auto' }}>
            <defs>
              <linearGradient id="lg-login" x1="0" y1="0" x2="1" y2="1">
                <stop offset="0" stopColor="#38bdf8" />
                <stop offset="1" stopColor="#818cf8" />
              </linearGradient>
            </defs>
            <rect width="32" height="32" rx="9" fill="url(#lg-login)" />
            <polyline
              points="4,17 10,17 13,9 17,24 20,17 28,17"
              fill="none" stroke="#071022" strokeWidth="2.8"
              strokeLinecap="round" strokeLinejoin="round"
            />
          </svg>
          <Typography.Text strong style={{ fontSize: 18 }}>Vigil 哨兵监控</Typography.Text>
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
