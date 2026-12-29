import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { Alert, App as AntApp, Button, Empty, Modal, Popconfirm, Spin, Tag, Tooltip } from 'antd';
import {
  CompressOutlined, DeleteOutlined, DiffOutlined, DownloadOutlined, ExpandOutlined,
  FileTextOutlined, HistoryOutlined, ReloadOutlined, RollbackOutlined, SaveOutlined,
  SwapOutlined,
} from '@ant-design/icons';
import CodeMirror, { EditorView } from '@uiw/react-codemirror';
import dayjs from 'dayjs';
import { api } from '../../lib/api.js';
import { useLanguageExtension } from '../../lib/codeLang.js';
import { getStoredTheme, watchTheme } from '../../lib/util.js';
import { fmtSize } from './sftpFs.js';
import { buildLineDiff } from './simpleDiff.js';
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

function InlineDiffPane({ leftLabel, rightLabel, leftText, rightText, onOpenCompare, extraActions }) {
  const [onlyChanged, setOnlyChanged] = useState(false);
  const diff = useMemo(() => buildLineDiff(leftText, rightText), [leftText, rightText]);
  const rows = useMemo(
    () => (onlyChanged ? diff.rows.filter((r) => r.kind !== 'eq') : diff.rows),
    [diff.rows, onlyChanged],
  );
  return (
    <div className="ssh-edit-diff">
      <div className="ssh-edit-diff-bar">
        <div className="ssh-edit-diff-meta">
          <Tag bordered={false}>{leftLabel}</Tag>
          <span className="muted">→</span>
          <Tag color="blue" bordered={false}>{rightLabel}</Tag>
          <span className="ssh-diff-add">+{diff.added}</span>
          <span className="ssh-diff-del">-{diff.removed}</span>
          {diff.truncated && <Tag color="warning">大文件仅展示前 1500 行</Tag>}
        </div>
        <div className="ssh-edit-diff-acts">
          <Button size="small" type="text" onClick={() => setOnlyChanged((v) => !v)}>
            {onlyChanged ? '显示全部行' : '仅看变更行'}
          </Button>
          <Button size="small" icon={<SwapOutlined />} onClick={onOpenCompare}>
            发去内容对比页
          </Button>
          {extraActions}
        </div>
      </div>
      <div className="ssh-edit-diff-body">
        {rows.length === 0 ? (
          <div className="ssh-edit-diff-empty">两个版本内容完全一致</div>
        ) : rows.map((r, idx) => (
          <div key={idx} className={`ssh-diff-line is-${r.kind}`}>
            <span className="ln">{r.aNo ?? ''}</span>
            <span className="ln">{r.bNo ?? ''}</span>
            <span className="sig">{r.kind === 'add' ? '+' : r.kind === 'del' ? '-' : ' '}</span>
            <code>{r.text}</code>
          </div>
        ))}
      </div>
    </div>
  );
}

