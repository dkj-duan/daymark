import React from 'react';
import { Select } from 'antd';
import { HistoryOutlined } from '@ant-design/icons';
import { FieldSwitch, PanelHead, PresetNumber, SettingTile, SettingsSection } from '../fields.jsx';

export default function MemoryPanel({ mem, setMem }) {
  return (
    <div className="set-panel card">
      <PanelHead
        icon={<HistoryOutlined />}
        color="ico-blue"
        title="屏幕记忆与时间追踪"
        desc="后台截存画面、识别文字、统计前台应用；所有数据只存本机"
      />
      <SettingsSection title="采集方式" description="按需启用屏幕存档与前台应用统计，数据只保存在本机">
        <SettingTile label="屏幕截存" description="画面变化时压缩存档，可全文搜索">
          <FieldSwitch
            checked={!!mem.screen_enabled}
            onChange={(v) => setMem({ screen_enabled: v })}
            note="可在「屏幕记忆」页面一键暂停或清空；空闲（无键鼠输入）期间自动跳过"
          />
        </SettingTile>
        <SettingTile label="截屏范围" description="仅当前窗口可避免其他屏幕的内容入画">
          <Select className="w-md" value={mem.capture_scope ?? 'desktop'}
            onChange={(value) => setMem({ capture_scope: value })}
            options={[{ value: 'desktop', label: '所有屏幕' }, { value: 'window', label: '仅当前窗口' }]} />
        </SettingTile>
        <SettingTile label="时间追踪" description="记录前台应用与窗口标题，生成每日时间分布">
          <FieldSwitch
            checked={!!mem.activity_enabled}
            onChange={(v) => setMem({ activity_enabled: v })}
            note="时间分布会自动写进日报与周报；不截屏、只记应用名和标题"
          />
        </SettingTile>
        <SettingTile label="截屏间隔" description="画面未变化时会自动跳过">
          <PresetNumber value={mem.interval_sec ?? 120} min={2} max={300} suffix="秒"
            options={[[10, '10 秒'], [30, '30 秒'], [60, '1 分钟'], [120, '2 分钟'],
              [180, '3 分钟'], [300, '5 分钟']].map(([value, label]) => ({ value, label }))}
            onChange={(value) => setMem({ interval_sec: value })} />
        </SettingTile>
        <SettingTile label="空闲判定" description="无键鼠输入超过该时长后暂停截屏与计时">
          <PresetNumber value={Math.round((mem.idle_timeout_sec ?? 300) / 60)}
            min={1} max={60} suffix="分钟"
            options={[1, 3, 5, 10, 15, 30, 60].map((minutes) => ({
              value: minutes, label: `${minutes} 分钟`,
            }))}
            onChange={(value) => setMem({ idle_timeout_sec: Math.max(1, value) * 60 })} />
        </SettingTile>
        <SettingTile label="画面文字识别" description="需要本地 RapidOCR 引擎；缺少时可在截图 OCR 页安装">
          <FieldSwitch
            checked={mem.ocr_enabled !== false}
            onChange={(v) => setMem({ ocr_enabled: v })}
            note="关闭后仍记录画面与窗口标题，按标题搜索；引擎缺失时自动降级为该模式"
          />
        </SettingTile>
        <SettingTile label="全屏游戏跳过" description="游戏期间继续存画面和标题，但跳过文字识别">
          <FieldSwitch
            checked={mem.ocr_game_skip !== false}
            onChange={(v) => setMem({ ocr_game_skip: v })}
            note="画面照存、窗口标题照搜，只是跳过文字识别——避免打游戏时后台持续占用多核"
          />
        </SettingTile>
      </SettingsSection>

      <SettingsSection title="自动清理" description="图片占用较大，保留期限可单独设置；到期数据自动清理">
        <SettingTile label="画面保留">
          <PresetNumber value={mem.image_keep_days ?? 1} min={1} max={90} suffix="天"
            options={[1, 3, 7, 14, 30, 60, 90].map((days) => ({
              value: days, label: `${days} 天`,
            }))}
            onChange={(value) => setMem({ image_keep_days: value })} />
        </SettingTile>
        <SettingTile label="文字记录保留">
          <PresetNumber value={mem.text_keep_days ?? 1} min={1} max={3650} suffix="天"
            options={[[1, '1 天'], [7, '7 天'], [14, '14 天'], [30, '30 天'],
              [90, '90 天'], [180, '半年'], [365, '1 年'], [1095, '3 年']]
              .map(([value, label]) => ({ value, label }))}
            onChange={(value) => setMem({ text_keep_days: value })} />
        </SettingTile>
        <SettingTile label="时间记录保留">
          <PresetNumber value={mem.activity_keep_days ?? 1} min={1} max={3650} suffix="天"
            options={[[1, '1 天'], [7, '7 天'], [14, '14 天'], [30, '30 天'],
              [90, '90 天'], [180, '半年'], [365, '1 年'], [1095, '3 年']]
              .map(([value, label]) => ({ value, label }))}
            onChange={(value) => setMem({ activity_keep_days: value })} />
        </SettingTile>
        <SettingTile label="排除应用" description="按前台进程名匹配；所有屏幕模式下其他屏幕仍可能显示该应用" wide>
          <Select
            mode="tags"
            className="w-full"
            placeholder="例如 1password、银行客户端、vault"
            value={mem.excluded_apps ?? []}
            onChange={(v) => setMem({ excluded_apps: v })}
            open={false}
            tokenSeparators={[',', ' ', ';']}
          />
        </SettingTile>
      </SettingsSection>

      <SettingsSection title="画面质量与性能" description="默认值适合大多数屏幕，可在清晰度和磁盘占用间调整">
        <SettingTile label="存档宽度" description="超过宽度上限时按比例缩小">
          <PresetNumber value={mem.max_width ?? 1680} min={960} max={3840} step={120} suffix="px"
            options={[1280, 1440, 1680, 1920, 2560, 3840].map((width) => ({
              value: width, label: `${width} px`,
            }))}
            onChange={(value) => setMem({ max_width: value })} />
        </SettingTile>
        <SettingTile label="JPEG 画质">
          <PresetNumber value={mem.jpeg_quality ?? 45} min={30} max={85} suffix="%"
            options={[35, 45, 55, 65, 75, 85].map((quality) => ({
              value: quality, label: `${quality}%`,
            }))}
            onChange={(value) => setMem({ jpeg_quality: value })} />
        </SettingTile>
        <SettingTile label="去重灵敏度" description="数值越大，越容易判定画面未变化并跳过存档">
          <PresetNumber value={mem.dedupe_threshold ?? 4} min={0} max={16}
            options={[0, 2, 4, 6, 8, 12, 16].map((threshold) => ({
              value: threshold, label: String(threshold),
            }))}
            onChange={(value) => setMem({ dedupe_threshold: value })} />
        </SettingTile>
        <SettingTile label="前台采样间隔" description="记录前台应用和窗口标题的频率">
          <PresetNumber value={mem.activity_interval_sec ?? 120} min={2} max={300} suffix="秒"
            options={[[10, '10 秒'], [30, '30 秒'], [60, '1 分钟'], [120, '2 分钟'],
              [180, '3 分钟'], [300, '5 分钟']].map(([value, label]) => ({ value, label }))}
            onChange={(value) => setMem({ activity_interval_sec: value })} />
        </SettingTile>
        <SettingTile label="隐私" description="所有画面与时间数据仅保存在本机数据目录，不参与云同步；需要临时停下时可在屏幕记忆页暂停" wide>
          <div className="sf-note">
            暂停状态对应上方“屏幕截存”开关。
          </div>
        </SettingTile>
      </SettingsSection>
    </div>
  );
}
