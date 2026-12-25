/* 保险库左栏条目：紧凑分组列表，支持收藏星标、2FA 徽标、弱口令提示与悬停快捷复制密码。 */
import React from 'react';
import { Button, Tooltip } from 'antd';
import {
  CopyOutlined, FileTextOutlined, SafetyOutlined, StarFilled, WarningFilled,
} from '@ant-design/icons';
import { avatarTone, entryInitial, shortUrl } from './view.js';

export default function PasswordRailItem({ item, active, onSelect, onEdit, onQuickCopyPassword }) {
  const sub = item.username || shortUrl(item.url) || '未填写账号';
  const isWeak = item.strength === 'weak';

  return (
    <div
      role="button"
      tabIndex={0}
      className={`pw-item${active ? ' active' : ''}`}
      aria-current={active ? 'true' : undefined}
      onClick={() => onSelect(item)}
      onDoubleClick={() => onEdit(item)}
      onKeyDown={(e) => {
        if (e.target !== e.currentTarget) return;
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          onSelect(item);
        }
      }}
    >
      <span className={`pw-ava tone-${avatarTone(item)}`}>{entryInitial(item)}</span>
      <span className="pw-item-main">
        <span className="pw-item-title-row">
          <span className="pw-item-title">{item.title || '未命名'}</span>
          {item.favorite && <StarFilled className="pw-item-star" title="已收藏" />}
          {item.has_totp && (
            <span className="pw-item-2fa" title="已配置两步验证">2FA</span>
          )}
        </span>
        <span className="pw-item-sub">{sub}</span>
      </span>
      <span className="pw-item-trail">
        <span className="pw-item-marks">
          {isWeak && (
            <Tooltip title="密码较弱，建议尽快更换">
              <WarningFilled className="pw-item-weak" />
            </Tooltip>
          )}
          {item.has_notes && (
            <FileTextOutlined className="pw-item-mark" title="含加密备注" />
          )}
          {item.field_count > 0 && (
            <SafetyOutlined className="pw-item-mark" title={`含 ${item.field_count} 个自定义字段`} />
          )}
        </span>
        <span className="pw-item-quick" onClick={(e) => e.stopPropagation()}>
          <Tooltip title="快捷复制密码">
            <Button
              size="small"
              type="text"
              className="pw-item-copy-btn"
              icon={<CopyOutlined />}
              disabled={item.has_password === false}
              onClick={() => onQuickCopyPassword?.(item)}
              aria-label={`复制 ${item.title} 的密码`}
            />
          </Tooltip>
        </span>
      </span>
    </div>
  );
}
