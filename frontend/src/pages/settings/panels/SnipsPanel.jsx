import React from 'react';
import { InputNumber, Switch } from 'antd';
import { CameraOutlined } from '@ant-design/icons';
import { GroupHead, PanelHead, SettingRow, SettingRows } from '../fields.jsx';

export default function SnipsPanel({ snips, setSnips }) {
  return (
    <div className="set-panel card">
      <PanelHead
        icon={<CameraOutlined />}
        color="ico-rose"
        title="截图库"
        desc="截图 OCR 后自动存档，之后可以凭内容搜到那张图"
      />
      <SettingRows>
        <SettingRow label="自动入库" hint="自由框选识别成功后，把截图与文字一起存进截图库">
          <Switch
            checked={snips.enabled !== false}
            onChange={(v) => setSnips({ enabled: v })}
          />
          <span className="sf-unit">
            入库的截图可在「截图 OCR」页检索（支持搜图里的文字）；关闭后截图照常返回，只是不留档
          </span>
        </SettingRow>
      </SettingRows>

      <GroupHead title="保留策略" desc="到期自动清理截图文件与记录；设为 0 表示永久保留" />
      <SettingRows>
        <SettingRow label="截图保留">
          <InputNumber className="w-num" min={0} max={3650}
                       value={snips.keep_days ?? 180}
                       onChange={(v) => setSnips({ keep_days: v ?? 0 })} />
          <span className="sf-unit">天（0 = 永久）</span>
          <div className="sf-note">
            隐私说明：入库截图只存本机数据目录 snips/ 文件夹，不参与云同步；
            在截图库里删除会连文件一起删掉
          </div>
        </SettingRow>
      </SettingRows>
    </div>
  );
}
