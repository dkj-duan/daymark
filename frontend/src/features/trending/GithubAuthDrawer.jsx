import React, { useEffect, useState } from 'react';
import { Button, Drawer, Space, Spin, message } from 'antd';
import { api } from '../../lib/api.js';
import GithubSettingsPanel from '../../pages/settings/panels/GithubSettingsPanel.jsx';
import '../../styles/settings.css';
import '../../styles/ai.css';

/* 热榜页内直接复用「设置 → GitHub 热榜」的授权与每日快照面板（单一真源）。 */
export default function GithubAuthDrawer({ open, onClose, onChanged }) {
  const [loading, setLoading] = useState(false);
  const [saving, setSaving] = useState(false);
  const [hasToken, setHasToken] = useState(false);
  const [token, setToken] = useState('');
  const [clearToken, setClearToken] = useState(false);
  const [autoFetch, setAutoFetch] = useState(true);
  const [fetchTime, setFetchTime] = useState('09:00');

  useEffect(() => {
    if (!open) return;
    let alive = true;
    setLoading(true);
    setToken('');
    setClearToken(false);
    api('GET', '/api/settings')
      .then((res) => {
        if (!alive) return;
        const gh = res?.github || {};
        setHasToken(Boolean(gh.has_token));
        setAutoFetch(gh.auto_fetch !== false);
        setFetchTime(gh.fetch_time || '09:00');
      })
      .catch((e) => {
        if (alive) message.error(e.message || '读取 GitHub 设置失败');
      })
      .finally(() => {
        if (alive) setLoading(false);
      });
    return () => { alive = false; };
  }, [open]);

  const handleSave = async () => {
    setSaving(true);
    try {
      const github = {
        auto_fetch: autoFetch,
        fetch_time: fetchTime || '09:00',
      };
      if (clearToken) {
        github.token = null;
      } else if (token.trim()) {
        github.token = token.trim();
      }
      await api('POST', '/api/settings', { github });
      const nextHasToken = clearToken ? false : (token.trim() ? true : hasToken);
      setHasToken(nextHasToken);
      setToken('');
      setClearToken(false);
      onChanged?.({ has_token: nextHasToken, auto_fetch: autoFetch, fetch_time: fetchTime });
      message.success('GitHub 授权与快照设置已保存');
      onClose?.();
    } catch (e) {
      message.error(e.message || '保存失败');
    } finally {
      setSaving(false);
    }
  };

  return (
    <Drawer
      open={open}
      onClose={onClose}
      width={Math.min(600, typeof window !== 'undefined' ? window.innerWidth - 36 : 600)}
      title="GitHub 授权与每日快照"
      styles={{ body: { padding: '14px 18px' } }}
      footer={(
        <div style={{ display: 'flex', justifyContent: 'flex-end' }}>
          <Space>
            <Button onClick={onClose}>关闭</Button>
            <Button type="primary" loading={saving} disabled={loading} onClick={handleSave}>
              保存设置
            </Button>
          </Space>
        </div>
      )}
    >
      {loading ? (
        <div style={{ padding: '48px 0', textAlign: 'center' }}><Spin /></div>
      ) : (
        <GithubSettingsPanel
          hasToken={hasToken}
          token={token}
          onTokenChange={(v) => { setToken(v); setClearToken(false); }}
          onTokenClear={() => { setToken(''); setClearToken(true); setHasToken(false); }}
          onAuthorized={() => {
            setHasToken(true);
            setToken('');
            setClearToken(false);
            onChanged?.({ has_token: true });
          }}
          autoFetch={autoFetch}
          setAutoFetch={setAutoFetch}
          fetchTime={fetchTime}
          setFetchTime={setFetchTime}
        />
      )}
    </Drawer>
  );
}
