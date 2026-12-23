import React from 'react';
import { Button, Input } from 'antd';
import { DeleteOutlined, UploadOutlined, UserOutlined } from '@ant-design/icons';
import { PanelHead, SettingTile, SettingsSection } from '../fields.jsx';

export default function ProfilePanel({ name, setName, avatarUrl, avatarBusy, avatarInputRef, startAvatarPick, onPickAvatar, removeAvatar }) {
  return (
    <div className="set-panel card">
      <PanelHead icon={<UserOutlined />} color="ico-blue" title="个人资料" desc="头像与用户名，只保存在本机" />
      <SettingsSection title="本机身份" description="头像和名称用于应用内识别，不会上传到云端">
        <SettingTile label="头像" description="支持 PNG / JPEG / WebP，最大 20MB">
          <div className="profile-avatar-row">
            <div className={`profile-avatar${avatarUrl ? ' has-img' : ''}`}>
              {avatarUrl ? (
                <img src={avatarUrl} alt="头像" />
              ) : (
                <span>{(name || '本')[0].toUpperCase()}</span>
              )}
            </div>
            <div className="profile-avatar-actions">
              <Button icon={<UploadOutlined />} loading={avatarBusy} onClick={startAvatarPick}>
                上传头像
              </Button>
              {avatarUrl && (
                <Button danger icon={<DeleteOutlined />} loading={avatarBusy} onClick={removeAvatar}>
                  移除
                </Button>
              )}
            </div>
            <input
              ref={avatarInputRef}
              type="file"
              accept="image/png,image/jpeg,image/webp,image/gif"
              style={{ display: 'none' }}
              onChange={onPickAvatar}
            />
          </div>
        </SettingTile>
        <SettingTile label="用户名" description="没有头像时展示首字图标">
          <Input
            placeholder="请输入用户名"
            value={name}
            onChange={(e) => setName(e.target.value)}
            maxLength={30}
            allowClear
          />
        </SettingTile>
      </SettingsSection>
    </div>
  );
}
