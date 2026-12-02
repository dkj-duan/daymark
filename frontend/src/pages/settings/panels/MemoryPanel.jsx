import React from 'react';
import { InputNumber, Select } from 'antd';
import { HistoryOutlined } from '@ant-design/icons';
import { FieldSwitch, GroupHead, PanelHead, SettingRow, SettingRows } from '../fields.jsx';

export default function MemoryPanel({ mem, setMem }) {
  return (
    <div className="set-panel card">
      <PanelHead
        icon={<HistoryOutlined />}
        color="ico-blue"
        title="屏幕记忆与时间追踪"
        desc="后台截存画面、识别文字、统计前台应用；所有数据只存本机"
      />
      <SettingRows>
        <SettingRow label="屏幕截存" hint="画面没变不存档；变化帧压缩存本机，可全文搜索">
          <FieldSwitch
            checked={!!mem.screen_enabled}
            onChange={(v) => setMem({ screen_enabled: v })}
            note="可在「屏幕记忆」页面一键暂停或清空；空闲（无键鼠输入）期间自动跳过"
          />
        </SettingRow>
        <SettingRow label="截屏范围" hint="选择仅采集当前窗口，可避免其他屏幕的内容入画">
          <Select className="w-md" value={mem.capture_scope ?? 'desktop'}
            onChange={(value) => setMem({ capture_scope: value })}
            options={[{ value: 'desktop', label: '所有屏幕' }, { value: 'window', label: '仅当前窗口' }]} />
        </SettingRow>
        <SettingRow label="时间追踪" hint="记录前台应用与窗口标题，生成每日时间分布">
          <FieldSwitch
            checked={!!mem.activity_enabled}
            onChange={(v) => setMem({ activity_enabled: v })}
            note="时间分布会自动写进日报与周报；不截屏、只记应用名和标题"
          />
        </SettingRow>
        <SettingRow label="截屏间隔" hint="每隔这么久存一帧，画面没变时自动跳过">
          <span className="sf-unit">每</span>
          <InputNumber
            className="w-num"
            min={2} max={300}
            value={mem.interval_sec ?? 120}
            onChange={(v) => setMem({ interval_sec: v })}
          />
          <span className="sf-unit">秒一帧</span>
        </SettingRow>
        <SettingRow label="空闲判定" hint="超过该时长无键鼠输入视为离开，不截屏不计时">
          <InputNumber
            className="w-num"
            min={1} max={60}
            value={Math.round((mem.idle_timeout_sec ?? 300) / 60)}
            onChange={(v) => setMem({ idle_timeout_sec: Math.max(1, v || 5) * 60 })}
          />
          <span className="sf-unit">分钟</span>
        </SettingRow>
        <SettingRow label="画面文字识别" hint="需要本地识别引擎 RapidOCR（截图 OCR 页可一键安装）">
          <FieldSwitch
            checked={mem.ocr_enabled !== false}
            onChange={(v) => setMem({ ocr_enabled: v })}
            note="关闭后仍记录画面与窗口标题，按标题搜索；引擎缺失时自动降级为该模式"
          />
        </SettingRow>
        <SettingRow label="全屏游戏跳过" hint="前台是全屏窗口或游戏平台（Steam / Epic / WeGame 等）进程时，该帧不做识别">
          <FieldSwitch
            checked={mem.ocr_game_skip !== false}
            onChange={(v) => setMem({ ocr_game_skip: v })}
            note="画面照存、窗口标题照搜，只是跳过文字识别——避免打游戏时后台持续占用多核"
          />
        </SettingRow>
      </SettingRows>

      <GroupHead title="保留策略" desc="图片更占空间所以单独设；行与识别文字到期后整体删除" />
      <SettingRows>
        <SettingRow label="画面保留">
          <InputNumber
            className="w-num"
            min={1} max={90}
            value={mem.image_keep_days ?? 1}
            onChange={(v) => setMem({ image_keep_days: v })}
          />
          <span className="sf-unit">天</span>
        </SettingRow>
        <SettingRow label="文字记录保留">
          <InputNumber
            className="w-num"
            min={1} max={3650}
            value={mem.text_keep_days ?? 1}
            onChange={(v) => setMem({ text_keep_days: v })}
          />
          <span className="sf-unit">天</span>
        </SettingRow>
        <SettingRow label="时间记录保留">
          <InputNumber
            className="w-num"
            min={1} max={3650}
            value={mem.activity_keep_days ?? 1}
            onChange={(v) => setMem({ activity_keep_days: v })}
          />
          <span className="sf-unit">天</span>
        </SettingRow>
        <SettingRow label="排除应用" hint="按前台进程名匹配。采集所有屏幕时，其他屏幕仍可能显示排除应用">
          <Select
            mode="tags"
            className="w-full"
            placeholder="例如 1password、银行客户端、vault"
            value={mem.excluded_apps ?? []}
            onChange={(v) => setMem({ excluded_apps: v })}
            open={false}
            tokenSeparators={[',', ' ', ';']}
          />
        </SettingRow>
      </SettingRows>

      <GroupHead title="高级" desc="存档画质与去重灵敏度，默认值适合大多数屏幕" />
      <SettingRows>
        <SettingRow label="存档宽度" hint="宽度上限，超过按比例缩小（影响清晰度与占用）">
          <InputNumber
            className="w-num"
            min={960} max={3840} step={120}
            value={mem.max_width ?? 1680}
            onChange={(v) => setMem({ max_width: v })}
          />
          <span className="sf-unit">px</span>
        </SettingRow>
        <SettingRow label="JPEG 画质">
          <InputNumber
            className="w-num"
            min={30} max={85}
            value={mem.jpeg_quality ?? 45}
            onChange={(v) => setMem({ jpeg_quality: v })}
          />
        </SettingRow>
        <SettingRow label="去重灵敏度" hint="感知距离阈值：越大越容易判定「画面没变」而跳过存档">
          <InputNumber
            className="w-num"
            min={0} max={16}
            value={mem.dedupe_threshold ?? 4}
            onChange={(v) => setMem({ dedupe_threshold: v })}
          />
        </SettingRow>
        <SettingRow label="前台采样间隔" hint="每隔这么久记录一次前台应用与窗口标题">
          <span className="sf-unit">每</span>
          <InputNumber
            className="w-num"
            min={2} max={300}
            value={mem.activity_interval_sec ?? 120}
            onChange={(v) => setMem({ activity_interval_sec: v })}
          />
          <span className="sf-unit">秒</span>
        </SettingRow>
        <SettingRow label="隐私说明">
          <div className="sf-note">
            所有画面与时间数据仅保存在本机数据目录，不参与云同步；需要临时停下时用「屏幕记忆」页的暂停按钮，暂停状态对应本行「屏幕截存」开关
          </div>
        </SettingRow>
      </SettingRows>
    </div>
  );
}
