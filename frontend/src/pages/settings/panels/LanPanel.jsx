import React, { useState } from 'react';
import { App as AntApp, Button, Input, Popconfirm } from 'antd';
import { ReloadOutlined, ShareAltOutlined } from '@ant-design/icons';
import { api } from '../../../lib/api.js';
import { FieldSwitch, PanelHead, SettingRow, SettingRows } from '../fields.jsx';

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
      <SettingRows>
        {editing && <div className="settings-edit-actions">
          <span>连接参数</span>
          <Button size="small" onClick={() => setEditing(false)}>完成</Button>
        </div>}
        {editing ? (
          <>
            <SettingRow label="设备名称" hint="对方配对时看到的就是这个名字，默认取电脑名">
              <Input className="w-md" placeholder="例如 工作室台式机" maxLength={60}
                value={lan.device_name || ''}
                onChange={(e) => setLan({ device_name: e.target.value })} />
            </SettingRow>
            <SettingRow label="收件目录" hint="对方推来的文件落在这里；留空则用数据目录下的 lan-inbox">
              <div className="llm-inline">
                <Input className="llm-inline-main" placeholder="留空 = 数据目录/lan-inbox"
                  value={lan.inbox || ''} onChange={(e) => setLan({ inbox: e.target.value })} />
                <Button size="small" onClick={pickInbox}>选择</Button>
              </div>
            </SettingRow>
            <SettingRow label="监听端口" hint="被占用时再调整；设备配对后端口需保持一致">
              <Input className="w-num" placeholder="45301" maxLength={5}
                value={lan.port ?? ''}
                onChange={(e) => setLan({ port: e.target.value.replace(/\D/g, '') })} />
            </SettingRow>
          </>
        ) : (
          <SettingRow label="设备与端口">
            <div className="settings-config-summary">
              <div><span>设备名称</span><b>{lan.device_name || '使用电脑名'}</b></div>
              <div><span>收件目录</span><b title={lan.inbox || ''}>{lan.inbox || '数据目录/lan-inbox'}</b></div>
              <div><span>监听端口</span><b>{lan.port || '45301'}</b></div>
              <Button size="small" onClick={() => setEditing(true)}>编辑连接信息</Button>
            </div>
          </SettingRow>
        )}
        <SettingRow
          label="配对码"
          hint="长期有效的凭据，页面上能看到；重置后对方的旧配对立即失效，需要重新配对一次"
        >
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
        </SettingRow>
        <SettingRow
          label="随应用启动"
          hint="开启后应用一启动就监听局域网端口；关闭则需要到「局域网传输」页面手动开启"
        >
          <FieldSwitch
            checked={!!lan.auto_start}
            onChange={(v) => setLan({ auto_start: v })}
            note="关闭时应用不占任何局域网端口，也不响应任何外部请求"
          />
        </SettingRow>
      </SettingRows>
    </div>
  );
}
