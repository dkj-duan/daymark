/* 密码条目行：标题 / 账号 / 网址 / 标签 / 可选明文；右侧复制、查看与更多操作。
   明文只在父级定时揭示（20 秒）后传入，密码本身不随列表 API 下发。 */
import React from 'react';
import { Button, Dropdown, Tag, Tooltip } from 'antd';
import {
  CopyOutlined, DeleteOutlined, EditOutlined, EyeInvisibleOutlined, EyeOutlined,
  KeyOutlined, LinkOutlined, MoreOutlined, UserOutlined,
} from '@ant-design/icons';
import { fmtTime } from '../../lib/util.js';

const shortUrl = (url) => String(url || '').replace(/^https?:\/\//, '').replace(/\/$/, '');
const safeUrl = (url) => (/^https?:\/\//i.test(String(url || '')) ? url : '');

export default function PasswordRow({
  item, secret, onCopyUser, onCopyPassword, onToggleReveal, onEdit, onDelete,
}) {
  const revealed = typeof secret === 'string';
  const menu = {
    items: [
      ...(safeUrl(item.url) ? [{ key: 'open', label: '打开网址', icon: <LinkOutlined /> }] : []),
      { key: 'edit', label: '编辑', icon: <EditOutlined /> },
      { type: 'divider' },
      { key: 'delete', label: '删除', danger: true, icon: <DeleteOutlined /> },
    ],
    onClick: ({ key, domEvent }) => {
      domEvent.stopPropagation();
      if (key === 'open') window.open(safeUrl(item.url), '_blank', 'noopener');
      else if (key === 'edit') onEdit(item);
      else if (key === 'delete') onDelete(item);
    },
  };

  return (
    <div className={`pw-row${revealed ? ' revealed' : ''}`}>
      <span className="pw-ico"><KeyOutlined /></span>
      <div className="pw-main" role="button" tabIndex={0}
        onClick={() => onEdit(item)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            onEdit(item);
          }
        }}>
        <div className="pw-title">{item.title}</div>
        <div className="pw-sub">
          {item.username ? (
            <span className="pw-sub-item" title={item.username}>
              <UserOutlined /> {item.username}
            </span>
          ) : null}
          {item.url ? (
            <span className="pw-sub-item" title={item.url}>
              <LinkOutlined /> {shortUrl(item.url)}
            </span>
          ) : null}
          <span className="pw-updated">{fmtTime(item.updated_at)}</span>
        </div>
        {revealed ? (
          <div className="pw-secret" onClick={(e) => e.stopPropagation()}
            onKeyDown={(e) => e.stopPropagation()} role="textbox" tabIndex={0}>
            <span>{secret || '（空）'}</span>
            <button type="button" className="pw-secret-hide" onClick={() => onToggleReveal(item)}>
              隐藏
            </button>
          </div>
        ) : null}
        {(item.tags || []).length ? (
          <div className="pw-tags">
            {item.tags.slice(0, 4).map((t) => <Tag key={t} className="pw-tag">{t}</Tag>)}
          </div>
        ) : null}
      </div>

      <div className="pw-acts">
        <Tooltip title={item.username ? '复制账号' : '没有账号'}>
          <Button size="small" type="text" icon={<CopyOutlined />}
            disabled={!item.username} onClick={() => onCopyUser(item)} />
        </Tooltip>
        <Tooltip title="复制密码">
          <Button size="small" type="text" icon={<KeyOutlined />}
            onClick={() => onCopyPassword(item)} />
        </Tooltip>
        <Tooltip title={revealed ? '隐藏密码' : '查看密码（20 秒后自动隐藏）'}>
          <Button size="small" type="text"
            icon={revealed ? <EyeInvisibleOutlined /> : <EyeOutlined />}
            onClick={() => onToggleReveal(item)} />
        </Tooltip>
        <Dropdown menu={menu} trigger={['click']}>
          <Button size="small" type="text" icon={<MoreOutlined />} title="更多操作" />
        </Dropdown>
      </div>
    </div>
  );
}
