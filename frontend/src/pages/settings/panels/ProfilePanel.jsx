import React from 'react';
import { Button, Input } from 'antd';
import { DeleteOutlined, UploadOutlined, UserOutlined } from '@ant-design/icons';
import { Field, PanelHead, SettingRow, SettingRows } from '../fields.jsx';

export default function ProfilePanel({ name, setName, avatarUrl, avatarBusy, avatarInputRef, startAvatarPick, onPickAvatar, removeAvatar }) {
  return (
    <div className="set-panel card">
      <PanelHead icon={<UserOutlined />} color="ico-blue" title="个人资料" desc="头像与用户名，只保存在本机" />
      {/* 头像块控件本身占整行且很高，属于 Field 允许保留的块级编辑器 */}
      <div className="set-grid set-grid-stack">
        <Field label="头像" hint="仅保存在本机，展示于侧栏与登录卡片" wide>
          <div className="profile-avatar-row">
            <div className={`profile-avatar${avatarUrl ? ' has-img' : ''}`}>
              {avatarUrl ? (
                <img src={avatarUrl} alt="头像" />
              ) : (
                <span>{(name || '本')[0].toUpperCase()}</span>
              )}
            </div>
            <div className="profile-avatar-actions">
              <Button
                icon={<UploadOutlined />}
                loading={avatarBusy}
                onClick={startAvatarPick}
              >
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
          <div className="sf-note">
            支持 PNG / JPEG / WebP，最大 20MB；超限会提示且不会上传，过大图片自动转 WebP
          </div>
        </Field>
      </div>

      <SettingRows>
        <SettingRow label="用户名" hint="显示在首页问候语与侧边栏">
          <Input placeholder="请输入用户名" value={name} onChange={(e) => setName(e.target.value)} maxLength={30} allowClear />
        </SettingRow>
      </SettingRows>
    </div>
  );
}
