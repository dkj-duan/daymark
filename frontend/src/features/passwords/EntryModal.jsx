/* 新增 / 编辑密码弹窗：基础凭证 + 实时密码强度 + 两步验证（TOTP）+ 自定义扩展字段。 */
import React, { useEffect, useState } from 'react';
import { App as AntApp, Button, Checkbox, Input, InputNumber, Modal, Select, Switch, Tooltip } from 'antd';
import { DeleteOutlined, PlusOutlined, StarFilled, StarOutlined } from '@ant-design/icons';
import {
  generatePassword, passwordStrength, PASSWORD_MAX_LEN, PASSWORD_MIN_LEN,
} from './passwordGen.js';

export default function EntryModal({ open, item, tagOptions = [], saving = false, onClose, onSave }) {
  const { message } = AntApp.useApp();
  const [title, setTitle] = useState('');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [url, setUrl] = useState('');
  const [tags, setTags] = useState([]);
  const [notes, setNotes] = useState('');
  const [favorite, setFavorite] = useState(false);
  const [totp, setTotp] = useState('');
  const [fields, setFields] = useState([]);
  const [genLen, setGenLen] = useState(20);
  const [genSymbols, setGenSymbols] = useState(true);
  const editing = !!item;

  useEffect(() => {
    if (!open) return;
    setTitle(item?.title || '');
    setUsername(item?.username || '');
    setPassword(item?.password || '');
    setUrl(item?.url || '');
    setTags(Array.isArray(item?.tags) ? item.tags : []);
    setNotes(item?.notes || '');
    setFavorite(!!item?.favorite);
    setTotp(item?.totp || '');
    setFields(Array.isArray(item?.fields)
      ? item.fields.map((f, i) => ({
        _k: `${i}-${Date.now()}`,
        label: f.label || '',
        value: f.value || '',
        secret: !!f.secret,
      }))
      : []);
  }, [open, item]);

  const strength = passwordStrength(password);

  const generate = () => {
    try {
      setPassword(generatePassword(genLen, { symbols: genSymbols }));
    } catch (e) {
      message.error(e.message || '生成失败');
    }
  };

  const addField = () => {
    if (fields.length >= 20) {
      message.warning('最多添加 20 个自定义字段');
      return;
    }
    setFields((prev) => [...prev, { _k: `${Date.now()}-${Math.random()}`, label: '', value: '', secret: false }]);
  };

  const updateField = (key, patch) => {
    setFields((prev) => prev.map((f) => (f._k === key ? { ...f, ...patch } : f)));
  };

  const removeField = (key) => {
    setFields((prev) => prev.filter((f) => f._k !== key));
  };

  const submit = () => {
    if (!title.trim()) {
      message.warning('请填写标题');
      return;
    }
    if (!password) {
      message.warning('请填写密码');
      return;
    }
    const cleanFields = fields
      .map((f) => ({ label: (f.label || '').trim(), value: f.value || '', secret: !!f.secret }))
      .filter((f) => f.label || f.value.trim());
    onSave?.({
      title: title.trim(),
      username: username.trim(),
      password,
      url: url.trim(),
      tags,
      notes,
      favorite,
      totp: totp.trim(),
      fields: cleanFields,
    });
  };

  return (
    <Modal
      open={open}
      title={editing ? '编辑密码条目' : '新增密码条目'}
      width={600}
      onCancel={onClose}
      maskClosable={!saving}
      footer={[
        <Button key="cancel" onClick={onClose} disabled={saving}>取消</Button>,
        <Button key="save" type="primary" loading={saving} onClick={submit}>保存</Button>,
      ]}
    >
      <form className="pw-form" autoComplete="off" onSubmit={(e) => e.preventDefault()}>
        <div className="pw-form-top-row">
          <div style={{ flex: 1 }}>
            <label className="pw-label" htmlFor="pw-title">标题</label>
            <Input id="pw-title" value={title} maxLength={120} autoFocus autoComplete="off"
              name="entry-title-no-autofill"
              placeholder="例如：GitHub、阿里云生产服" onChange={(e) => setTitle(e.target.value)} />
          </div>
          <div className="pw-fav-toggle">
            <span className="pw-label">常用收藏</span>
            <Button
              type={favorite ? 'primary' : 'default'}
              ghost={favorite}
              icon={favorite ? <StarFilled /> : <StarOutlined />}
              onClick={() => setFavorite((v) => !v)}
            >
              {favorite ? '已收藏' : '收藏'}
            </Button>
          </div>
        </div>

        <div className="pw-grid2">
          <div>
            <label className="pw-label" htmlFor="pw-user">账号</label>
            <Input id="pw-user" value={username} maxLength={200} autoComplete="off"
              placeholder="用户名 / 邮箱 / root" onChange={(e) => setUsername(e.target.value)} />
          </div>
          <div>
            <label className="pw-label" htmlFor="pw-url">网址 / 主机</label>
            <Input id="pw-url" value={url} maxLength={500} autoComplete="off"
              placeholder="https://… 或 IP/域名" onChange={(e) => setUrl(e.target.value)} />
          </div>
        </div>

        <label className="pw-label" htmlFor="pw-pass">密码</label>
        <Input.Password id="pw-pass" value={password} maxLength={4096} autoComplete="new-password"
          placeholder="输入或生成一个强密码" onChange={(e) => setPassword(e.target.value)} />
        {password && (
          <div className="pw-strength-bar compact">
            <div className="pw-strength-track">
              <i className={`is-${strength.cls}`} style={{ width: `${strength.pct}%` }} />
            </div>
            <span className={`pw-strength-lbl is-${strength.cls}`}>
              {strength.label}（{password.length} 位）
            </span>
          </div>
        )}
        <div className="pw-gen-row">
          <Button size="small" onClick={generate}>生成强密码</Button>
          <InputNumber size="small" min={PASSWORD_MIN_LEN} max={PASSWORD_MAX_LEN}
            value={genLen} onChange={(v) => setGenLen(v || 20)} addonAfter="位" />
          <Checkbox checked={genSymbols} onChange={(e) => setGenSymbols(e.target.checked)}>
            含符号
          </Checkbox>
          <span className="pw-muted">排除 l / 1 / O / 0</span>
        </div>

        <div className="pw-grid2">
          <div>
            <label className="pw-label" htmlFor="pw-tags">标签 / 分组</label>
            <Select id="pw-tags" mode="tags" value={tags} onChange={setTags}
              placeholder="首个标签将作为左侧分组" maxTagCount={6}
              options={tagOptions.map((t) => ({ value: t, label: t }))} />
          </div>
          <div>
            <label className="pw-label" htmlFor="pw-totp">两步验证（TOTP 2FA）</label>
            <Input.Password id="pw-totp" value={totp} maxLength={512} autoComplete="off"
              placeholder="可选：Base32 密钥或 otpauth://…"
              onChange={(e) => setTotp(e.target.value)} />
          </div>
        </div>

        <div className="pw-custom-fields-sec">
          <div className="pw-cf-head">
            <span className="pw-label" style={{ marginTop: 0 }}>自定义字段（如 SSH 端口、API Key、恢复码）</span>
            <Button size="small" type="link" icon={<PlusOutlined />} onClick={addField}>添加字段</Button>
          </div>
          {fields.map((f) => (
            <div className="pw-cf-row" key={f._k}>
              <Input
                size="small"
                placeholder="字段名"
                maxLength={60}
                autoComplete="off"
                value={f.label}
                onChange={(e) => updateField(f._k, { label: e.target.value })}
                style={{ width: 126 }}
              />
              {f.secret ? (
                <Input.Password
                  size="small"
                  placeholder="敏感内容（默认打码）"
                  maxLength={2000}
                  autoComplete="new-password"
                  value={f.value}
                  onChange={(e) => updateField(f._k, { value: e.target.value })}
                  style={{ flex: 1 }}
                />
              ) : (
                <Input
                  size="small"
                  placeholder="字段内容"
                  maxLength={2000}
                  autoComplete="off"
                  value={f.value}
                  onChange={(e) => updateField(f._k, { value: e.target.value })}
                  style={{ flex: 1 }}
                />
              )}
              <Tooltip title="标记为敏感字段（详情中默认隐藏）">
                <Switch
                  size="small"
                  checked={f.secret}
                  checkedChildren="隐"
                  unCheckedChildren="明"
                  onChange={(v) => updateField(f._k, { secret: v })}
                />
              </Tooltip>
              <Button
                size="small"
                type="text"
                danger
                icon={<DeleteOutlined />}
                onClick={() => removeField(f._k)}
              />
            </div>
          ))}
        </div>

        <label className="pw-label" htmlFor="pw-notes">备注</label>
        <Input.TextArea id="pw-notes" value={notes} rows={3} maxLength={20000} autoComplete="off"
          placeholder="恢复码、绑定邮箱、续费日期等（同样加密保存）"
          onChange={(e) => setNotes(e.target.value)} />

        <div className="pw-form-tip">全部字段与密钥均采用本地 AES-256-GCM 加密，绝不上传。</div>
      </form>
    </Modal>
  );
}
