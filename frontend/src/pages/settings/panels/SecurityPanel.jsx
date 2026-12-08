import React, { useState } from 'react';
import { Button, Input } from 'antd';
import { LockOutlined } from '@ant-design/icons';
import { PanelHead, SettingTile, SettingsSection } from '../fields.jsx';

export default function SecurityPanel({ uiPasswordSet, uiPass, setUiPass, clearPassword }) {
  const [editing, setEditing] = useState(false);
  return (
    <div className="set-panel card">
      <PanelHead icon={<LockOutlined />} color="ico-red" title="安全" desc="访问密码与会话" />
      <SettingsSection title="本地访问保护" description="访问密码仅在本机验证，密码不会回显">
        <SettingTile label="访问密码" description={uiPasswordSet ? '已设置访问密码' : '未设置访问密码'}>
          {editing ? (
            <div className="llm-inline">
              <Input.Password className="llm-inline-main"
                placeholder={uiPasswordSet ? '留空则保持原密码' : '请输入访问密码'}
                value={uiPass} onChange={(e) => setUiPass(e.target.value)} />
              {uiPasswordSet && <Button size="small" danger onClick={clearPassword}>清除密码</Button>}
              <Button size="small" onClick={() => setEditing(false)}>完成</Button>
            </div>
          ) : (
            <div className="settings-value-summary">
              <span>{uiPasswordSet ? '已设置 · 密码不会显示' : '未设置访问密码'}</span>
              <Button size="small" onClick={() => setEditing(true)}>
                {uiPasswordSet ? '修改密码' : '设置密码'}
              </Button>
            </div>
          )}
        </SettingTile>
      </SettingsSection>
    </div>
  );
}
