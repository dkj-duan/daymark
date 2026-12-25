/* 保险库右侧详情：卡片化信息分组 + 快捷复制条 + 实时 TOTP 动态码 + 自定义字段 + 安全底栏。 */
import React, { useEffect, useState } from 'react';
import { Button, Tag, Tooltip } from 'antd';
import {
  CopyOutlined, DeleteOutlined, EditOutlined, ExportOutlined,
  EyeInvisibleOutlined, EyeOutlined, FileTextOutlined, KeyOutlined,
  LinkOutlined, LockOutlined, PlusOutlined, SafetyCertificateOutlined,
  SafetyOutlined, StarFilled, StarOutlined, UserOutlined,
} from '@ant-design/icons';
import { fmtTime } from '../../lib/util.js';
import { avatarTone, entryInitial, safeUrl, shortUrl } from './view.js';
import { STRENGTH_META } from './passwordGen.js';
import { ColoredSecret } from './PasswordGeneratorModal.jsx';

function FieldRow({ icon, label, children, acts }) {
  return (
    <div className="pw-field">
      <span className="pw-field-ico">{icon}</span>
      <span className="pw-field-label">{label}</span>
      <div className="pw-field-main">{children}</div>
      <span className="pw-field-acts">{acts}</span>
    </div>
  );
}

function formatOtp(code) {
  const s = String(code || '');
  if (s.length === 6) return `${s.slice(0, 3)} ${s.slice(3)}`;
  if (s.length === 8) return `${s.slice(0, 4)} ${s.slice(4)}`;
  return s;
}

