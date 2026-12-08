import React, { useEffect, useRef, useState } from 'react';
import { Button, Input, TimePicker } from 'antd';
import { GithubOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../../../lib/api.js';
import { FieldSwitch, PanelHead, SettingTile, SettingsSection } from '../fields.jsx';

/** GitHub 热榜的授权与每日快照设置；热榜 AI 模型配置留在热榜页面。 */
export default function GithubSettingsPanel({
  hasToken, token, onTokenChange, onTokenClear, onAuthorized,
  autoFetch, setAutoFetch, fetchTime, setFetchTime,
}) {
  const [editingToken, setEditingToken] = useState(false);
  const [auth, setAuth] = useState(null);
  const [authMessage, setAuthMessage] = useState('');
  const [authBusy, setAuthBusy] = useState(false);
  const timerRef = useRef(0);
  useEffect(() => () => clearTimeout(timerRef.current), []);

  const stopAuth = (message) => {
    clearTimeout(timerRef.current);
    setAuth(null);
    setAuthBusy(false);
    if (message) setAuthMessage(message);
  };

  const pollAuth = async (session) => {
    if (Date.now() > session.deadline) {
      stopAuth('授权码已过期，请重新申请');
      return;
    }
    try {
      const result = await api('POST', '/api/trending/github/device-token', {
        device_code: session.device_code,
      });
      if (result.status === 'ok') {
        stopAuth(result.rate_limit
          ? `授权成功，Token 已保存（配额 ${result.rate_limit} 次/时）`
          : '授权成功，Token 已保存');
        onAuthorized?.();
        return;
      }
      if (result.status === 'error') {
        stopAuth(result.detail || '授权失败，请重试');
        return;
      }
    } catch (error) {
      // GitHub 授权允许短暂网络抖动；继续轮询，并把暂时失败反馈给用户。
      setAuthMessage(`授权检查暂时失败，正在重试：${error.message || '网络错误'}`);
    }
    timerRef.current = setTimeout(() => pollAuth(session), (session.interval + 1) * 1000);
  };

  const startAuth = async () => {
    clearTimeout(timerRef.current);
    setAuthBusy(true);
    setAuthMessage('正在向 GitHub 申请授权码…');
    try {
      const result = await api('POST', '/api/trending/github/device-code', {});
      const session = {
        ...result,
        interval: result.interval || 5,
        deadline: Date.now() + (result.expires_in || 900) * 1000,
      };
      setAuth(session);
      setAuthMessage('在浏览器打开授权页并输入上面的码，确认后会自动保存…');
      timerRef.current = setTimeout(() => pollAuth(session), session.interval * 1000);
    } catch (error) {
      setAuthBusy(false);
      setAuthMessage(error.message || '申请授权码失败');
    }
  };

  return (
    <div className="set-panel card ai-panel">
      <PanelHead icon={<GithubOutlined />} color="ico-blue" title="GitHub 热榜"
        desc="配置公开榜单请求配额与每日快照；AI 模型在热榜页面选择" />
      <SettingsSection title="GitHub 授权" description="官方设备授权只申请公开读取权限，可提高榜单请求配额">
        <SettingTile label="设备授权" description="浏览器确认后自动保存 Token" wide>
          <div className="llm-inline">
            <Button type={auth ? 'default' : 'primary'} danger={!!auth}
              loading={authBusy && !auth}
              onClick={() => (auth ? stopAuth('已取消授权') : startAuth())}>
              {auth ? '取消授权' : '开始授权'}
            </Button>
            {auth && <span>码 <b>{auth.user_code}</b> · <a href={auth.verification_uri}
              target="_blank" rel="noreferrer">打开授权页</a></span>}
          </div>
          {authMessage && <div className="sf-note">{authMessage}</div>}
        </SettingTile>
        <SettingTile label="访问 Token" description={hasToken
          ? '已保存，留空不修改；「清除」删除已存 Token'
          : '可手动粘贴 Token；一键授权后无需填写'}>
          {editingToken ? (
            <div className="llm-inline">
              <Input.Password className="llm-inline-main"
                placeholder={hasToken ? '留空则保持已存 Token' : 'ghp_…（可选）'}
                value={token ?? ''} onChange={(event) => onTokenChange?.(event.target.value)} />
              {hasToken && <Button size="small" danger onClick={() => onTokenClear?.()}>清除</Button>}
              <Button size="small" onClick={() => setEditingToken(false)}>完成</Button>
            </div>
          ) : (
            <div className="settings-value-summary">
              <span>{hasToken ? '已配置 · Token 已脱敏' : '未配置'}</span>
              <Button size="small" onClick={() => setEditingToken(true)}>编辑 Token</Button>
            </div>
          )}
        </SettingTile>
      </SettingsSection>
      <SettingsSection title="每日快照" description="用于计算榜单变化；错过时刻后会在下次运行补抓">
        <SettingTile label="自动抓取">
          <FieldSwitch checked={autoFetch !== false} onChange={(value) => setAutoFetch?.(value)} />
          <TimePicker className="w-time" allowClear={false} format="HH:mm"
            value={dayjs(fetchTime || '09:00', 'HH:mm')}
            onChange={(value) => value && setFetchTime?.(value.format('HH:mm'))} />
        </SettingTile>
      </SettingsSection>
    </div>
  );
}