export default function SshFileEditor({ sessionId, file, onClose, onSaved, onDownload }) {
  const { message } = AntApp.useApp();
  const [snapshots, setSnapshots] = useState([]);
  const [snapOpen, setSnapOpen] = useState(false);
  const [snapLoading, setSnapLoading] = useState(false);
  const [activeSnap, setActiveSnap] = useState(null); // full snapshot with content
  const [snapBusy, setSnapBusy] = useState(false);
  const [diffMode, setDiffMode] = useState(''); // '' | 'draft' | 'snapshot'

  const loadSnapshots = useCallback(async () => {
    if (!sessionId || !file?.path) return;
    setSnapLoading(true);
    try {
      const qs = new URLSearchParams({ session_id: sessionId, remote_path: file.path });
      const res = await api('GET', `/api/ssh/sftp/snapshots?${qs}`);
      setSnapshots(res?.items || []);
    } catch {
      /* 忽略历史读取偶发失败 */
    } finally {
      setSnapLoading(false);
    }
  }, [sessionId, file?.path]);

  const handleSaved = useCallback((result) => {
    if (Array.isArray(result?.snapshots)) setSnapshots(result.snapshots);
    else loadSnapshots();
    if (result?.snapshot_id) {
      message.success('已写回远端，修改前版本已自动保存快照');
    }
    onSaved?.();
  }, [loadSnapshots, message, onSaved]);

  const remote = useRemoteFile(sessionId, file.path, handleSaved);
  const { saved, draft, setDraft, pending, error, conflict, dirty, read, save, applyExternal } = remote;
  const [themeMode, setThemeMode] = useState(getStoredTheme);
  const [wrap, setWrap] = useState(false);
  const [expanded, setExpanded] = useState(false);
  const [confirming, setConfirming] = useState(null);
  const language = useLanguageExtension(file.name);
  const extensions = useMemo(() => [language, wrap ? EditorView.lineWrapping : null].filter(Boolean), [language, wrap]);
  useEffect(() => watchTheme(setThemeMode), []);
  useEffect(() => { loadSnapshots(); }, [loadSnapshots]);

  const openComparePage = (leftText, rightText, leftName, rightName) => {
    try {
      sessionStorage.setItem('daymark_compare_handoff', JSON.stringify({
        left: leftText,
        right: rightText,
        leftName,
        rightName,
      }));
      onClose?.();
      window.location.hash = '#/compare';
    } catch {
      message.error('无法跳转到内容对比页');
    }
  };

  const inspectSnapshot = async (item) => {
    setSnapBusy(true);
    try {
      const res = await api('GET', `/api/ssh/sftp/snapshots/${item.id}`);
      if (res?.snapshot) {
        setActiveSnap(res.snapshot);
        setDiffMode('snapshot');
      }
    } catch (e) {
      message.error(e.message || '读取快照失败');
    } finally {
      setSnapBusy(false);
    }
  };

  const rollbackToSnapshot = async (snap) => {
    if (!snap?.id) return;
    setSnapBusy(true);
    try {
      const res = await api('POST', `/api/ssh/sftp/snapshots/${snap.id}/rollback`, {
        session_id: sessionId,
      });
      applyExternal(res.content ?? snap.content ?? '', res.mtime, res.size);
      if (Array.isArray(res?.snapshots)) setSnapshots(res.snapshots);
      else loadSnapshots();
      setDiffMode('');
      setActiveSnap(null);
      message.success('已一键回滚到该快照版本（回滚前版本已自动备份）');
      onSaved?.();
    } catch (e) {
      message.error(e.message || '回滚失败');
    } finally {
      setSnapBusy(false);
    }
  };

  const deleteSnapshot = async (id) => {
    try {
      await api('DELETE', `/api/ssh/sftp/snapshots/${id}`);
      setSnapshots((prev) => prev.filter((x) => x.id !== id));
      if (activeSnap?.id === id) {
        setActiveSnap(null);
        if (diffMode === 'snapshot') setDiffMode('');
      }
      message.success('快照已删除');
    } catch (e) {
      message.error(e.message || '删除快照失败');
    }
  };

  const requestClose = () => {
    if (pending === 'write' || snapBusy) return;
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
      if (!event.repeat && !confirming && diffMode === '') save();
    }
  };

  const status = pending === 'write' ? '正在写回远端' : pending === 'read' ? '正在读取'
    : conflict ? '远端已更新' : error ? (saved ? '操作未完成' : '读取失败')
      : dirty ? '有未保存修改（保存前自动留快照）' : '与远端一致';

  return (
    <Modal open className={`ssh-file-editor${expanded ? ' is-expanded' : ''}`}
      title={<span className="ssh-edit-title"><FileTextOutlined />{file.name}</span>}
      onCancel={requestClose} width={expanded ? 'calc(100vw - 32px)' : 1080}
      keyboard={false} closable={pending !== 'write' && !snapBusy} maskClosable={false}
      modalRender={(node) => <div onKeyDown={onKey}>{node}</div>}
      footer={(
        <div className="ssh-edit-foot">
          <span className="ssh-edit-status" role="status" data-dirty={dirty}>{status}</span>
          <span className="ssh-edit-hint">Ctrl+S</span>
          <Button onClick={requestClose} disabled={pending === 'write' || snapBusy}>关闭</Button>
          <Button type="primary" icon={<SaveOutlined />} loading={pending === 'write'}
            disabled={!dirty || !!pending || conflict || !!confirming || snapBusy} onClick={() => save()}>
            保存到远端
          </Button>
        </div>
      )}>
      <div className="ssh-edit-meta">
        <span className="path" title={file.path}>{file.path}</span>
        {saved && <span className="size">{fmtSize(saved.size)}</span>}
        <div className="ssh-edit-tools" role="toolbar" aria-label="在线编辑工具">
          <Tooltip title="查看本次修改前后差异">
            <Button
              size="small"
              type={diffMode === 'draft' ? 'primary' : 'text'}
              ghost={diffMode === 'draft'}
              icon={<DiffOutlined />}
              disabled={!saved || !dirty}
              onClick={() => setDiffMode((m) => (m === 'draft' ? '' : 'draft'))}
            >
              改动对比
            </Button>
          </Tooltip>
          <Tooltip title="每次保存到远端前都会自动保留历史快照，支持对比与一键回滚">
            <Button
              size="small"
              type={snapOpen ? 'primary' : 'text'}
              ghost={snapOpen}
              icon={<HistoryOutlined />}
              disabled={!saved}
              onClick={() => {
                setSnapOpen((v) => !v);
                if (!snapOpen) loadSnapshots();
              }}
            >
              快照 ({snapshots.length})
            </Button>
          </Tooltip>
          <Button size="small" type="text" aria-pressed={wrap} disabled={!saved || !!diffMode}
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
        <div className={`ssh-edit-stage${snapOpen ? ' has-snaps' : ''}`}>
          <div className="ssh-edit-body">
            {diffMode === 'draft' ? (
              <InlineDiffPane
                leftLabel={`${file.name}（远端原版）`}
                rightLabel={`${file.name}（当前草稿）`}
                leftText={saved.content}
                rightText={draft}
                onOpenCompare={() => openComparePage(saved.content, draft, `${file.name}（远端原版）`, `${file.name}（当前草稿）`)}
                extraActions={<Button size="small" onClick={() => setDiffMode('')}>返回编辑</Button>}
              />
            ) : diffMode === 'snapshot' && activeSnap ? (
              <InlineDiffPane
                leftLabel={`快照 ${dayjs(activeSnap.created_at).format('MM-DD HH:mm')}`}
                rightLabel={`${file.name}（当前内容）`}
                leftText={activeSnap.content}
                rightText={draft}
                onOpenCompare={() => openComparePage(
                  activeSnap.content,
                  draft,
                  `${file.name}（快照 ${dayjs(activeSnap.created_at).format('MM-DD HH:mm')}）`,
                  `${file.name}（当前内容）`,
                )}
                extraActions={(
                  <>
                    <Popconfirm
                      title="一键回滚到此快照并写回远端？"
                      description="回滚前会自动为当前远端文件留存一份快照。"
                      okText="确认回滚"
                      onConfirm={() => rollbackToSnapshot(activeSnap)}
                    >
                      <Button size="small" type="primary" icon={<RollbackOutlined />} loading={snapBusy}>
                        一键回滚
                      </Button>
                    </Popconfirm>
                    <Button size="small" onClick={() => setDiffMode('')}>返回编辑</Button>
                  </>
                )}
              />
            ) : (
              <CodeMirror value={draft} height="100%" theme={themeMode} extensions={extensions} autoFocus
                readOnly={pending === 'read'} onChange={setDraft} basicSetup={editorSetup} />
            )}
          </div>

          {snapOpen && (
            <aside className="ssh-snap-rail" aria-label="配置历史快照">
              <div className="ssh-snap-head">
                <strong>历史快照 ({snapshots.length})</strong>
                <Button size="small" type="text" icon={<ReloadOutlined spin={snapLoading} />} onClick={loadSnapshots} />
              </div>
              <div className="ssh-snap-list">
                {snapLoading && !snapshots.length ? (
                  <div className="ssh-snap-empty"><Spin size="small" /></div>
                ) : snapshots.length === 0 ? (
                  <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="保存修改后会自动留存历史快照" />
                ) : snapshots.map((item) => {
                  const active = diffMode === 'snapshot' && activeSnap?.id === item.id;
                  return (
                    <div key={item.id} className={`ssh-snap-item${active ? ' is-active' : ''}`}>
                      <button type="button" className="ssh-snap-main" onClick={() => inspectSnapshot(item)}>
                        <span className="ssh-snap-time">{dayjs(item.created_at).format('MM-DD HH:mm:ss')}</span>
                        <span className="ssh-snap-note">{item.note || '自动快照'}</span>
                        <span className="ssh-snap-meta">
                          {fmtSize(item.size)} · {String(item.sha256 || '').slice(0, 7)}
                        </span>
                      </button>
                      <div className="ssh-snap-acts">
                        <Tooltip title="对比差异">
                          <Button size="small" type="text" icon={<DiffOutlined />} onClick={() => inspectSnapshot(item)} />
                        </Tooltip>
                        <Popconfirm
                          title="回滚到此快照并写回远端？"
                          description="回滚前会自动保留当前远端内容快照。"
                          okText="回滚"
                          onConfirm={() => rollbackToSnapshot(item)}
                        >
                          <Button size="small" type="text" icon={<RollbackOutlined />} title="一键回滚" />
                        </Popconfirm>
                        <Popconfirm title="删除这份快照？" onConfirm={() => deleteSnapshot(item.id)}>
                          <Button size="small" type="text" danger icon={<DeleteOutlined />} title="删除快照" />
                        </Popconfirm>
                      </div>
                    </div>
                  );
                })}
              </div>
            </aside>
          )}
        </div>
      )}
    </Modal>
  );
}
