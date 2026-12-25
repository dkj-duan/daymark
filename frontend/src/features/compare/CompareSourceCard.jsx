import React, { useState } from 'react';
import { App as AntApp, Button, Input, Tooltip } from 'antd';
import {
  ClearOutlined, CodeOutlined, FileTextOutlined, FolderOpenOutlined,
  PictureOutlined, SnippetsOutlined,
} from '@ant-design/icons';
import { baseName, fileUrl, textStats } from './compareUtils.js';

/** 单个 A/B 源输入卡：
 *  - 文本模式：直接可输入/粘贴（不再被大上传遮罩挡住），支持拖放、载入文件、粘贴剪贴板、JSON 格式化
 *  - 图片模式：缩略预览 + 像素尺寸读取 + 拖拽更换
 *  - 文件夹模式：路径输入 + 选择文件夹热区 */
export default function CompareSourceCard({
  side, mode, src, setSrc, peek, dragActive,
  onDragActive, onDropFile, onPickFile, onPickFolder, onClear, onRunShortcut,
}) {
  const { message } = AntApp.useApp();
  const [imgDims, setImgDims] = useState(null);
  const stats = textStats(src.text);

  const pasteFromClipboard = async () => {
    try {
      const txt = await navigator.clipboard.readText();
      if (!txt) { message.info('剪贴板里没有文字'); return; }
      setSrc({ text: txt, path: '', name: '' });
    } catch {
      message.warning('无法读取剪贴板，请直接按 Ctrl+V 粘贴');
    }
  };

  const formatJson = () => {
    if (!src.text?.trim()) return;
    try {
      const parsed = JSON.parse(src.text);
      setSrc((prev) => ({ ...prev, text: JSON.stringify(parsed, null, 2) }));
      message.success(`${side} 侧已格式化为标准 JSON`);
    } catch {
      message.warning(`${side} 侧内容不是合法 JSON`);
    }
  };

  const labelText = src.path
    ? (src.name || baseName(src.path))
    : (src.name || (mode === 'dir' ? '未选择文件夹' : mode === 'image' ? '未选择图片' : (side === 'A' ? '原内容（直接输入或粘贴）' : '新内容（直接输入或粘贴）')));

  const isJsonLike = mode === 'text' && !src.path && /^\s*[{[]/.test(src.text || '');

  return (
    <section
      className={`cmp-card side-${side.toLowerCase()}${dragActive ? ' drag' : ''}`}
      onDragOver={(e) => { e.preventDefault(); onDragActive(side); }}
      onDragLeave={(e) => {
        if (e.currentTarget.contains(e.relatedTarget)) return;
        onDragActive(null);
      }}
      onDrop={(e) => {
        e.preventDefault();
        onDragActive(null);
        const f = e.dataTransfer.files && e.dataTransfer.files[0];
        if (f) onDropFile(side, f);
      }}
    >
      <header className="cmp-card-head">
        <span className="cmp-badge">{side}</span>
        <span className="cmp-name" title={src.path || labelText}>{labelText}</span>
        <div className="spacer" />
        {mode === 'text' && !src.path && (
          <>
            <Tooltip title="从剪贴板粘贴文本">
              <Button size="small" type="text" icon={<SnippetsOutlined />} onClick={pasteFromClipboard}>
                粘贴
              </Button>
            </Tooltip>
            {isJsonLike && (
              <Tooltip title="格式化 JSON 便于逐行对比">
                <Button size="small" type="text" icon={<CodeOutlined />} onClick={formatJson}>
                  格式化
                </Button>
              </Tooltip>
            )}
          </>
        )}
        {mode === 'text' && (
          <Tooltip title="载入本地文本、代码或 docx / xlsx / pptx / pdf">
            <Button size="small" type="text" icon={<FileTextOutlined />} onClick={() => onPickFile(side)}>
              载入文件
            </Button>
          </Tooltip>
        )}
        {mode === 'image' && (
          <Button size="small" type="text" icon={<FolderOpenOutlined />} onClick={() => onPickFile(side)}>
            {src.path ? '更换图片' : '选择图片'}
          </Button>
        )}
        {mode === 'dir' && (
          <Button size="small" type="text" icon={<FolderOpenOutlined />} onClick={() => onPickFolder(side)}>
            选择文件夹
          </Button>
        )}
        {(src.path || src.text) && (
          <Tooltip title={`清空 ${side} 侧`}>
            <Button size="small" type="text" danger icon={<ClearOutlined />} onClick={() => onClear(side)} />
          </Tooltip>
        )}
      </header>

      {mode === 'dir' ? (
        <div className="cmp-dir-pick">
          <Input
            value={src.path}
            placeholder="粘贴文件夹绝对路径，或点击下方选择…"
            onChange={(e) => setSrc({ text: '', path: e.target.value, name: baseName(e.target.value) })}
            allowClear
          />
          {src.path ? (
            <div className="cmp-loaded">
              <FolderOpenOutlined className="icon" />
              <div className="meta">
                <div className="fn">{src.name || baseName(src.path) || src.path}</div>
                <div className="sub" title={src.path}>{src.path}</div>
              </div>
            </div>
          ) : (
            <div className="cmp-upload" onClick={() => onPickFolder(side)}>
              <FolderOpenOutlined className="icon" />
              <div className="t1">点击选择文件夹</div>
              <div className="t2">自动比对目录树中的内容差异与独有文件</div>
            </div>
          )}
        </div>
      ) : mode === 'image' ? (
        src.path ? (
          <div className="cmp-img-slot has">
            <img
              src={fileUrl(src.path)}
              alt={src.name}
              onLoad={(e) => setImgDims(`${e.currentTarget.naturalWidth} × ${e.currentTarget.naturalHeight}`)}
            />
            <div className="cmp-img-bar">
              <span title={src.path}>{src.name}</span>
              {imgDims && <em>{imgDims}</em>}
            </div>
          </div>
        ) : (
          <div className="cmp-upload" onClick={() => onPickFile(side)}>
            <PictureOutlined className="icon" />
            <div className="t1">点击选择，或把图片拖到这里</div>
            <div className="t2">支持 png / jpg / webp / gif / bmp</div>
          </div>
        )
      ) : src.path ? (
        peek?.status === 'ok' ? (
          <>
            <div className="cmp-peek">{peek.text || '（空文件）'}</div>
            <footer className="cmp-card-foot">
              <span title={src.path}>
                {peek.truncated
                  ? `预览前 ${peek.shown_lines} 行（共 ${peek.total_lines} 行）`
                  : `共 ${peek.total_lines} 行 · 文件模式`}
              </span>
              {!peek.truncated && (
                <button
                  type="button"
                  className="cmp-foot-link"
                  onClick={() => setSrc({ text: peek.text || '', path: '', name: src.name })}
                >
                  转为可编辑文本
                </button>
              )}
            </footer>
          </>
        ) : (
          <div className="cmp-loaded">
            <FileTextOutlined className="icon" />
            <div className="meta">
              <div className="fn">{src.name}</div>
              <div className={`sub${peek?.status === 'err' ? ' err' : ''}`}>
                {peek?.status === 'err' ? peek.error : '正在解析文件内容预览…'}
              </div>
            </div>
          </div>
        )
      ) : (
        <>
          <textarea
            className="cmp-editor"
            value={src.text}
            spellCheck={false}
            placeholder={`直接在此输入或粘贴${side === 'A' ? '原' : '新'}内容，也可把文本 / 代码 / Office / PDF 文件拖入此卡片…\n\n快捷键：Ctrl+Enter 立即开始对比`}
            onChange={(e) => setSrc((prev) => ({ ...prev, text: e.target.value }))}
            onKeyDown={(e) => {
              if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
                e.preventDefault();
                onRunShortcut?.();
              }
            }}
          />
          <footer className="cmp-card-foot">
            <span>{stats.lines} 行 · {stats.chars} 字符</span>
            <span className="cmp-foot-hint">支持拖入文件 · Ctrl+Enter 对比</span>
          </footer>
        </>
      )}

      {dragActive && (
        <div className="cmp-drop-mask">
          <span>松开文件以载入 {side} 侧</span>
        </div>
      )}
    </section>
  );
}
