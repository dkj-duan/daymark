import React from 'react';
import { Button, Input } from 'antd';
import { LockOutlined } from '@ant-design/icons';
import { PanelHead, SettingRow, SettingRows } from '../fields.jsx';

export default function SecurityPanel({ uiPasswordSet, uiPass, setUiPass, clearPassword }) {
  return (
    <div className="set-panel card">
      <PanelHead icon={<LockOutlined />} color="ico-red" title="安全" desc="访问密码与会话" />
      <SettingRows>
        <SettingRow label="访问密码">
          <Input.Password
            placeholder={uiPasswordSet ? '留空则保持原密码' : '请输入访问密码'}
            value={uiPass}
            onChange={(e) => setUiPass(e.target.value)}
          />
          {uiPasswordSet && <Button size="small" danger onClick={clearPassword}>清除密码</Button>}
        </SettingRow>
      </SettingRows>
    </div>
  );
}
