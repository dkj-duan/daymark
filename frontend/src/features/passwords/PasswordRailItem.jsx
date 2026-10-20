/* 保险库左栏条目：紧凑列表，单击选中、双击编辑；操作都在右侧详情里。 */
import React from 'react';
import { FileTextOutlined, RightOutlined } from '@ant-design/icons';
import { avatarTone, entryInitial, shortUrl } from './view.js';

export default function PasswordRailItem({ item, active, onSelect, onEdit }) {
  const sub = item.username || shortUrl(item.url) || '未填写账号';
  return (
    <button
      type="button"
      className={`pw-item${active ? ' active' : ''}`}
      aria-current={active ? 'true' : undefined}
      title="单击查看 · 双击编辑"
      onClick={() => onSelect(item)}
      onDoubleClick={() => onEdit(item)}
    >
      <span className={`pw-ava tone-${avatarTone(item)}`}>{entryInitial(item)}</span>
      <span className="pw-item-main">
        <span className="pw-item-title">{item.title || '未命名'}</span>
        <span className="pw-item-sub">{sub}</span>
      </span>
      {item.has_notes ? (
        <FileTextOutlined className="pw-item-mark" role="img" aria-label="有备注" />
      ) : null}
      <RightOutlined className="pw-item-arrow" />
    </button>
  );
}
