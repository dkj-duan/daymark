import React from 'react';
import { Button, Input } from 'antd';
import { LockOutlined } from '@ant-design/icons';
import { Field, GroupHead, PanelHead } from '../fields.jsx';

export default function SecurityPanel({ uiPasswordSet, uiPass, setUiPass, clearPassword }) {
  return (
    <div className="set-panel card">
      <PanelHead icon={<LockOutlined />} color="ico-red" title="安全" desc="访问密码与会话" />
      <div className="set-grid">
        <GroupHead title="访问密码" desc="PBKDF2 校验 + Cookie 会话；重启服务后需重新登录" />
        <div className="set-field wide">
          <div className="sf-control">
            <Input.Password
              style={{ width: 260, maxWidth: '100%' }}
              placeholder={uiPasswordSet ? '已设置，输入新密码修改' : '未设置'}
              value={uiPass}
              onChange={(e) => setUiPass(e.target.value)}
            />
            {uiPasswordSet && <Button danger onClick={clearPassword}>清除密码</Button>}
          </div>
          <div className="sf-note">
            所有记录与设置只保存在本机，不会上传云端；但邮箱授权码与 API Key 在本地 SQLite 中是明文，请勿把数据目录提交到公开仓库。
          </div>
        </div>
      </div>
    </div>
  );
}
