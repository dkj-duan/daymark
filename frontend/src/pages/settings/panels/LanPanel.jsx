import React from 'react';
import { Button, Input } from 'antd';
import { ShareAltOutlined } from '@ant-design/icons';
import { FieldSwitch, PanelHead, SettingRow, SettingRows } from '../fields.jsx';

export default function LanPanel({ lan, setLan }) {
  const pickInbox = async () => {
    const bridge = window.pywebview?.api;
    if (!bridge?.pick_folder) return;
    const dir = await bridge.pick_folder();
    if (dir) setLan({ inbox: dir });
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
        <SettingRow
          label="设备名称"
          hint="对方配对时看到的就是这个名字，默认取电脑名"
        >
          <Input
            className="w-md"
            placeholder="例如 工作室台式机"
            maxLength={60}
            value={lan.device_name || ''}
            onChange={(e) => setLan({ device_name: e.target.value })}
          />
        </SettingRow>
        <SettingRow
          label="收件目录"
          hint="对方推来的文件落在这里，按来源设备分文件夹；留空则用数据目录下的 lan-inbox"
        >
          <Input
            className="w-lg"
            placeholder="留空 = 数据目录/lan-inbox"
            value={lan.inbox || ''}
            onChange={(e) => setLan({ inbox: e.target.value })}
          />
          <Button size="small" onClick={pickInbox}>选择</Button>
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
