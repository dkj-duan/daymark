import React, { useState } from 'react';
import { App as AntApp, Button, Input, Popconfirm } from 'antd';
import { ReloadOutlined, ShareAltOutlined } from '@ant-design/icons';
import { api } from '../../../lib/api.js';
import { FieldSwitch, PanelHead, SettingTile, SettingsSection } from '../fields.jsx';

export default function LanPanel({ lan, setLan }) {
  const { message } = AntApp.useApp();
  const [resetting, setResetting] = useState(false);
  const [editing, setEditing] = useState(false);

  const pickInbox = async () => {
    const bridge = window.pywebview?.api;
    if (!bridge?.pick_folder) return;
    const dir = await bridge.pick_folder();
    if (dir) setLan({ inbox: dir });
  };

  const resetCode = async () => {
    setResetting(true);
    try {
      await api('POST', '/api/lan/code/reset', {});
      message.success('配对码已重置；对方需要重新配对一次');
    } catch (e) {
      message.error(e.message);
    } finally {
      setResetting(false);
    }
  };

  return (
    <div className="set-panel card">
      <PanelHead
        icon={<ShareAltOutlined />}
        color="ico-cyan"
        title="局域网传输"
        desc="同一网络下把文件直接推给另一台电脑；服务默认关闭，不用就不占端口"
      />
      <SettingsSection title="设备与接收位置" description="配对设备看到的名称，以及接收文件的落盘目录">
        {editing ? (
          <>
            <SettingTile label="设备名称" description="对方配对时看到此名称；留空使用电脑名">
              <Input className="w-md" placeholder="例如 工作室台式机" maxLength={60}
                value={lan.device_name || ''}
                onChange={(e) => setLan({ device_name: e.target.value })} />
            </SettingTile>
            <SettingTile label="收件目录" description="留空则使用数据目录下的 lan-inbox" wide>
              <div className="llm-inline">
                <Input className="llm-inline-main" placeholder="留空 = 数据目录/lan-inbox"
                  value={lan.inbox || ''} onChange={(e) => setLan({ inbox: e.target.value })} />
                <Button size="small" onClick={pickInbox}>选择</Button>
              </div>
            </SettingTile>
            <SettingTile label="监听端口" description="端口被占用时再调整；已配对设备需要保持一致">
              <Input className="w-num" placeholder="45301" maxLength={5}
                value={lan.port ?? ''}
                onChange={(e) => setLan({ port: e.target.value.replace(/\D/g, '') })} />
            </SettingTile>
            <div className="settings-section-actions"><Button size="small" onClick={() => setEditing(false)}>完成编辑</Button></div>
          </>
        ) : (
          <SettingTile label="连接信息" description="名称、接收目录和监听端口">
            <div className="settings-config-summary">
              <div><span>设备名称</span><b>{lan.device_name || '使用电脑名'}</b></div>
              <div><span>收件目录</span><b title={lan.inbox || ''}>{lan.inbox || '数据目录/lan-inbox'}</b></div>
              <div><span>监听端口</span><b>{lan.port || '45301'}</b></div>
              <Button size="small" onClick={() => setEditing(true)}>编辑连接信息</Button>
            </div>
          </SettingTile>
        )}
      </SettingsSection>
      <SettingsSection title="服务与配对" description="服务关闭时不占用局域网端口；重置配对码会使旧设备失效">
        <SettingTile label="随应用启动" description="开启后应用启动时开始监听；关闭后需在局域网传输页手动开启">
          <FieldSwitch checked={!!lan.auto_start} onChange={(v) => setLan({ auto_start: v })} />
        </SettingTile>
        <SettingTile label="配对码" description="长期有效；重置后所有设备都需要重新配对">
          <Popconfirm
            title="重置配对码？"
            description="旧码立刻失效，已配对的设备需要重新配对一次。"
            okText="重置"
            cancelText="取消"
            okButtonProps={{ danger: true }}
            onConfirm={resetCode}
          >
            <Button size="small" danger icon={<ReloadOutlined />} loading={resetting}>
              重置配对码
            </Button>
          </Popconfirm>
        </SettingTile>
      </SettingsSection>
    </div>
  );
}
