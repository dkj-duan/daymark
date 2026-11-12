import React, { useCallback, useEffect, useState } from 'react';
import { App as AntApp, Button, Modal, Spin } from 'antd';
import CodeMirror from '@uiw/react-codemirror';
import { api } from '../../lib/api.js';
import { useLanguageExtension } from '../../lib/codeLang.js';
import { getStoredTheme, watchTheme } from '../../lib/util.js';

/**
 * SSH 远端文本文件内置编辑器：双击 SFTP 文件打开，Ctrl+S / 保存写回远端。
 *
 * 错误口径：二进制 / 非 UTF-8 / 超 2MB 由后端明确拒绝并给「请下载」的提示，
 * 这里原样展示，不尝试兜底转码（把文件写坏比不能编辑更糟）。
 * 冲突：写回时带打开时的 mtime，后端发现远端已变回 409（err.status），
 * 这里弹确认让用户决定是否强制覆盖。
 */
export default function SshFileEditor({ open, sessionId, file, onClose, onSaved }) {
  const { message, modal } = AntApp.useApp();
  const [state, setState] = useState({
    loading: false, error: '', content: '', mtime: 0, size: 0,
  });
  const [dirty, setDirty] = useState(false);
  const [saving, setSaving] = useState(false);
  const [themeMode, setThemeMode] = useState(getStoredTheme);
  const lang = useLanguageExtension(file?.name);
  const dark = themeMode === 'dark';

  useEffect(() => watchTheme(setThemeMode), []);

  useEffect(() => {
    if (!open || !file?.path || !sessionId) return undefined;
    let alive = true;
    setState({ loading: true, error: '', content: '', mtime: 0, size: 0 });
    setDirty(false);
    api('POST', '/api/ssh/sftp/read', {
      session_id: sessionId, remote_path: file.path,
    }).then((d) => {
      if (alive) {
        setState({
          loading: false, error: '',
          content: d.content || '', mtime: d.mtime || 0, size: d.size || 0,
        });
      }
    }).catch((e) => {
      if (alive) {
        setState({ loading: false, error: e.message || '读取失败', content: '', mtime: 0, size: 0 });
      }
    });
    return () => { alive = false; };
  }, [open, sessionId, file?.path]);

  const doSave = useCallback(async (force = false) => {
    if (!file?.path || saving) return;
    setSaving(true);
    try {
      const d = await api('POST', '/api/ssh/sftp/write', {
        session_id: sessionId,
        remote_path: file.path,
        content: state.content,
        expect_mtime: force ? undefined : state.mtime,
        force,
      });
      setState((s) => ({ ...s, mtime: d.mtime || 0, size: d.size || 0 }));
      setDirty(false);
      message.success('已保存到远端');
      onSaved?.(file);
    } catch (e) {
      if (e.status === 409 && !force) {
        modal.confirm({
          title: '远端文件已被修改',
          content: '打开之后远端内容变过（可能被别的终端或其他人改过）。仍要用当前编辑器内容覆盖吗？',
          okText: '强制覆盖',
          okButtonProps: { danger: true },
          cancelText: '放弃保存',
          onOk: () => doSave(true),
        });
      } else {
        message.error(e.message || '保存失败');
      }
    } finally {
      setSaving(false);
    }
  }, [file, saving, sessionId, state.content, state.mtime, message, modal, onSaved]);

  const requestClose = useCallback(() => {
    if (saving) return;
    if (!dirty) { onClose?.(); return; }
    modal.confirm({
      title: '放弃未保存的修改？',
      content: '编辑器里还有没写回远端的内容。',
      okText: '放弃',
      okButtonProps: { danger: true },
      cancelText: '继续编辑',
      onOk: onClose,
    });
  }, [saving, dirty, modal, onClose]);

  /* Esc 必须在捕获阶段截住：工具页有全局「Esc 返回工具箱」兜底，
     不拦的话关弹窗会连带跳页（与 life 的 ProfileModal 同一坑）。 */
  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => {
      if (e.key !== 'Escape') return;
      e.preventDefault();
      e.stopPropagation();
      requestClose();
    };
    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
  }, [open, requestClose]);

  const onEditorKeyDown = (e) => {
    if ((e.ctrlKey || e.metaKey) && (e.key === 's' || e.key === 'S')) {
      e.preventDefault();
      doSave();
    }
  };

  const footer = (
    <div className="ssh-edit-foot">
      <span className="ssh-edit-hint">Ctrl+S 保存 · 写回后立即生效</span>
      <Button onClick={requestClose}>取消</Button>
      <Button type="primary" loading={saving} disabled={!dirty || !!state.error}
        onClick={() => doSave()}>
        保存
      </Button>
    </div>
  );

  return (
    <Modal
      open={open}
      title={file ? `编辑 · ${file.name}` : '编辑远端文件'}
      onCancel={requestClose}
      footer={footer}
      width={980}
      destroyOnHidden
      maskClosable={false}
    >
      {state.loading && (
        <div className="ssh-edit-loading"><Spin size="small" /> 读取中…</div>
      )}
      {state.error && (
        <div className="ssh-edit-error">
          <p>{state.error}</p>
          <p className="ssh-edit-hint">二进制 / 非 UTF-8 / 超过 2MB 的文件请用「下载到电脑」编辑。</p>
        </div>
      )}
      {!state.loading && !state.error && (
        <>
          <div className="ssh-edit-meta">
            <span className="path" title={file?.path}>{file?.path}</span>
            <span className="size">{(state.size / 1024).toFixed(1)} KB</span>
          </div>
          <div className="ssh-edit-body" onKeyDown={onEditorKeyDown}>
            <CodeMirror
              value={state.content}
              height="100%"
              theme={dark ? 'dark' : 'light'}
              extensions={lang ? [lang] : []}
              autoFocus
              onChange={(v) => {
                setState((s) => ({ ...s, content: v }));
                setDirty(true);
              }}
              basicSetup={{
                lineNumbers: true,
                foldGutter: true,
                highlightActiveLine: true,
                autocompletion: true,
              }}
            />
          </div>
        </>
      )}
    </Modal>
  );
}
