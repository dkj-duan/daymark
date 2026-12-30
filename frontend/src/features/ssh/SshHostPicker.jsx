import React from 'react';
import { Button, Popover } from 'antd';
import { CloudServerOutlined, PlusOutlined } from '@ant-design/icons';
import SshHostRail from '../../pages/SshHostRail.jsx';

/**
 * SSH 顶栏「＋」服务器连接选择器（支持连续多开）。
 */
export default function SshHostPicker({
  open,
  onOpenChange,
  hosts,
  sessions,
  connecting,
  sshReady,
  installing,
  installParamiko,
  connectHost,
  connectNewWindow,
  openHostModal,
  deleteHost,
}) {
  return (
    <Popover
      trigger="click"
      placement="bottomLeft"
      arrow={false}
      open={open}
      onOpenChange={onOpenChange}
      styles={{ body: { padding: 0 } }}
      content={(
        <div className="ssh-hostpick">
          <div className="ssh-hostpick-head">
            <span className="ico"><CloudServerOutlined /></span>
            <div className="tt">
              <b>连接服务器</b>
              <span>
                {hosts.length
                  ? `已保存 ${hosts.length} 台 · 可连续点选多台`
                  : '还没有保存的服务器'}
              </span>
            </div>
            <Button
              size="small"
              type="primary"
              icon={<PlusOutlined />}
              onClick={() => { onOpenChange(false); openHostModal(null); }}
            >
              新建主机
            </Button>
          </div>

          {sshReady === false && (
            <div className="ssh-hostpick-install">
              <span>需要 paramiko 组件（约 10MB，国内镜像）</span>
              <Button
                size="small"
                type="primary"
                ghost
                loading={installing}
                onClick={installParamiko}
              >
                一键安装
              </Button>
            </div>
          )}

          {hosts.length ? (
            <div className="ssh-hostpick-list">
              <SshHostRail
                hosts={hosts}
                sessions={sessions}
                connecting={connecting}
                onConnect={connectHost}
                onNewWindow={connectNewWindow}
                onEdit={(h) => { onOpenChange(false); openHostModal(h); }}
                onDelete={deleteHost}
                onNew={() => { onOpenChange(false); openHostModal(null); }}
                showNew={false}
              />
            </div>
          ) : (
            <div className="ssh-hostpick-empty">
              <PlusOutlined />
              <b>还没有保存的服务器</b>
              <span>录入一台后，这里可以连续点选多台同时连接。</span>
            </div>
          )}

          <div className="ssh-hostpick-foot">
            点主机即连接，面板不关 · 已连接的切到该会话 · 行尾 ⧉ 新开窗口
          </div>
        </div>
      )}
    >
      <button
        type="button"
        className="ssh-tab-add"
        title="连接服务器（可连多台）"
        aria-label="连接服务器"
      >
        <PlusOutlined />
      </button>
    </Popover>
  );
}
