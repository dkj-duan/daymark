import React, { useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Input, TimePicker } from 'antd';
import { CopyOutlined, GithubOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../../../lib/api.js';
import { writeClipboard } from '../../../lib/clipboard.js';
import { FieldSwitch, PanelHead, SettingTile, SettingsSection } from '../fields.jsx';

/** GitHub 热榜的授权与每日快照设置；热榜 AI 模型配置留在热榜页面。 */
export default function GithubSettingsPanel({
  hasToken, token, onTokenChange, onTokenClear, onAuthorized,
  autoFetch, setAutoFetch, fetchTime, setFetchTime,
}) {
  const { message } = AntApp.useApp();
  const [auth, setAuth] = useState(null);
  const [authMessage, setAuthMessage] = useState('');
  const [authBusy, setAuthBusy] = useState(false);
  const timerRef = useRef(0);
  const flowRef = useRef(0);
  const codeInput = useRef(null);
  useEffect(() => () => {
    flowRef.current += 1;
    clearTimeout(timerRef.current);
  }, []);

  const stopAuth = (message) => {
    flowRef.current += 1;
    clearTimeout(timerRef.current);
    setAuth(null);
    setAuthBusy(false);
    if (message) setAuthMessage(message);
  };

  const pollAuth = async (session) => {
    if (flowRef.current !== session.flow) return;
    if (Date.now() > session.deadline) {
      stopAuth('授权码已过期，请重新申请');
      return;
    }
    try {
      const result = await api('POST', '/api/trending/github/device-token', {
        device_code: session.device_code,
      });
      if (flowRef.current !== session.flow) return;
      if (result.status === 'ok') {
        stopAuth('已保存 Token，可以管理公开和私有仓库。');
        onAuthorized?.();
        return;
      }
      if (result.status === 'error') {
        stopAuth(result.detail || '授权失败，请重试');
        return;
      }
      if (Number.isFinite(result.interval)) session.interval = Math.max(session.interval, result.interval);
      setAuthMessage(result.detail || '等待 GitHub 确认，授权完成后会自动保存。');
    } catch (error) {
      if (flowRef.current !== session.flow) return;
      // GitHub 授权允许短暂网络抖动；继续轮询，并把暂时失败反馈给用户。
      setAuthMessage(`授权检查暂时失败，正在重试：${error.message || '网络错误'}`);
    }
    timerRef.current = setTimeout(() => pollAuth(session), (session.interval + 1) * 1000);
  };

  const startAuth = async () => {
    const flow = ++flowRef.current;
    clearTimeout(timerRef.current);
    setAuthBusy(true);
    setAuthMessage('正在向 GitHub 申请授权码…');
    try {
      const result = await api('POST', '/api/trending/github/device-code', {});
      if (flowRef.current !== flow) return;
      const session = {
        ...result,
        flow,
        interval: result.interval || 5,
        deadline: Date.now() + (result.expires_in || 900) * 1000,
      };
      setAuth(session);
      setAuthMessage('在浏览器打开授权页并输入上面的码，确认后会自动保存…');
      timerRef.current = setTimeout(() => pollAuth(session), session.interval * 1000);
    } catch (error) {
      if (flowRef.current !== flow) return;
      setAuthBusy(false);
      setAuthMessage(error.message || '申请授权码失败');
    }
  };

  const copyCode = async () => {
    if (await writeClipboard(auth?.user_code)) {
      message.success('已复制授权码');
    } else {
      codeInput.current?.focus({ cursor: 'all' });
      message.warning('无法直接复制，请按 Ctrl+C 复制已选中的授权码。');
    }
  };

  return (
    <div className="set-panel card ai-panel">
      <PanelHead icon={<GithubOutlined />} color="ico-blue" title="GitHub 热榜"
        desc="配置 GitHub 授权与每日快照；AI 模型在热榜页面选择" />
      <SettingsSection title="GitHub 授权" description="设备授权申请 repo 权限，可在日迹中管理公开和私有仓库">
        <SettingTile label="设备授权" description="在 GitHub 确认账号和权限后，Token 会自动保存在日迹。授权页显示 GitHub CLI。">
          <div className="llm-inline">
            <Button type={auth ? 'default' : 'primary'} danger={!!auth}
              loading={authBusy && !auth}
              onClick={() => (auth ? stopAuth('已取消授权') : startAuth())}>
              {auth ? '取消授权' : hasToken ? '重新授权' : '授权管理仓库'}
            </Button>
            {auth && (
              <>
                <Input ref={codeInput} readOnly value={auth.user_code} aria-label="GitHub 授权码"
                  className="github-device-code" onFocus={(event) => event.currentTarget.select()} />
                <Button icon={<CopyOutlined />} onClick={copyCode}>复制授权码</Button>
                <a href={auth.verification_uri} target="_blank" rel="noreferrer">打开授权页</a>
              </>
            )}
          </div>
          {authMessage && <div className="sf-note">{authMessage}</div>}
        </SettingTile>
        <SettingTile
          label="访问 Token"
          description={hasToken
            ? '已保存，留空不修改'
            : '可选，授权后无需手动填写'}
        >
          <div className="llm-inline">
            <Input.Password
              className="llm-inline-main"
              placeholder={hasToken ? '留空则保持已存 Token' : 'ghp_…（可选）'}
              value={token ?? ''}
              onChange={(event) => onTokenChange?.(event.target.value)}
            />
            {hasToken && (
              <Button danger onClick={() => onTokenClear?.()}>清除</Button>
            )}
          </div>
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
