import React from 'react';
import { Button, Input, Segmented } from 'antd';
import {
  FolderOpenOutlined, PlayCircleOutlined, SaveOutlined, StopOutlined,
} from '@ant-design/icons';
import PresetsBar from './PresetsBar.jsx';
import ParamsPanel from '../params/index.jsx';
import { describeImageResult } from '../utils/processUtils.js';

/**
 * 右侧专注参数坞：工具状态、预设快捷栏、参数面板、应用/保存操作与输出目录选择。
 */
export default function ImageInspector({
  toolMeta,
  lastResult,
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
  unsavedCount,
  selectedCount,
  appliesFocused,
  applyScope,
  saveScope,
  saveCount,
  previewSample,
  directExport,
  setApplyScope,
  targetsCount,
  dataDir,
  targetDir,
  setTargetDir,
  pickFolder,
}) {
  const showScope = !isMerge && itemsCount > 1;
  const applyLabel = applyScope === 'all' ? `应用到全部 ${targetsCount} 张`
    : applyScope === 'selected' ? (targetsCount ? `应用到选中 ${targetsCount} 张` : '请先勾选图片')
      : '应用到当前图片';
  const status = lastResult ? describeImageResult(lastResult)
    : itemsCount ? { tone: 'muted', text: `${itemsCount} 张待处理` } : null;
  const saveLabel = saveScope === 'all' ? `全部 ${saveCount} 张`
    : saveScope === 'selected' ? `已选 ${saveCount} 张` : '当前图';
  return (
    <aside className="img-inspector">
      <div className="img-tools-dock-head">
        <span className="dock-tool">{toolMeta?.label}</span>
        <div className="spacer" />
        {status && <span className={`dock-status ${status.tone}`} title={status.detail}>{status.text}</span>}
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
        {showScope && (
          <div className="img-apply-scope">
            <span>{appliesFocused ? '保存范围' : '处理与保存范围'}</span>
            <Segmented
              block
              aria-label="图片处理与保存范围"
              value={saveScope}
              disabled={busy}
              onChange={setApplyScope}
              options={[
                { label: '当前', value: 'current' },
                { label: `已选 ${selectedCount}`, value: 'selected' },
                { label: `全部 ${itemsCount}`, value: 'all' },
              ]}
            />
          </div>
        )}
        <div className="dock-actions">
          <Button
            type="primary"
            block
            icon={busy ? <StopOutlined /> : <PlayCircleOutlined />}
            loading={busy}
            disabled={!itemsCount || (isMerge ? savingResults : !targetsCount)}
            onClick={runCurrent}
          >
            {isMerge ? '合并并保存' : applyLabel}
          </Button>
          {!isMerge && (
            <div className="img-save-row">
              <Button
                block
                icon={<SaveOutlined />}
                disabled={busy || savingResults || !saveCount}
                type="default"
                className={hasUnsaved ? 'img-btn-unsaved' : ''}
                onClick={() => saveAiResults()}
                title={`保存${saveLabel}到目录 (Ctrl+S)`}
              >
                保存{saveLabel}到目录
              </Button>
              <Button disabled={busy || savingResults || !saveCount} title={`打包${saveLabel}`}
                onClick={() => saveAiResults('zip')}>打包 ZIP</Button>
            </div>
          )}
          {previewSample && (
            <div className="img-save-row">
              <Button disabled={busy || !itemsCount} onClick={previewSample}>预览一张</Button>
              <Button disabled={busy || savingResults || !saveCount} onClick={directExport}
                title={`用当前压缩参数直接导出${saveLabel}`}>压缩并保存{saveLabel}</Button>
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
            ? '合并结果写入上方目录，可在导出详情打开'
            : appliesFocused ? '选区或笔画应用到当前图片'
              : showScope ? '勾选缩略图可处理其中几张 · Ctrl+Z 撤回' : 'Ctrl+Z 撤回 · Ctrl+S 保存'}
        </div>
        {itemsCount > 0 && <div className="dock-hint">草稿保留 24 小时 · 未导出 {unsavedCount} 张</div>}
      </div>
    </aside>
  );
}
