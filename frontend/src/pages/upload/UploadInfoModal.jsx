/* 上传文件弹窗：支持单文件精细编辑与多文件批量队列上传（点击/拖拽/粘贴）。
   单文件展示完整「文件名 / 类型 / 描述」表单；多文件展示队列列表并支持
   逐项调整/移除与统一备注，确认后交给全局上传管理器按顺序直传 OSS。 */
import React, { useEffect, useState } from 'react';
import { Button, Input, Modal, Select, Upload } from 'antd';
import { CloseOutlined, InboxOutlined, PlusOutlined } from '@ant-design/icons';
import { fmtBytes, TYPE_GLYPH, TYPE_OPTIONS, typeOf } from './constants.jsx';

function toEntry(f) {
  return {
    key: `${f.name}-${f.size}-${f.lastModified}-${Math.random().toString(36).slice(2, 7)}`,
    file: f,
    name: f.name || 'file',
    type: typeOf(f.name),
    desc: '',
  };
}

export default function UploadInfoModal({ open, initialFiles, onClose, onStart }) {
  const [entries, setEntries] = useState([]);
  const [batchDesc, setBatchDesc] = useState('');

  useEffect(() => {
    if (!open) return;
    const list = Array.isArray(initialFiles)
      ? initialFiles.filter(Boolean)
      : (initialFiles ? [initialFiles] : []);
    setEntries(list.map(toEntry));
    setBatchDesc('');
  }, [open, initialFiles]);

  /* 拦截 antd Upload 自动上传，只收文件对象（去重同名同大小） */
  const beforeUpload = (f) => {
    setEntries((prev) => {
      const dup = prev.some((it) => it.file.name === f.name && it.file.size === f.size && it.file.lastModified === f.lastModified);
      if (dup) return prev;
      return [...prev, toEntry(f)];
    });
    return false;
  };

  const updateEntry = (key, patch) => {
    setEntries((prev) => prev.map((it) => (it.key === key ? { ...it, ...patch } : it)));
  };

  const removeEntry = (key) => {
    setEntries((prev) => prev.filter((it) => it.key !== key));
  };

  const isBatch = entries.length > 1;
  const totalBytes = entries.reduce((sum, it) => sum + (it.file?.size || 0), 0);

  const handleOk = () => {
    if (!entries.length) return;
    if (isBatch) {
      const shared = batchDesc.trim();
      onStart(entries.map((it) => ({
        file: it.file,
        meta: {
          name: (it.name || it.file.name).trim(),
          type: it.type,
          desc: (it.desc || shared).trim(),
        },
      })));
    } else {
      const one = entries[0];
      onStart([{
        file: one.file,
        meta: {
          name: (one.name || one.file.name).trim(),
          type: one.type,
          desc: (one.desc || '').trim(),
        },
      }]);
    }
  };

  return (
    <Modal
      open={open}
      title={isBatch ? `批量上传（${entries.length} 个文件 · ${fmtBytes(totalBytes)}）` : '上传文件'}
      width={isBatch ? 560 : 480}
      okText={isBatch ? `开始上传（${entries.length}）` : '开始上传'}
      cancelText="取消"
      okButtonProps={{ disabled: entries.length === 0 }}
      onOk={handleOk}
      onCancel={onClose}
    >
      {entries.length === 0 ? (
        <Upload.Dragger
          className="fl-dragger"
          multiple
          showUploadList={false}
          beforeUpload={beforeUpload}
        >
          <p className="fl-dragger-icon"><InboxOutlined /></p>
          <p className="fl-dragger-text">点击或拖拽一个或多个文件到这里</p>
          <p className="fl-dragger-hint">支持批量队列上传 · 大文件自动分片直传 OSS · 也支持页面内 Ctrl+V 粘贴</p>
        </Upload.Dragger>
      ) : !isBatch ? (
        <div className="fl-modal-body">
          <div className="fl-picked">
            <span className={`fl-row-tile type-${entries[0].type}`}>{TYPE_GLYPH[entries[0].type]}</span>
            <div className="fl-picked-main">
              <div className="fl-picked-name" title={entries[0].file.name}>{entries[0].file.name}</div>
              <div className="fl-picked-size">{fmtBytes(entries[0].file.size)}</div>
            </div>
            <Upload multiple showUploadList={false} beforeUpload={beforeUpload}>
              <Button size="small" icon={<PlusOutlined />}>添加</Button>
            </Upload>
            <Button size="small" type="text" onClick={() => setEntries([])}>清空</Button>
          </div>
          <p className="fl-modal-note">名称会用作对象名；类型与描述随时可在详情里修改</p>
          <label className="fl-field">
            <span className="fl-field-label">文件名</span>
            <Input
              value={entries[0].name}
              maxLength={200}
              showCount
              onChange={(e) => updateEntry(entries[0].key, { name: e.target.value })}
            />
          </label>
          <label className="fl-field">
            <span className="fl-field-label">文件类型</span>
            <Select
              value={entries[0].type}
              style={{ width: '100%' }}
              options={TYPE_OPTIONS}
              onChange={(v) => updateEntry(entries[0].key, { type: v })}
            />
          </label>
          <label className="fl-field">
            <span className="fl-field-label">文件描述（可选）</span>
            <Input.TextArea
              value={entries[0].desc}
              maxLength={300}
              rows={3}
              placeholder="给文件写一句说明，方便以后找"
              onChange={(e) => updateEntry(entries[0].key, { desc: e.target.value })}
              showCount
            />
          </label>
        </div>
      ) : (
        <div className="fl-modal-body">
          <div className="fl-batch-head">
            <span className="fl-modal-note">将按以下顺序自动逐个上传，失败不影响后续文件</span>
            <Upload multiple showUploadList={false} beforeUpload={beforeUpload}>
              <Button size="small" icon={<PlusOutlined />}>继续添加</Button>
            </Upload>
          </div>
          <div className="fl-batch-list">
            {entries.map((it) => (
              <div className="fl-batch-row" key={it.key}>
                <span className={`fl-row-tile type-${it.type} is-sm`}>{TYPE_GLYPH[it.type]}</span>
                <div className="fl-batch-main">
                  <Input
                    size="small"
                    value={it.name}
                    maxLength={200}
                    onChange={(e) => updateEntry(it.key, { name: e.target.value })}
                  />
                  <div className="fl-batch-meta">{fmtBytes(it.file.size)}</div>
                </div>
                <Select
                  size="small"
                  value={it.type}
                  style={{ width: 88, flexShrink: 0 }}
                  options={TYPE_OPTIONS}
                  onChange={(v) => updateEntry(it.key, { type: v })}
                />
                <Button
                  size="small"
                  type="text"
                  icon={<CloseOutlined />}
                  onClick={() => removeEntry(it.key)}
                  aria-label="移除"
                />
              </div>
            ))}
          </div>
          <label className="fl-field">
            <span className="fl-field-label">统一描述（可选，应用于本批所有文件）</span>
            <Input
              value={batchDesc}
              maxLength={300}
              placeholder="如：2026-12 设计评审素材"
              onChange={(e) => setBatchDesc(e.target.value)}
            />
          </label>
        </div>
      )}
    </Modal>
  );
}
