import React, { useEffect, useMemo, useState } from 'react';
import { Alert, Button, Modal, Spin } from 'antd';
import { CompressOutlined, DownloadOutlined, ExpandOutlined, FileTextOutlined, ReloadOutlined, SaveOutlined } from '@ant-design/icons';
import CodeMirror, { EditorView } from '@uiw/react-codemirror';
import { useLanguageExtension } from '../../lib/codeLang.js';
import { getStoredTheme, watchTheme } from '../../lib/util.js';
import { fmtSize } from './sftpFs.js';
import { useRemoteFile } from './useRemoteFile.js';

const confirmations = {
  close: { title: '放弃未保存的修改？', label: '放弃并关闭' },
  reload: { title: '重新读取并替换当前草稿？', label: '重新读取' },
  overwrite: { title: '用当前草稿覆盖远端文件？', label: '确认覆盖' },
};
const editorSetup = { lineNumbers: true, foldGutter: true, highlightActiveLine: true, autocompletion: true };

function RemoteFileNotice({ remote, confirming, setConfirming, onConfirm, onReload, onDownload }) {
  const { saved, pending, error, conflict, dirty, read } = remote;
  if (confirming) {
    return <Alert className="ssh-edit-notice" type="warning" showIcon message={confirmations[confirming].title}
      action={<div className="ssh-edit-confirm">
        <Button size="small" onClick={() => setConfirming(null)}>继续编辑</Button>
        <Button size="small" danger type="primary" onClick={onConfirm}>{confirmations[confirming].label}</Button>
      </div>} />;
  }
  if (conflict) {
    return <Alert className="ssh-edit-notice" type="warning" showIcon message="远端文件在编辑期间发生了变化"
      description={error || '当前修改仍在编辑器中。'}
      action={<div className="ssh-edit-confirm">
        <Button size="small" onClick={onReload} disabled={!!pending}>重新读取</Button>
        <Button size="small" danger onClick={() => setConfirming('overwrite')} disabled={!!pending || !dirty}>覆盖远端</Button>
      </div>} />;
  }
  if (!error) return null;
  return <Alert className="ssh-edit-notice" type="error" showIcon message={error}
    action={!saved && <div className="ssh-edit-confirm">
      <Button size="small" onClick={read}>重试</Button>
      <Button size="small" icon={<DownloadOutlined />} onClick={onDownload}>下载到电脑</Button>
    </div>} />;
}

export default function SshFileEditor({ sessionId, file, onClose, onSaved, onDownload }) {
  const remote = useRemoteFile(sessionId, file.path, onSaved);
  const { saved, draft, setDraft, pending, error, conflict, dirty, read, save } = remote;
  const [themeMode, setThemeMode] = useState(getStoredTheme);
  const [wrap, setWrap] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [confirming, setConfirming] = useState(null);
  const language = useLanguageExtension(file.name);
  const extensions = useMemo(() => [language, wrap ? EditorView.lineWrapping : null].filter(Boolean), [language, wrap]);
  useEffect(() => watchTheme(setThemeMode), []);

  const requestClose = () => {
    if (pending === 'write') return;
    if (confirming) { setConfirming(null); return; }
    if (dirty) setConfirming('close');
    else onClose();
  };
  const requestReload = () => {
    if (dirty) setConfirming('reload');
    else read();
  };
  const confirm = () => {
    const action = confirming;
    setConfirming(null);
    if (action === 'close') onClose();
    if (action === 'reload') read();
    if (action === 'overwrite') save(true);
  };
  const onKey = (event) => {
    if (event.defaultPrevented || event.isComposing || event.keyCode === 229) return;
    if (event.key === 'Escape') {
      event.preventDefault();
      event.stopPropagation();
      requestClose();
    }
    if ((event.ctrlKey || event.metaKey) && !event.altKey && event.key.toLowerCase() === 's') {
      event.preventDefault();
      if (!event.repeat && !confirming) save();
    }
  };

  const status = pending === 'write' ? '正在写回远端' : pending === 'read' ? '正在读取'
    : conflict ? '远端已更新' : error ? (saved ? '操作未完成' : '读取失败')
      : dirty ? '有未保存修改' : '与远端一致';
  return (
    <Modal open className={`ssh-file-editor${expanded ? ' is-expanded' : ''}`}
      title={<span className="ssh-edit-title"><FileTextOutlined />{file.name}</span>}
      onCancel={requestClose} width={expanded ? 'calc(100vw - 32px)' : 1000}
      keyboard={false} closable={pending !== 'write'} maskClosable={false}
      modalRender={(node) => <div onKeyDown={onKey}>{node}</div>}
      footer={(
        <div className="ssh-edit-foot">
          <span className="ssh-edit-status" role="status" data-dirty={dirty}>{status}</span>
          <span className="ssh-edit-hint">Ctrl+S</span>
          <Button onClick={requestClose} disabled={pending === 'write'}>关闭</Button>
          <Button type="primary" icon={<SaveOutlined />} loading={pending === 'write'}
            disabled={!dirty || !!pending || conflict || !!confirming} onClick={() => save()}>保存到远端</Button>
        </div>
      )}>
      <div className="ssh-edit-meta">
        <span className="path" title={file.path}>{file.path}</span>
        {saved && <span className="size">{fmtSize(saved.size)}</span>}
        <div className="ssh-edit-tools" role="toolbar" aria-label="在线编辑工具">
          <Button size="small" type="text" aria-pressed={wrap} disabled={!saved}
            onClick={() => setWrap(!wrap)}>自动换行</Button>
          <Button size="small" type="text" icon={<ReloadOutlined />} title="重新读取远端"
            aria-label="重新读取远端" disabled={!!pending || !!confirming} onClick={requestReload} />
          <Button size="small" type="text" icon={expanded ? <CompressOutlined /> : <ExpandOutlined />}
            title={expanded ? '还原编辑器' : '放大编辑器'} aria-label={expanded ? '还原编辑器' : '放大编辑器'}
            onClick={() => setExpanded(!expanded)} />
        </div>
      </div>
      <RemoteFileNotice remote={remote} confirming={confirming} setConfirming={setConfirming}
        onConfirm={confirm} onReload={requestReload} onDownload={onDownload} />
      {!saved && pending === 'read' && <div className="ssh-edit-loading"><Spin size="small" /> 读取中…</div>}
      {saved && (
        <div className="ssh-edit-body">
          <CodeMirror value={draft} height="100%" theme={themeMode} extensions={extensions} autoFocus
            readOnly={pending === 'read'} onChange={setDraft} basicSetup={editorSetup} />
        </div>
      )}
    </Modal>
  );
}
