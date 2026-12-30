import React from 'react';
import { Button, Input } from 'antd';
import {
  FolderOpenOutlined, PlayCircleOutlined, SaveOutlined, StopOutlined,
} from '@ant-design/icons';
import PresetsBar from './PresetsBar.jsx';
import ParamsPanel from '../params/index.jsx';

/**
 * 右侧专注参数坞：工具状态、预设快捷栏、参数面板、应用/保存操作与输出目录选择。
 */
export default function ImageInspector({
  toolMeta,
  lastResult,
  okCount,
  failCount,
  itemsCount,
  activePreset,
  applyPreset,
  paramsProps,
  busy,
  isMerge,
  runCurrent,
  savingResults,
  hasUnsaved,
  saveAiResults,
  dataDir,
  targetDir,
  setTargetDir,
  pickFolder,
}) {
  return (
    <aside className="img-inspector">
      <div className="img-tools-dock-head">
        <span className="dock-tool">{toolMeta?.label}</span>
        <div className="spacer" />
        <span className="dock-status">
          {lastResult
            ? (
              <>
                <b>{lastResult.stepLabel || '已完成'}</b>
                {lastResult.failed ? <em className="fail"> · 失败 {lastResult.failed}</em> : null}
                {lastResult.saved === false && <em className="unsaved">未保存</em>}
                {lastResult.saved === true && <em className="saved">已保存</em>}
              </>
            )
            : (
              <>
                {okCount > 0 && <span className="ok">{okCount} 已应用</span>}
                {failCount > 0 && <span className="fail">{failCount} 失败</span>}
                {!okCount && !failCount && <span className="muted">{itemsCount} 张待处理</span>}
              </>
            )}
        </span>
      </div>
      {activePreset.length > 0 && (
        <div className="img-presets-row">
          <PresetsBar activePreset={activePreset} applyPreset={applyPreset} />
        </div>
      )}
      <div className="img-tools-dock-body">
        <ParamsPanel {...paramsProps} />
      </div>
      <div className="img-tools-dock-foot">
        <div className="dock-actions">
          <Button
            type="primary"
            block
            icon={busy ? <StopOutlined /> : <PlayCircleOutlined />}
            loading={busy}
            disabled={!itemsCount}
            onClick={runCurrent}
          >
            {isMerge ? '合并并保存' : `应用「${toolMeta?.label || '效果'}」`}
          </Button>
          {!isMerge && (
            <div className="img-save-row">
              <Button
                block
                icon={<SaveOutlined />}
                loading={savingResults}
                disabled={!itemsCount}
                type="default"
                className={hasUnsaved ? 'img-btn-unsaved' : ''}
                onClick={saveAiResults}
                title="保存当前画布全部图片到下方目录 (Ctrl+S)"
              >
                {hasUnsaved ? '保存修改到目录' : '保存到目录'}
              </Button>
            </div>
          )}
        </div>
        <div className="img-tools-folder">
          <Input
            size="small"
            placeholder={dataDir ? `${dataDir}/images` : '默认数据目录/images'}
            value={targetDir}
            onChange={(e) => setTargetDir(e.target.value)}
            style={{ width: '100%' }}
            title={dataDir ? `数据目录：${dataDir}` : '默认保存到软件数据目录'}
          />
          <Button
            size="small"
            icon={<FolderOpenOutlined />}
            onClick={pickFolder}
            title="选择文件夹（留空则存数据目录）"
          />
        </div>
        <div className="dock-hint">
          {isMerge
            ? '合并后直接写入上方目录并打开文件夹'
            : 'Enter 应用到画布（可多步叠加）· Ctrl+Z 撤回 · Ctrl+S 保存'}
        </div>
      </div>
    </aside>
  );
}
