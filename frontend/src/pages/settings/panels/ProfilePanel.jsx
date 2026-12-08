import React, { useState } from 'react';
import { Button, Input } from 'antd';
import { DeleteOutlined, UploadOutlined, UserOutlined } from '@ant-design/icons';
import { PanelHead, SettingTile, SettingsSection } from '../fields.jsx';

export default function ProfilePanel({ name, setName, avatarUrl, avatarBusy, avatarInputRef, startAvatarPick, onPickAvatar, removeAvatar }) {
  const [editingName, setEditingName] = useState(false);
  const [editingAvatar, setEditingAvatar] = useState(false);
  return (
    <div className="set-panel card">
      <PanelHead icon={<UserOutlined />} color="ico-blue" title="个人资料" desc="头像与用户名，只保存在本机" />
      <SettingsSection title="本机身份" description="头像和名称用于应用内识别，不会上传到云端">
        <SettingTile label="头像" description="展示在侧栏与登录卡片" wide>
          <div className="profile-avatar-row">
            <div className={`profile-avatar${avatarUrl ? ' has-img' : ''}`}>
              {avatarUrl ? (
                <img src={avatarUrl} alt="头像" />
              ) : (
                <span>{(name || '本')[0].toUpperCase()}</span>
              )}
            </div>
            {editingAvatar ? (
              <div className="profile-avatar-actions">
                <Button icon={<UploadOutlined />} loading={avatarBusy} onClick={startAvatarPick}>
                  上传头像
                </Button>
                {avatarUrl && (
                  <Button danger icon={<DeleteOutlined />} loading={avatarBusy} onClick={removeAvatar}>
                    移除
                  </Button>
                )}
                <Button size="small" type="text" onClick={() => setEditingAvatar(false)}>完成</Button>
              </div>
            ) : (
              <div className="profile-avatar-summary">
                <b>{name || '本地用户'}</b>
                <span>{avatarUrl ? '已设置头像' : '使用用户名首字作为头像'}</span>
                <Button size="small" onClick={() => setEditingAvatar(true)}>编辑头像</Button>
              </div>
            )}
            <input
              ref={avatarInputRef}
              type="file"
              accept="image/png,image/jpeg,image/webp,image/gif"
              style={{ display: 'none' }}
              onChange={onPickAvatar}
            />
          </div>
          <div className="sf-note">支持 PNG / JPEG / WebP，最大 20MB；过大图片自动转 WebP</div>
        </SettingTile>
        <SettingTile label="用户名" description="作为没有头像时的图标文字">
          {editingName ? (
            <div className="profile-name-editor">
              <Input autoFocus placeholder="请输入用户名" value={name}
                onChange={(e) => setName(e.target.value)} maxLength={30} allowClear />
              <Button size="small" onClick={() => setEditingName(false)}>完成</Button>
            </div>
          ) : (
            <div className="profile-name-summary">
              <span>{name || '未设置'}</span>
              <Button size="small" onClick={() => setEditingName(true)}>编辑</Button>
            </div>
          )}
        </SettingTile>
      </SettingsSection>
    </div>
  );
}
