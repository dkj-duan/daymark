/* 在线编辑的读写状态。保存基线跟踪实际提交的内容，后续输入仍留在草稿里。 */
import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../../lib/api.js';

export function useRemoteFile(sessionId, path, onSaved) {
  const [saved, setSaved] = useState(null);
  const [draft, setDraft] = useState('');
  const [pending, setPending] = useState('read');
  const [error, setError] = useState('');
  const [conflict, setConflict] = useState(false);
  const task = useRef(null);

  const perform = useCallback(async (op, body, accept) => {
    if (task.current) return;
    const controller = new AbortController();
    task.current = controller;
    setPending(op);
    setError('');
    try {
      const result = await api('POST', `/api/ssh/sftp/${op}`, {
        session_id: sessionId, remote_path: path, ...body,
      }, { signal: controller.signal });
      if (!controller.signal.aborted) accept(result);
    } catch (failure) {
      if (controller.signal.aborted) return;
      if (op === 'write' && failure.status === 409) setConflict(true);
      setError(failure.message || (op === 'read' ? '读取失败' : '保存失败'));
    } finally {
      if (task.current === controller) {
        task.current = null;
        setPending('');
      }
    }
  }, [sessionId, path]);

  const read = useCallback(() => perform('read', {}, (result) => {
    const content = result.content ?? '';
    setSaved({ content, mtime: result.mtime, size: result.size });
    setDraft(content);
    setConflict(false);
  }), [perform]);

  useEffect(() => {
    read();
    return () => {
      task.current?.abort();
      task.current = null;
    };
  }, [read]);

  const dirty = saved !== null && draft !== saved.content;
  const save = (force = false) => {
    if (!saved || !dirty || (conflict && !force)) return;
    const submitted = draft;
    return perform('write', {
      content: submitted,
      prev_content: saved.content,
      expect_mtime: force ? undefined : saved.mtime,
      force,
    }, (result) => {
      setSaved({ content: submitted, mtime: result.mtime, size: result.size });
      setConflict(false);
      onSaved?.(result);
    });
  };

  const applyExternal = useCallback((content, mtime, size) => {
    setSaved({ content, mtime, size });
    setDraft(content);
    setConflict(false);
    setError('');
  }, []);

  return { saved, draft, setDraft, pending, error, conflict, dirty, read, save, applyExternal };
}