export default function PasswordDetail({
  item, secret, secretLeft, totp, extras, extrasBusy, filtered, clipLeft,
  onCopyUser, onCopyUrl, onCopyPassword, onCopySecret, onCopyPlain,
  onToggleReveal, onToggleFavorite, onLoadNotes, onHideNotes,
  onTagClick, onEdit, onDelete, onCreate, onClearFilters,
  onClearClipboardNow, onCancelClipboardClear,
}) {
  const [shownFields, setShownFields] = useState(() => new Set());

  useEffect(() => {
    setShownFields(new Set());
  }, [item?.id, extras]);

  if (!item) {
    return (
      <section className="pw-detail">
        <div className="pw-det-empty">
          <span className="pw-det-empty-ico"><KeyOutlined /></span>
          <h3>{filtered ? '没有匹配的条目' : '选择一条密码'}</h3>
          <p>
            {filtered
              ? '换个关键词，或清空标签与收藏筛选再找找。'
              : '左侧点选条目查看账号、密码、两步验证码与扩展字段；也可以直接新建一条。'}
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
  const extrasOpen = extras && extras.id === item.id;
  const url = safeUrl(item.url);
  const strengthInfo = STRENGTH_META[item.strength] || null;
  const hasEncryptedExtras = item.has_notes || (item.field_count || 0) > 0;

  const toggleFieldSecret = (idx) => {
    setShownFields((prev) => {
      const next = new Set(prev);
      if (next.has(idx)) next.delete(idx); else next.add(idx);
      return next;
    });
  };

  return (
    <section className="pw-detail">
      <div className="pw-det">
        {/* 头部 Hero：图标 + 标题 + 收藏 + 标签 + 强度 + 操作 */}
        <div className="pw-det-head">
          <span className={`pw-ava lg tone-${avatarTone(item)}`}>{entryInitial(item)}</span>
          <div className="pw-det-title">
            <div className="pw-det-title-row">
              <h2>{item.title || '未命名'}</h2>
              <Tooltip title={item.favorite ? '取消收藏' : '设为常用收藏'}>
                <Button
                  size="small"
                  type="text"
                  className={`pw-star-btn${item.favorite ? ' on' : ''}`}
                  icon={item.favorite ? <StarFilled /> : <StarOutlined />}
                  onClick={() => onToggleFavorite?.(item)}
                  aria-label={item.favorite ? '取消收藏' : '收藏'}
                />
              </Tooltip>
            </div>
            <div className="pw-det-meta">
              {(item.tags || []).map((t) => (
                <Tag
                  key={t}
                  className="pw-tag is-clickable"
                  onClick={() => onTagClick?.(t)}
                  title={`按标签「${t}」筛选`}
                >
                  {t}
                </Tag>
              ))}
              {strengthInfo && (
                <span className={`pw-str-pill is-${strengthInfo.cls}`}>
                  密码{strengthInfo.label}
                </span>
              )}
              <span>更新于 {fmtTime(item.updated_at)}</span>
            </div>
          </div>
          <div className="pw-det-acts">
            <Button size="small" icon={<EditOutlined />} onClick={() => onEdit(item)}>编辑</Button>
            <Button size="small" danger icon={<DeleteOutlined />} onClick={() => onDelete(item)}>删除</Button>
          </div>
        </div>

        {/* 一键快捷操作栏 */}
        <div className="pw-quick-bar">
          <Button
            type="primary"
            size="small"
            icon={<CopyOutlined />}
            disabled={!hasPassword}
            onClick={() => onCopyPassword(item)}
          >
            复制密码
          </Button>
          <Button
            size="small"
            icon={<UserOutlined />}
            disabled={!item.username}
            onClick={() => onCopyUser(item)}
          >
            复制账号
          </Button>
          {item.has_totp && totp?.code && (
            <Button
              size="small"
              icon={<SafetyOutlined />}
              onClick={() => onCopySecret?.('两步验证码', totp.code)}
            >
              复制动态码
            </Button>
          )}
          {url && (
            <Button
              size="small"
              icon={<ExportOutlined />}
              href={url}
              target="_blank"
              rel="noreferrer"
            >
              打开网站
            </Button>
          )}
        </div>

        {/* 核心登录凭证卡片 */}
        <div className="pw-card-group">
          <div className="pw-card-title">登录凭证</div>
          <div className="pw-fields">
            <FieldRow
              icon={<UserOutlined />}
              label="账号"
              acts={(
                <Tooltip title="复制账号">
                  <Button size="small" type="text" icon={<CopyOutlined />}
                    disabled={!item.username} onClick={() => onCopyUser(item)} />
                </Tooltip>
              )}
            >
              <span className={item.username ? 'pw-val-mono' : 'pw-field-muted'}>
                {item.username || '未填写'}
              </span>
            </FieldRow>

            <FieldRow
              icon={<KeyOutlined />}
              label="密码"
              acts={(
                <>
                  <Tooltip title={revealed ? '隐藏密码' : '显示密码（20 秒后自动隐藏）'}>
                    <Button size="small" type="text" disabled={!hasPassword}
                      icon={revealed ? <EyeInvisibleOutlined /> : <EyeOutlined />}
                      onClick={() => onToggleReveal(item)} />
                  </Tooltip>
                  <Tooltip title="复制密码（30 秒后自动清空剪贴板）">
                    <Button size="small" type="text" icon={<CopyOutlined />}
                      disabled={!hasPassword} onClick={() => onCopyPassword(item)} />
                  </Tooltip>
                </>
              )}
            >
              {revealed ? (
                <div className="pw-secret-wrap">
                  <span className="pw-secret-val on">
                    {secret ? <ColoredSecret value={secret} /> : '（空）'}
                  </span>
                  {secretLeft > 0 && (
                    <span className="pw-secret-countdown">{secretLeft}s 后隐藏</span>
                  )}
                </div>
              ) : (
                <span className={`pw-secret-val${hasPassword ? '' : ' muted'}`}>
                  {hasPassword ? '••••••••••••' : '未设置'}
                </span>
              )}
            </FieldRow>

            <FieldRow
              icon={<LinkOutlined />}
              label="网址"
              acts={(
                <>
                  {url && (
                    <Tooltip title="浏览器打开">
                      <Button size="small" type="text" icon={<ExportOutlined />}
                        href={url} target="_blank" rel="noreferrer" />
                    </Tooltip>
                  )}
                  <Tooltip title="复制网址">
                    <Button size="small" type="text" icon={<CopyOutlined />}
                      disabled={!item.url} onClick={() => onCopyUrl(item)} />
                  </Tooltip>
                </>
              )}
            >
              {url ? (
                <a className="pw-url" href={url} target="_blank" rel="noreferrer">{shortUrl(item.url)}</a>
              ) : (
                <span className={item.url ? '' : 'pw-field-muted'}>{item.url || '未填写'}</span>
              )}
            </FieldRow>
          </div>
        </div>

        {/* 实时两步验证码（TOTP 2FA）卡片 */}
        {item.has_totp && (
          <div className="pw-card-group pw-totp-card">
            <div className="pw-card-title">
              <span><SafetyOutlined /> 两步验证（TOTP 2FA）</span>
              {totp?.remaining != null && (
                <span className={`pw-totp-rem${totp.remaining <= 5 ? ' urgent' : ''}`}>
                  剩余 {totp.remaining} 秒
                </span>
              )}
            </div>
            <div
              className="pw-totp-body"
              role="button"
              tabIndex={0}
              title="点击复制动态验证码"
              onClick={() => totp?.code && onCopySecret?.('两步验证码', totp.code)}
              onKeyDown={(e) => {
                if ((e.key === 'Enter' || e.key === ' ') && totp?.code) {
                  e.preventDefault();
                  onCopySecret?.('两步验证码', totp.code);
                }
              }}
            >
              <span className="pw-totp-code">{totp?.code ? formatOtp(totp.code) : '--- ---'}</span>
              <div className="pw-totp-bar">
                <i
                  className={totp?.remaining <= 5 ? 'urgent' : ''}
                  style={{ width: `${totp?.period ? Math.round((totp.remaining / totp.period) * 100) : 0}%` }}
                />
              </div>
              <Tooltip title="复制动态验证码">
                <Button
                  size="small"
                  type="text"
                  icon={<CopyOutlined />}
                  disabled={!totp?.code}
                  onClick={(e) => { e.stopPropagation(); onCopySecret?.('两步验证码', totp.code); }}
                />
              </Tooltip>
            </div>
          </div>
        )}

        {/* 自定义扩展字段与加密备注 */}
        {hasEncryptedExtras && (
          <div className="pw-card-group">
            <div className="pw-card-title">
              <span>
                <FileTextOutlined /> 加密附加信息
                {item.field_count > 0 ? ` · ${item.field_count} 个字段` : ''}
                {item.has_notes ? ' · 含备注' : ''}
              </span>
              {extrasOpen ? (
                <Button size="small" type="link" onClick={onHideNotes}>收起</Button>
              ) : (
                <Button size="small" type="link" loading={extrasBusy} onClick={() => onLoadNotes(item)}>
                  解密查看
                </Button>
              )}
            </div>

            {!extrasOpen ? (
              <div className="pw-extras-locked">
                <LockOutlined />
                <span>附加字段与备注已加密存储，按需点击右上角「解密查看」</span>
              </div>
            ) : (
              <div className="pw-fields">
                {(extras.fields || []).map((f, idx) => {
                  const isHidden = f.secret && !shownFields.has(idx);
                  return (
                    <FieldRow
                      key={idx}
                      icon={<SafetyCertificateOutlined />}
                      label={f.label || '字段'}
                      acts={(
                        <>
                          {f.secret && (
                            <Tooltip title={isHidden ? '显示内容' : '隐藏内容'}>
                              <Button
                                size="small"
                                type="text"
                                icon={isHidden ? <EyeOutlined /> : <EyeInvisibleOutlined />}
                                onClick={() => toggleFieldSecret(idx)}
                              />
                            </Tooltip>
                          )}
                          <Tooltip title={`复制${f.label || '字段'}`}>
                            <Button
                              size="small"
                              type="text"
                              icon={<CopyOutlined />}
                              disabled={!f.value}
                              onClick={() => (f.secret
                                ? onCopySecret?.(f.label || '字段', f.value)
                                : onCopyPlain?.(f.label || '字段', f.value))}
                            />
                          </Tooltip>
                        </>
                      )}
                    >
                      {isHidden ? (
                        <span className="pw-secret-val">••••••••</span>
                      ) : (
                        <span className={f.secret ? 'pw-secret-val on' : 'pw-val-mono'}>{f.value || '—'}</span>
                      )}
                    </FieldRow>
                  );
                })}
                {item.has_notes && (
                  <FieldRow
                    icon={<FileTextOutlined />}
                    label="备注"
                    acts={(
                      <Tooltip title="复制备注">
                        <Button
                          size="small"
                          type="text"
                          icon={<CopyOutlined />}
                          disabled={!extras.notes}
                          onClick={() => onCopyPlain?.('备注', extras.notes)}
                        />
                      </Tooltip>
                    )}
                  >
                    <div className="pw-notes">{extras.notes || '无备注'}</div>
                  </FieldRow>
                )}
              </div>
            )}
          </div>
        )}

        {/* 底部安全状态与剪贴板自动清理提示 */}
        <div className="pw-det-foot">
          <span className="pw-det-foot-meta">
            <LockOutlined /> AES-256-GCM 本地加密 · 创建于 {fmtTime(item.created_at)} · 离开本页自动锁定
          </span>
          {clipLeft > 0 && (
            <span className="pw-clip-banner">
              剪贴板 {clipLeft}s 后自动清空
              <button type="button" onClick={onClearClipboardNow}>立即清空</button>
              <button type="button" onClick={onCancelClipboardClear}>保留</button>
            </span>
          )}
        </div>
      </div>
    </section>
  );
}
