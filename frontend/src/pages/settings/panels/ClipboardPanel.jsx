import React from 'react';
import { InputNumber, Space } from 'antd';
import { SnippetsOutlined } from '@ant-design/icons';
import { Field, FieldSwitch, PanelHead } from '../fields.jsx';

export default function ClipboardPanel({ clip, setClip }) {
  return (
    <div className="set-panel card">
      <PanelHead icon={<SnippetsOutlined />} color="ico-blue" title="剪贴板历史" desc="自动记录复制过的内容（热键见「全局热键」）" />
      <div className="set-grid">
        <Field label="监听剪贴板" hint="桌面模式下自动记录复制过的文字 / 图片 / 文件（仅本机存储）" wide>
          <FieldSwitch
            checked={clip.enabled !== false}
            onChange={(v) => setClip({ enabled: v })}
            note="文件与视频只记录路径，不复制内容；复制的内容（含密码）保留 7 天，注意隐私"
          />
        </Field>
        <Field label="历史保留" hint="超过天数的非置顶记录连同图片副本自动清理">
          <Space size={8} wrap>
            <span className="sf-unit">保留</span>
            <InputNumber
              min={1} max={90} style={{ width: 90 }}
              value={clip.keep_days ?? 7}
              onChange={(v) => setClip({ keep_days: v })}
            />
            <span className="sf-unit">天</span>
          </Space>
        </Field>
        <div className="set-field wide">
          <div className="sf-note">
            浏览器模式不监听，历史页面仍可查看与复制；置顶的条目不会被自动清理，清空历史请在「剪贴板」页面右上角操作。
          </div>
        </div>
      </div>
    </div>
  );
}
