/* 新增 / 编辑密码弹窗：字段编辑 + 安全随机密码生成。
   保存走父级的 onSave（父级统一处理 API、刷新与错误提示），本组件只管表单。 */
import React, { useEffect, useState } from 'react';
import { App as AntApp, Button, Checkbox, Input, InputNumber, Modal, Select } from 'antd';
import { generatePassword, PASSWORD_MAX_LEN, PASSWORD_MIN_LEN } from './passwordGen.js';

export default function EntryModal({ open, item, tagOptions = [], saving = false, onClose, onSave }) {
  const { message } = AntApp.useApp();
  const [title, setTitle] = useState('');
  const [username, setUsername] = useState('');
  const [password, setPassword] = useState('');
  const [url, setUrl] = useState('');
  const [tags, setTags] = useState([]);
  const [notes, setNotes] = useState('');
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
  }, [open, item]);

  const generate = () => {
    try {
      setPassword(generatePassword(genLen, { symbols: genSymbols }));
    } catch (e) {
      message.error(e.message || '生成失败');
    }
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
    onSave?.({
      title: title.trim(), username: username.trim(), password,
      url: url.trim(), tags, notes,
    });
  };

  return (
    <Modal
      open={open}
      title={editing ? '编辑密码' : '新增密码'}
      width={560}
      onCancel={onClose}
      maskClosable={!saving}
      footer={[
        <Button key="cancel" onClick={onClose} disabled={saving}>取消</Button>,
        <Button key="save" type="primary" loading={saving} onClick={submit}>保存</Button>,
      ]}
    >
      <div className="pw-form">
        <label className="pw-label" htmlFor="pw-title">标题</label>
        <Input id="pw-title" value={title} maxLength={120} autoFocus
          placeholder="例如：GitHub" onChange={(e) => setTitle(e.target.value)} />

        <div className="pw-grid2">
          <div>
            <label className="pw-label" htmlFor="pw-user">账号</label>
            <Input id="pw-user" value={username} maxLength={200} autoComplete="off"
              placeholder="用户名 / 邮箱 / 手机号" onChange={(e) => setUsername(e.target.value)} />
          </div>
          <div>
            <label className="pw-label" htmlFor="pw-url">网址</label>
            <Input id="pw-url" value={url} maxLength={500} autoComplete="off"
              placeholder="https://…" onChange={(e) => setUrl(e.target.value)} />
          </div>
        </div>

        <label className="pw-label" htmlFor="pw-pass">密码</label>
        <Input.Password id="pw-pass" value={password} maxLength={4096} autoComplete="new-password"
          placeholder="输入或生成一个密码" onChange={(e) => setPassword(e.target.value)} />
        <div className="pw-gen-row">
          <Button size="small" onClick={generate}>生成密码</Button>
          <InputNumber size="small" min={PASSWORD_MIN_LEN} max={PASSWORD_MAX_LEN}
            value={genLen} onChange={(v) => setGenLen(v || 20)} addonAfter="位" />
          <Checkbox checked={genSymbols} onChange={(e) => setGenSymbols(e.target.checked)}>
            含符号
          </Checkbox>
          <span className="pw-muted">排除易混淆字符（l / 1 / O / 0）</span>
        </div>

        <label className="pw-label" htmlFor="pw-tags">标签</label>
        <Select id="pw-tags" mode="tags" value={tags} onChange={setTags}
          placeholder="可选，回车确认" maxTagCount={6}
          options={tagOptions.map((t) => ({ value: t, label: t }))} />

        <label className="pw-label" htmlFor="pw-notes">备注</label>
        <Input.TextArea id="pw-notes" value={notes} rows={3} maxLength={20000}
          placeholder="恢复码、绑定邮箱、续费日期等（同样加密保存）"
          onChange={(e) => setNotes(e.target.value)} />

        <div className="pw-form-tip">密码只保存在本机加密库（AES-256-GCM），不会上传。</div>
      </div>
    </Modal>
  );
}
