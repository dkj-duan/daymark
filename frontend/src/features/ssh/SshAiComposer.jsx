/* SSH 助手的多行输入和上下文工具。会话与发送逻辑留在 SshAiPanel。 */
import React, { useRef, useState } from 'react';
import { Button, Checkbox, Input, Popover } from 'antd';
import {
  ArrowUpOutlined, CloseOutlined, CodeOutlined, EyeOutlined, FileTextOutlined,
  PaperClipOutlined, PlusOutlined, SelectOutlined, ThunderboltOutlined,
} from '@ant-design/icons';
import AiContextPicker from '../../components/AiContextPicker.jsx';
import PromptSnippetPicker from '../../components/PromptSnippetPicker.jsx';

function ComposerAttachment({ label, title, icon, onRemove }) {
  return (
    <span className="ssh-ai-attachment">
      {icon}<span title={title || label}>{label}</span>
      <button type="button" title="移除" aria-label={`移除${label}`} onClick={onRemove}><CloseOutlined /></button>
    </span>
  );
}

function ContextPicker({ enabled, attached, onChange, onQuote, onClose }) {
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
      <strong>添加上下文</strong>
      <Checkbox disabled={!enabled} checked={attached.screen} onChange={(event) => onChange.screen(event.target.checked)}>
        终端最近输出
      </Checkbox>
      <Checkbox disabled={!enabled} checked={attached.snapshot} onChange={(event) => onChange.snapshot(event.target.checked)}>
        体检快照
      </Checkbox>
      <Button disabled={!enabled} size="small" type="text" icon={<SelectOutlined />}
        onClick={() => { onClose(); onQuote(); }}>引用终端选区</Button>
      <label htmlFor="ssh-ai-attachment-path">远端文件</label>
      <div className="ssh-ai-filepop">
        <Input id="ssh-ai-attachment-path" size="small" disabled={!enabled} value={fileName}
          placeholder="/var/log/example.log" onChange={(event) => setFileName(event.target.value)}
          onPressEnter={attachFile} />
        <Button size="small" disabled={!enabled || !fileName.trim()} onClick={attachFile}>附加</Button>
      </div>
    </div>
  );
}

export default function SshAiComposer({ inputRef, value, onInput, onSend, busy, disabled,
  connected, attached, onChange, onQuote, preview, onPreview }) {
  const [pickerOpen, setPickerOpen] = useState(false);
  const [previewOpen, setPreviewOpen] = useState(false);
  const composing = useRef(false);
  const ready = !busy && !disabled && !!value.trim();
  const send = () => { if (ready) onSend(); };
  const fileLabel = attached.file.split('/').filter(Boolean).pop() || attached.file;
  return (
    <div className="ssh-ai-input">
      <form className="ssh-ai-composer" onSubmit={(event) => { event.preventDefault(); send(); }}>
        <textarea ref={inputRef} rows={2} value={value} disabled={disabled}
          aria-label="向 AI 运维助手提问" placeholder={disabled ? '配置 AI 后即可提问' : '描述遇到的问题…'}
          onChange={(event) => onInput(event.target.value)}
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
        {connected && (
          <div className="ssh-ai-attachments" aria-label="本次附带的上下文">
            <button type="button" className="ssh-ai-attachment ssh-ai-screen-toggle"
              data-attached={attached.screen} aria-label={attached.screen ? '移除终端输出' : '附带终端输出'}
              onClick={() => onChange.screen(!attached.screen)}>
              {attached.screen ? <CodeOutlined /> : <PlusOutlined />}
              <span>{attached.screen ? '终端输出' : '附带终端输出'}</span>
              {attached.screen && <CloseOutlined className="ssh-ai-screen-remove" />}
            </button>
            {attached.snapshot && <ComposerAttachment label="体检快照" icon={<ThunderboltOutlined />} onRemove={() => onChange.snapshot(false)} />}
            {attached.file && <ComposerAttachment label={fileLabel} title={attached.file} icon={<FileTextOutlined />} onRemove={() => onChange.file('')} />}
          </div>
        )}
        <div className="ssh-ai-composer-actions">
          <Popover trigger="click" placement="topLeft" open={pickerOpen} onOpenChange={setPickerOpen} destroyOnHidden
            content={<ContextPicker enabled={connected} attached={attached} onChange={onChange}
              onQuote={onQuote} onClose={() => setPickerOpen(false)} />}>
            <Button size="small" type="text" icon={<PaperClipOutlined />} disabled={!connected}
              title="添加上下文" aria-label="添加上下文" aria-expanded={pickerOpen} />
          </Popover>
          <Popover trigger="click" placement="topLeft" open={previewOpen}
            onOpenChange={(next) => { setPreviewOpen(next); if (next) onPreview(); }}
            content={<div onKeyDown={(event) => {
              if (event.key === 'Escape') { event.stopPropagation(); setPreviewOpen(false); }
            }}>{preview}</div>}>
            <Button size="small" type="text" icon={<EyeOutlined />} disabled={!connected}
              title="预览上下文" aria-label="预览上下文" aria-expanded={previewOpen} />
          </Popover>
          <AiContextPicker
            size="small"
            label="@ 引用"
            onInsert={(ctx) => onInput(`${value ? `${value}\n\n` : ''}${ctx}`)}
          />
          <PromptSnippetPicker
            size="small"
            label="模板"
            onInsert={(txt) => onInput(`${value ? `${value}\n` : ''}${txt}`)}
          />
          <span className="ssh-ai-composer-hint">Shift+Enter 换行</span>
          <Button className="ssh-ai-send" htmlType="submit" size="small" type="primary"
            icon={<ArrowUpOutlined />} loading={busy} disabled={!ready} aria-label="发送提问">发送</Button>
        </div>
      </form>
    </div>
  );
}
