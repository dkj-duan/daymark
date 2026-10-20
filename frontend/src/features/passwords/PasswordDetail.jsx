/* 保险库右侧详情：账号 / 密码 / 网址 / 备注 + 编辑删除。
   密码仍只走 reveal（20 秒自动隐藏）；备注由页面按需 GET 整条后只保留文本。 */
import React from 'react';
import { Button, Tag, Tooltip } from 'antd';
import {
  CopyOutlined, DeleteOutlined, EditOutlined, EyeInvisibleOutlined, EyeOutlined,
  FileTextOutlined, KeyOutlined, LinkOutlined, PlusOutlined, UserOutlined,
} from '@ant-design/icons';
import { fmtTime } from '../../lib/util.js';
import { avatarTone, entryInitial, safeUrl, shortUrl } from './view.js';

function Field({ icon, label, children, acts }) {
  return (
    <div className="pw-field">
      <span className="pw-field-ico">{icon}</span>
      <span className="pw-field-label">{label}</span>
      <div className="pw-field-main">{children}</div>
      <span className="pw-field-acts">{acts}</span>
    </div>
  );
}

export default function PasswordDetail({
  item, secret, notes, notesBusy, filtered,
  onCopyUser, onCopyUrl, onCopyPassword, onToggleReveal,
  onLoadNotes, onHideNotes, onEdit, onDelete, onCreate, onClearFilters,
}) {
  if (!item) {
    return (
      <section className="pw-detail">
        <div className="pw-det-empty">
          <span className="pw-det-empty-ico"><KeyOutlined /></span>
          <h3>{filtered ? '没有匹配的条目' : '选择一条密码'}</h3>
          <p>
            {filtered
              ? '换个关键词，或清空标签筛选再找找。'
              : '左侧点选条目查看账号、密码与备注；也可以直接新建一条。'}
          </p>
          {filtered ? (
            <Button onClick={onClearFilters}>清空筛选</Button>
          ) : (
            <Button type="primary" icon={<PlusOutlined />} onClick={onCreate}>新建密码</Button>
          )}
        </div>
      </section>
    );
  }

  const revealed = typeof secret === 'string';
  const hasPassword = item.has_password !== false;
  const notesOpen = typeof notes === 'string';
  const url = safeUrl(item.url);

  return (
    <section className="pw-detail">
      <div className="pw-det">
        <div className="pw-det-head">
          <span className={`pw-ava lg tone-${avatarTone(item)}`}>{entryInitial(item)}</span>
          <div className="pw-det-title">
            <h2>{item.title || '未命名'}</h2>
            <div className="pw-det-meta">
              {(item.tags || []).map((t) => <Tag key={t} className="pw-tag">{t}</Tag>)}
              <span>更新于 {fmtTime(item.updated_at)}</span>
            </div>
          </div>
          <div className="pw-det-acts">
            <Button size="small" icon={<EditOutlined />} onClick={() => onEdit(item)}>编辑</Button>
            <Button size="small" danger icon={<DeleteOutlined />} onClick={() => onDelete(item)}>删除</Button>
          </div>
        </div>

        <div className="pw-fields">
          <Field icon={<UserOutlined />} label="账号"
            acts={(
              <Tooltip title="复制账号">
                <Button size="small" type="text" icon={<CopyOutlined />}
                  disabled={!item.username} onClick={() => onCopyUser(item)} />
              </Tooltip>
            )}>
            <span className={item.username ? '' : 'pw-field-muted'}>{item.username || '未填写'}</span>
          </Field>

          <Field icon={<KeyOutlined />} label="密码"
            acts={(
              <>
                <Tooltip title={revealed ? '隐藏密码' : '显示密码（20 秒后自动隐藏）'}>
                  <Button size="small" type="text" disabled={!hasPassword}
                    icon={revealed ? <EyeInvisibleOutlined /> : <EyeOutlined />}
                    onClick={() => onToggleReveal(item)} />
                </Tooltip>
                <Tooltip title="复制密码">
                  <Button size="small" type="text" icon={<CopyOutlined />}
                    disabled={!hasPassword} onClick={() => onCopyPassword(item)} />
                </Tooltip>
              </>
            )}>
            {revealed ? (
              <>
                <span className="pw-secret-val on">{secret || '（空）'}</span>
                <span className="pw-secret-tip">20 秒后自动隐藏</span>
              </>
            ) : (
              <span className={`pw-secret-val${hasPassword ? '' : ' muted'}`}>
                {hasPassword ? '••••••••' : '未设置'}
              </span>
            )}
          </Field>

          <Field icon={<LinkOutlined />} label="网址"
            acts={(
              <Tooltip title="复制网址">
                <Button size="small" type="text" icon={<CopyOutlined />}
                  disabled={!item.url} onClick={() => onCopyUrl(item)} />
              </Tooltip>
            )}>
            {url ? (
              <a className="pw-url" href={url} target="_blank" rel="noreferrer">{shortUrl(item.url)}</a>
            ) : (
              <span className={item.url ? '' : 'pw-field-muted'}>{item.url || '未填写'}</span>
            )}
          </Field>

          {item.has_notes ? (
            <Field icon={<FileTextOutlined />} label="备注"
              acts={notesOpen ? (
                <Button size="small" type="text" onClick={onHideNotes}>收起</Button>
              ) : (
                <Button size="small" type="text" loading={notesBusy}
                  onClick={() => onLoadNotes(item)}>查看</Button>
              )}>
              {notesOpen ? (
                <div className="pw-notes">{notes || '无备注'}</div>
              ) : (
                <span className="pw-field-muted">备注已加密，按需查看</span>
              )}
            </Field>
          ) : null}
        </div>

        <div className="pw-det-foot">
          密码只在显示时读取，20 秒后自动隐藏；离开本页会立即锁定。
        </div>
      </div>
    </section>
  );
}
