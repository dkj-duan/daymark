import React from 'react';
import { Button } from 'antd';
import { DeleteOutlined, EditOutlined, PlusOutlined } from '@ant-design/icons';

/* 快捷命令卡：内置模板 + 用户片段（存库），单击整行发送到终端 */
export default function SshSnipCard({
  snips, live, onSendSnip, onEditSnip, onDeleteSnip, onNewSnip,
}) {
  return (
    <div className="ssh-pcard">
      <div className="card-head">
        <b>快捷命令</b>
        <Button size="small" type="text" icon={<PlusOutlined />} onClick={onNewSnip} title="新增片段" />
      </div>
      <div className="snip-list">
        {snips.map((s) => (
          <div key={s.id} className="snip-row">
            <button type="button" className="pick" disabled={!live}
              onClick={() => onSendSnip(s.command)} title={`发送：${s.command}`}>
              <b>{s.name}</b>
              <span>{s.command}</span>
            </button>
            {!s.builtin && (
              <span className="acts">
                <Button size="small" type="text" icon={<EditOutlined />} onClick={() => onEditSnip(s)} />
                <Button size="small" type="text" danger icon={<DeleteOutlined />} onClick={() => onDeleteSnip(s)} />
              </span>
            )}
          </div>
        ))}
      </div>
    </div>
  );
}
