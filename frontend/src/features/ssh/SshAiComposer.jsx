/* SSH 助手的多行输入和上下文工具（统一日迹 AI 输入舱视觉：上方上下文/附件条 + 输入区 + 底部圆角图标发送舱）。 */
import React, { useRef, useState } from 'react';
import { Button, Checkbox, Input, Modal, Popover, Tooltip } from 'antd';
import {
  ArrowUpOutlined, BorderOutlined, CloseOutlined, CodeOutlined, EyeOutlined,
  FileTextOutlined, LoadingOutlined, PaperClipOutlined, PlusOutlined,
  SelectOutlined, ThunderboltOutlined, UploadOutlined,
} from '@ant-design/icons';
import AiContextPicker from '../../components/AiContextPicker.jsx';
import PromptSnippetPicker from '../../components/PromptSnippetPicker.jsx';
import { AI_ATTACHMENT_ACCEPT, clipboardFilesFromEvent } from '../../lib/aiAttachments.js';

function ComposerAttachment({ label, title, icon, onRemove }) {
  return (
    <span className="ssh-ai-attachment">
      {icon}<span title={title || label}>{label}</span>
      <button type="button" title="移除" aria-label={`移除${label}`} onClick={onRemove}><CloseOutlined /></button>
    </span>
  );
}

function ContextPicker({ enabled, attached, onChange, onQuote, onPickLocal, onClose }) {
  const [fileName, setFileName] = useState(attached.file);
  const attachFile = () => {
    const path = fileName.trim();
    if (!path) return;
    onChange.file(path);
    onClose();
  };
  return (
    <div className="ssh-ai-context-picker" onKeyDown={(event) => {
      if (event.key === 'Escape' && !event.nativeEvent.isComposing) { event.stopPropagation(); onClose(); }
    }}>
      <strong>本地图片 / 文件</strong>
      <Button size="small" icon={<UploadOutlined />} block
        onClick={() => { onClose(); onPickLocal?.(); }}>
        选择本地图片或文档…
      </Button>
      <span className="ssh-ai-ctx-hint">支持 PNG/JPG/WebP 截图与日志/代码/PDF/Office，也可直接 Ctrl+V 粘贴或拖入</span>
      <div className="ssh-ai-ctx-sep" />
      <strong>终端与远端上下文</strong>
      <Checkbox disabled={!enabled} checked={attached.screen} onChange={(event) => onChange.screen(event.target.checked)}>
        终端最近输出
      </Checkbox>
      <Checkbox disabled={!enabled} checked={attached.snapshot} onChange={(event) => onChange.snapshot(event.target.checked)}>
        体检快照
      </Checkbox>
      <Button disabled={!enabled} size="small" type="text" icon={<SelectOutlined />}
        onClick={() => { onClose(); onQuote(); }}>引用终端选区</Button>
      <label htmlFor="ssh-ai-attachment-path">远端文件路径</label>
      <div className="ssh-ai-filepop">
        <Input id="ssh-ai-attachment-path" size="small" disabled={!enabled} value={fileName}
          placeholder="/var/log/example.log" onChange={(event) => setFileName(event.target.value)}
          onPressEnter={attachFile} />
        <Button size="small" disabled={!enabled || !fileName.trim()} onClick={attachFile}>附加</Button>
      </div>
    </div>
  );
}

