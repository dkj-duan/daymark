import React from 'react';
import { Select } from 'antd';
import { HistoryOutlined } from '@ant-design/icons';
import { FieldSwitch, GroupHead, PanelHead, PresetNumber, SettingRow, SettingRows } from '../fields.jsx';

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
          <PresetNumber value={mem.interval_sec ?? 120} min={2} max={300} suffix="秒"
            options={[[10, '10 秒'], [30, '30 秒'], [60, '1 分钟'], [120, '2 分钟'],
              [180, '3 分钟'], [300, '5 分钟']].map(([value, label]) => ({ value, label }))}
            onChange={(value) => setMem({ interval_sec: value })} />
        </SettingRow>
        <SettingRow label="空闲判定" hint="超过该时长无键鼠输入视为离开，不截屏不计时">
          <PresetNumber value={Math.round((mem.idle_timeout_sec ?? 300) / 60)}
            min={1} max={60} suffix="分钟"
            options={[1, 3, 5, 10, 15, 30, 60].map((minutes) => ({
              value: minutes, label: `${minutes} 分钟`,
            }))}
            onChange={(value) => setMem({ idle_timeout_sec: Math.max(1, value) * 60 })} />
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
          <PresetNumber value={mem.image_keep_days ?? 1} min={1} max={90} suffix="天"
            options={[1, 3, 7, 14, 30, 60, 90].map((days) => ({
              value: days, label: `${days} 天`,
            }))}
            onChange={(value) => setMem({ image_keep_days: value })} />
        </SettingRow>
        <SettingRow label="文字记录保留">
          <PresetNumber value={mem.text_keep_days ?? 1} min={1} max={3650} suffix="天"
            options={[[1, '1 天'], [7, '7 天'], [14, '14 天'], [30, '30 天'],
              [90, '90 天'], [180, '半年'], [365, '1 年'], [1095, '3 年']]
              .map(([value, label]) => ({ value, label }))}
            onChange={(value) => setMem({ text_keep_days: value })} />
        </SettingRow>
        <SettingRow label="时间记录保留">
          <PresetNumber value={mem.activity_keep_days ?? 1} min={1} max={3650} suffix="天"
            options={[[1, '1 天'], [7, '7 天'], [14, '14 天'], [30, '30 天'],
              [90, '90 天'], [180, '半年'], [365, '1 年'], [1095, '3 年']]
              .map(([value, label]) => ({ value, label }))}
            onChange={(value) => setMem({ activity_keep_days: value })} />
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
          <PresetNumber value={mem.max_width ?? 1680} min={960} max={3840} step={120} suffix="px"
            options={[1280, 1440, 1680, 1920, 2560, 3840].map((width) => ({
              value: width, label: `${width} px`,
            }))}
            onChange={(value) => setMem({ max_width: value })} />
        </SettingRow>
        <SettingRow label="JPEG 画质">
          <PresetNumber value={mem.jpeg_quality ?? 45} min={30} max={85} suffix="%"
            options={[35, 45, 55, 65, 75, 85].map((quality) => ({
              value: quality, label: `${quality}%`,
            }))}
            onChange={(value) => setMem({ jpeg_quality: value })} />
        </SettingRow>
        <SettingRow label="去重灵敏度" hint="感知距离阈值：越大越容易判定「画面没变」而跳过存档">
          <PresetNumber value={mem.dedupe_threshold ?? 4} min={0} max={16}
            options={[0, 2, 4, 6, 8, 12, 16].map((threshold) => ({
              value: threshold, label: String(threshold),
            }))}
            onChange={(value) => setMem({ dedupe_threshold: value })} />
        </SettingRow>
        <SettingRow label="前台采样间隔" hint="每隔这么久记录一次前台应用与窗口标题">
          <PresetNumber value={mem.activity_interval_sec ?? 120} min={2} max={300} suffix="秒"
            options={[[10, '10 秒'], [30, '30 秒'], [60, '1 分钟'], [120, '2 分钟'],
              [180, '3 分钟'], [300, '5 分钟']].map(([value, label]) => ({ value, label }))}
            onChange={(value) => setMem({ activity_interval_sec: value })} />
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
