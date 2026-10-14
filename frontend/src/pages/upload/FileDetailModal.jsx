/* 文件详情 / 编辑弹窗：改名、类型、描述 + 元数据展示。
   职责单一：只做编辑与删除；查看 / 下载 / 分享都在列表行上。
   表单草稿状态自持。 */
import React, { useEffect, useState } from 'react';
import { Button, Descriptions, Input, Modal, Select, Tag } from 'antd';
import { DeleteOutlined } from '@ant-design/icons';
import { fmtTime } from '../../lib/util.js';
import { fmtBytes, rowType, STATE_TAG, TYPE_GLYPH, TYPE_OPTIONS } from './constants.jsx';

export default function FileDetailModal({
  file, saving, onClose, onRemove, onSave,
}) {
  const [name, setName] = useState('');
  const [desc, setDesc] = useState('');
  const [type, setType] = useState('other');

  useEffect(() => {
    if (file) {
      setName(file.name || '');
      setDesc(file.desc || '');
      setType(rowType(file));
    }
  }, [file]);

  return (
    <Modal
      open={!!file}
      title="编辑文件"
      width={520}
      onCancel={onClose}
      footer={(
        <div className="fl-modal-foot">
          {file && file.state !== 'uploading' && (
            <Button danger type="text" icon={<DeleteOutlined />} onClick={onRemove}>
              删除
            </Button>
          )}
          <div className="fl-modal-foot-right">
            <Button
              type="primary"
              loading={saving}
              onClick={() => onSave({ name: name.trim(), desc: desc.trim(), type })}
            >
              保存修改
            </Button>
          </div>
        </div>
      )}
    >
      {file && (
        <div className="fl-modal-body">
          <div className={`fl-modal-tile type-${type}`}>{TYPE_GLYPH[type]}</div>
          <label className="fl-field">
            <span className="fl-field-label">文件名</span>
            <Input
              value={name}
              maxLength={200}
              onChange={(e) => setName(e.target.value)}
              showCount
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
            <span className="fl-field-label">文件描述</span>
            <Input.TextArea
              value={desc}
              maxLength={300}
              rows={3}
              placeholder="给文件写一句说明，方便以后找（可选）"
              onChange={(e) => setDesc(e.target.value)}
              showCount
            />
          </label>
          <Descriptions column={1} size="small" className="fl-modal-meta">
            <Descriptions.Item label="大小">{fmtBytes(file.size)}</Descriptions.Item>
            <Descriptions.Item label="上传时间">{fmtTime(file.created_at)}</Descriptions.Item>
            <Descriptions.Item label="状态">
              <Tag color={STATE_TAG[file.state]?.color}>{STATE_TAG[file.state]?.label}</Tag>
            </Descriptions.Item>
            <Descriptions.Item label="对象键">
              <span className="fl-key" title={file.key}>{file.key || '—'}</span>
            </Descriptions.Item>
          </Descriptions>
          <p className="fl-modal-note">改名只影响库内显示名；对象键保持上传时的原样。</p>
        </div>
      )}
    </Modal>
  );
}