export default function SshAiComposer({ inputRef, value, onInput, onSend, onStop, busy, disabled,
  connected, attached, onChange, onQuote, preview, onPreview,
  localAtts = [], extracting = false, onAddFiles, onRemoveAtt }) {
  const [pickerOpen, setPickerOpen] = useState(false);
  const [previewOpen, setPreviewOpen] = useState(false);
  const [dragging, setDragging] = useState(false);
  const [imgPreview, setImgPreview] = useState(null);
  const fileInputRef = useRef(null);
  const composing = useRef(false);
  const ready = !busy && !disabled && !extracting && (!!value.trim() || localAtts.length > 0);
  const send = () => { if (ready) onSend(); };
  const fileLabel = attached.file.split('/').filter(Boolean).pop() || attached.file;
  const showStrip = connected || localAtts.length > 0 || extracting;

  const handlePaste = (event) => {
    const files = clipboardFilesFromEvent(event);
    if (!files.length) return;
    event.preventDefault();
    onAddFiles?.(files);
  };

  return (
    <div className="ssh-ai-input">
      <form
        className={`ssh-ai-composer${dragging ? ' is-drag' : ''}`}
        onSubmit={(event) => { event.preventDefault(); send(); }}
        onDragOver={(event) => {
          if (Array.from(event.dataTransfer?.types || []).includes('Files')) {
            event.preventDefault();
            event.stopPropagation();
            setDragging(true);
          }
        }}
        onDragLeave={() => setDragging(false)}
        onDrop={(event) => {
          if (event.dataTransfer?.files?.length) {
            event.preventDefault();
            event.stopPropagation();
            setDragging(false);
            onAddFiles?.(event.dataTransfer.files);
          }
        }}
      >
        {showStrip && (
          <div className="ssh-ai-attachments" aria-label="本次附带的上下文">
            {connected && (
              <>
                <button type="button" className={`ssh-ai-ctx-chip${attached.screen ? ' is-on' : ''}`}
                  aria-label={attached.screen ? '移除终端输出' : '附带终端输出'}
                  onClick={() => onChange.screen(!attached.screen)}>
                  {attached.screen ? <CodeOutlined /> : <PlusOutlined />}
                  <span>{attached.screen ? '附带终端输出' : '未附带终端输出'}</span>
                </button>
                {attached.snapshot && <ComposerAttachment label="体检快照" icon={<ThunderboltOutlined />} onRemove={() => onChange.snapshot(false)} />}
                {attached.file && <ComposerAttachment label={fileLabel} title={attached.file} icon={<FileTextOutlined />} onRemove={() => onChange.file('')} />}
              </>
            )}
            {localAtts.map((att) => (
              att.kind === 'image' && att.data_url ? (
                <span key={att.id || att.name} className="ssh-ai-attachment is-img">
                  <button
                    type="button"
                    className="ssh-ai-att-thumb-btn"
                    title={`点击放大预览：${att.name}${att.ocr_text ? '（已提取 OCR 文字）' : ''}`}
                    onClick={() => setImgPreview(att)}
                  >
                    <img src={att.data_url} alt={att.name} className="ssh-ai-att-thumb" />
                    <span className="ssh-ai-att-label">{att.name}</span>
                  </button>
                  <button type="button" title="移除" aria-label={`移除${att.name}`}
                    onClick={() => onRemoveAtt?.(att.id || att.name)}><CloseOutlined /></button>
                </span>
              ) : (
                <ComposerAttachment
                  key={att.id || att.name}
                  label={att.name}
                  title={`${att.name}${att.chars ? `（${att.chars} 字）` : ''}`}
                  icon={<PaperClipOutlined />}
                  onRemove={() => onRemoveAtt?.(att.id || att.name)}
                />
              )
            ))}
            {extracting && (
              <span className="ssh-ai-attachment is-loading">
                <LoadingOutlined spin /><span>正在解析附件…</span>
              </span>
            )}
          </div>
        )}

        <textarea ref={inputRef} rows={2} value={value} disabled={disabled}
          aria-label="向 AI 运维助手提问"
          placeholder={disabled ? '配置 AI 后即可提问' : '描述问题，或 Ctrl+V 粘贴截图 / 拖入文件…（Enter 发送）'}
          onChange={(event) => onInput(event.target.value)}
          onPaste={handlePaste}
          onCompositionStart={() => { composing.current = true; }}
          onCompositionEnd={() => { composing.current = false; }}
          onKeyDown={(event) => {
            if (composing.current || event.nativeEvent.isComposing || event.keyCode === 229) {
              if (event.key === 'Escape') event.stopPropagation();
              return;
            }
            if (event.key !== 'Enter' || event.shiftKey) return;
            event.preventDefault();
            if (!event.repeat) send();
          }} />

        <input
          ref={fileInputRef}
          type="file"
          hidden
          multiple
          accept={AI_ATTACHMENT_ACCEPT}
          onChange={(event) => {
            if (event.target.files?.length) onAddFiles?.(event.target.files);
            event.target.value = '';
          }}
        />

        <div className="ssh-ai-composer-actions">
          <div className="ssh-ai-composer-l">
            <Popover trigger="click" placement="topLeft" open={pickerOpen} onOpenChange={setPickerOpen} destroyOnHidden
              content={<ContextPicker enabled={connected} attached={attached} onChange={onChange}
                onQuote={onQuote}
                onPickLocal={() => fileInputRef.current?.click()}
                onClose={() => setPickerOpen(false)} />}>
              <Tooltip title="添加本地图片/文件或终端上下文">
                <button type="button" className="ssh-ai-ico-btn" disabled={disabled}
                  aria-label="添加上下文与附件" aria-expanded={pickerOpen}>
                  <PaperClipOutlined />
                </button>
              </Tooltip>
            </Popover>
            <Popover trigger="click" placement="topLeft" open={previewOpen}
              onOpenChange={(next) => { setPreviewOpen(next); if (next) onPreview(); }}
              content={<div onKeyDown={(event) => {
                if (event.key === 'Escape') { event.stopPropagation(); setPreviewOpen(false); }
              }}>{preview}</div>}>
              <Tooltip title="预览当前发送给 AI 的终端上下文">
                <button type="button" className="ssh-ai-ico-btn" disabled={!connected}
                  aria-label="预览上下文" aria-expanded={previewOpen}>
                  <EyeOutlined />
                </button>
              </Tooltip>
            </Popover>
            <AiContextPicker
              size="small"
              label="@ 引用"
              onInsert={(ctx) => onInput(`${value ? `${value}\n\n` : ''}${ctx}`)}
            />
            <PromptSnippetPicker
              size="small"
              label="模板"
              onInsert={(txt) => onInput(`${value ? `${value}\n\n` : ''}${txt}`)}
            />
          </div>
          <div className="ssh-ai-composer-r">
            {busy && onStop ? (
              <Tooltip title="立即停止 AI 协作并接管终端">
                <button type="button" className="ssh-ai-send is-stop"
                  onClick={onStop} aria-label="停止协作">
                  <BorderOutlined />
                </button>
              </Tooltip>
            ) : (
              <Tooltip title="发送（Enter）">
                <button type="submit" className="ssh-ai-send"
                  disabled={!ready} aria-label="发送提问">
                  {busy ? <LoadingOutlined spin /> : <ArrowUpOutlined />}
                </button>
              </Tooltip>
            )}
          </div>
        </div>
      </form>
      <Modal
        open={!!imgPreview}
        onCancel={() => setImgPreview(null)}
        footer={null}
        title={imgPreview ? `${imgPreview.name}${imgPreview.width ? ` (${imgPreview.width}×${imgPreview.height})` : ''}` : ''}
        width={760}
        centered
      >
        {imgPreview && (
          <div className="ssh-ai-img-modal">
            <img src={imgPreview.data_url} alt={imgPreview.name} />
            {imgPreview.ocr_text && (
              <details className="ssh-ai-img-ocr">
                <summary>本机 OCR 识别参考（{imgPreview.ocr_text.length} 字）</summary>
                <pre>{imgPreview.ocr_text}</pre>
              </details>
            )}
          </div>
        )}
      </Modal>
    </div>
  );
}
