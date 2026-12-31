import React from 'react';
import { Button } from 'antd';
import { CloudServerOutlined, DisconnectOutlined, EditOutlined } from '@ant-design/icons';
import ProjectTagPicker from '../components/ProjectTagPicker.jsx';

/* 主机连接卡：连接状态 + 账号配置 + 所属项目 + 断开操作。
   系统仪表另见 SshSysCard。 */
export default function SshInfoCard({
  host, sessionLabel, live, onEditHost, onDisconnect, go, onProjectLinksChanged,
}) {
  return (
    <div className="ssh-pcard">
      <div className="head">
        <span className="ico"><CloudServerOutlined /></span>
        <div className="t">
          <b>{host?.host || sessionLabel || '未连接'}</b>
          <span className={`st${live ? ' on' : ''}`}>
            <i />{live ? '已连接' : '未连接'}
          </span>
        </div>
        {host && (
          <Button size="small" type="text" icon={<EditOutlined />}
            onClick={onEditHost} title="编辑主机" />
        )}
      </div>
      <div className="kv-rows">
        <div className="kv"><span>主机地址</span><b>{host?.host || '—'}</b></div>
        <div className="kv"><span>端口</span><b>{host?.port ?? '—'}</b></div>
        <div className="kv"><span>用户名</span><b>{host?.username || '—'}</b></div>
        <div className="kv"><span>连接方式</span><b>{host ? (host.auth_type === 'key' ? '私钥登录' : '密码登录') : '—'}</b></div>
        {host?.id && (
          <div className="kv">
            <span>所属项目</span>
            <ProjectTagPicker kind="ssh" entityId={host.id} go={go} onChanged={onProjectLinksChanged} />
          </div>
        )}
      </div>
      {live && (
        <Button block danger className="ssh-disconn-btn" icon={<DisconnectOutlined />} onClick={onDisconnect}>
          断开连接
        </Button>
      )}
    </div>
  );
}
