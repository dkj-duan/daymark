import React from 'react';
import { Button, Input, Popconfirm } from 'antd';
import { LockOutlined } from '@ant-design/icons';
import { PanelHead, SettingTile, SettingsSection } from '../fields.jsx';

export default function SecurityPanel({ uiPasswordSet, uiPass, setUiPass, clearPassword }) {
  return (
    <div className="set-panel card">
      <PanelHead icon={<LockOutlined />} color="ico-red" title="安全" desc="访问密码与会话" />
      <SettingsSection title="本地访问保护" description="访问密码仅在本机验证，密码不会回显">
        <SettingTile
          label="访问密码"
          description={uiPasswordSet ? '已启用；留空保持原密码' : '输入后点击「保存设置」启用'}
        >
          <div className="llm-inline">
            <Input.Password
              className="llm-inline-main"
              placeholder={uiPasswordSet ? '输入新密码以替换原密码' : '请输入访问密码'}
              value={uiPass}
              onChange={(e) => setUiPass(e.target.value)}
            />
            {uiPasswordSet && (
              <Popconfirm
                title="清除访问密码？"
                description="清除后打开应用将不再要求输入密码。"
                okText="清除"
                cancelText="取消"
                okButtonProps={{ danger: true }}
                onConfirm={clearPassword}
              >
                <Button danger>清除密码</Button>
              </Popconfirm>
            )}
          </div>
        </SettingTile>
      </SettingsSection>
    </div>
  );
}
