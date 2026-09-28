/* 上传文件弹窗：先弹窗、后在弹窗里选文件（点击/拖拽），选中后填写
   名称/类型/描述，确认交给全局上传管理器发起两阶段上传。
   支持从页面拖放的文件直接预填（initialFile）。 */
import React, { useEffect, useState } from 'react';
import { Button, Input, Modal, Select, Upload } from 'antd';
import { InboxOutlined } from '@ant-design/icons';
import { fmtBytes, TYPE_GLYPH, TYPE_OPTIONS, typeOf } from './constants.jsx';

export default function UploadInfoModal({ open, initialFile, onClose, onStart }) {
  const [file, setFile] = useState(null);
  const [name, setName] = useState('');
  const [type, setType] = useState('other');
  const [desc, setDesc] = useState('');

  const applyFile = (f) => {
    setFile(f || null);
    setName(f ? f.name : '');
    setType(f ? typeOf(f.name) : 'other');
    setDesc('');
  };

  useEffect(() => {
    if (open) applyFile(initialFile);
  }, [open, initialFile]);

  /* 拦截 antd Upload 的自动上传：只取文件对象 */
  const beforeUpload = (f) => {
    applyFile(f);
    return false;
  };

  return (
    <Modal
      open={open}
      title="上传文件"
      width={480}
      okText="开始上传"
      cancelText="取消"
      okButtonProps={{ disabled: !file }}
      onOk={() => onStart(file, { name: name.trim(), type, desc: desc.trim() })}
      onCancel={onClose}
    >
      {!file ? (
        <Upload.Dragger
          className="fl-dragger"
          maxCount={1}
          multiple={false}
          showUploadList={false}
          beforeUpload={beforeUpload}
        >
          <p className="fl-dragger-icon"><InboxOutlined /></p>
          <p className="fl-dragger-text">点击或拖拽文件到这里</p>
          <p className="fl-dragger-hint">大文件自动分片直传 OSS · 链接 24 小时有效</p>
        </Upload.Dragger>
      ) : (
        <div className="fl-modal-body">
          <div className="fl-picked">
            <span className={`fl-row-tile type-${type}`}>{TYPE_GLYPH[type]}</span>
            <div className="fl-picked-main">
              <div className="fl-picked-name" title={file.name}>{file.name}</div>
              <div className="fl-picked-size">{fmtBytes(file.size)}</div>
            </div>
            <Upload
              maxCount={1}
              multiple={false}
              showUploadList={false}
              beforeUpload={beforeUpload}
            >
              <Button size="small">重新选择</Button>
            </Upload>
          </div>
          <p className="fl-modal-note">名称会用作对象名；类型与描述随时可在详情里修改</p>
          <label className="fl-field">
            <span className="fl-field-label">文件名</span>
            <Input
              value={name}
              maxLength={200}
              showCount
              onChange={(e) => setName(e.target.value)}
            />
          </label>
          <label className="fl-field">
            <span className="fl-field-label">文件类型</span>
            <Select
              value={type}
              style={{ width: '100%' }}
              options={TYPE_OPTIONS}
              onChange={setType}
            />
          </label>
          <label className="fl-field">
            <span className="fl-field-label">文件描述（可选）</span>
            <Input.TextArea
              value={desc}
              maxLength={300}
              rows={3}
              placeholder="给文件写一句说明，方便以后找"
              onChange={(e) => setDesc(e.target.value)}
              showCount
            />
          </label>
        </div>
      )}
    </Modal>
  );
}
