import React from 'react';
import { Button } from 'antd';
import { DeleteOutlined, EditOutlined, PlusOutlined, ThunderboltOutlined } from '@ant-design/icons';
import { extractSnipVars } from '../features/ssh/sshEnv.js';

/* 快捷命令卡：内置模板 + 用户片段（支持 {{var}} 参数模板 + 一键多机派发） */
export default function SshSnipCard({
  snips, live, onSendSnip, onDispatchSnip, onEditSnip, onDeleteSnip, onNewSnip,
}) {
  return (
    <div className="ssh-pcard">
      <div className="card-head">
        <b>快捷命令</b>
        <span style={{ display: 'inline-flex', gap: 4 }}>
          {onDispatchSnip && (
            <Button size="small" type="text" icon={<ThunderboltOutlined />}
              onClick={() => onDispatchSnip('')} title="多机命令派发" />
          )}
          <Button size="small" type="text" icon={<PlusOutlined />} onClick={onNewSnip} title="新增片段" />
        </span>
      </div>
      <div className="snip-list">
        {snips.map((s) => {
          const hasVars = extractSnipVars(s.command).length > 0;
          return (
            <div key={s.id} className="snip-row">
              <button type="button" className="pick" disabled={!live}
                onClick={() => onSendSnip(s.command, s.name)}
                title={hasVars ? `含参数模板，点击填写后发送：${s.command}` : `发送：${s.command}`}>
                <b>{s.name}{hasVars ? ' · 变量' : ''}</b>
                <span>{s.command}</span>
              </button>
              <span className="acts">
                {onDispatchSnip && (
                  <Button size="small" type="text" icon={<ThunderboltOutlined />}
                    title="派发到多台已连接主机" onClick={() => onDispatchSnip(s.command)} />
                )}
                {!s.builtin && (
                  <>
                    <Button size="small" type="text" icon={<EditOutlined />} onClick={() => onEditSnip(s)} />
                    <Button size="small" type="text" danger icon={<DeleteOutlined />} onClick={() => onDeleteSnip(s)} />
                  </>
                )}
              </span>
            </div>
          );
        })}
      </div>
    </div>
  );
}
