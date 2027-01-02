import { useCallback, useRef, useState } from 'react';
import { api } from '../../lib/api.js';
import { baseName } from '../../features/files/fmShared.jsx';

const OP_LABELS = {
  copy: '正在复制',
  move: '正在移动',
  extract: '正在解压',
  compress: '正在打包 ZIP',
  upload: '正在导入文件',
};

function sleep(ms) {
  return new Promise((resolve) => window.setTimeout(resolve, ms));
}

/**
 * 文件管理异步操作管理：复制 / 移动 / 解压 / 压缩 ZIP / 外部拖放导入（支持实时进度与取消）。
 */
export default function useFmOps({ message, modal, setBusy, pushUndo, refreshAfterWrite }) {
  const [activeOp, setActiveOp] = useState(null);
  const uploadAbortRef = useRef(null);

  const pollOp = useCallback(async (jobId, op) => {
    setActiveOp({ id: jobId, op, label: OP_LABELS[op] || '处理中', percent: 0, done: 0, total: 0, current: '', cancelling: false });
    let pollMs = 150;
    try {
      while (true) {
        const d = await api('GET', `/api/files/op/status?job=${encodeURIComponent(jobId)}`);
        setActiveOp((prev) => ({
          ...(prev || {}),
          id: jobId,
          op,
          label: OP_LABELS[op] || '处理中',
          percent: d.percent || 0,
          done: d.done || 0,
          total: d.total || 0,
          current: d.current || '',
        }));
        if (d.status !== 'queued' && d.status !== 'running') {
          return d;
        }
        await sleep(pollMs);
        pollMs = Math.min(450, pollMs + 100);
      }
    } finally {
      setActiveOp(null);
    }
  }, []);

  const cancelOp = useCallback(async () => {
    if (!activeOp) return;
    if (activeOp.op === 'upload') {
      uploadAbortRef.current?.abort();
      setActiveOp((prev) => (prev ? { ...prev, cancelling: true } : prev));
      return;
    }
    setActiveOp((prev) => (prev ? { ...prev, cancelling: true } : prev));
    try {
      await api('POST', '/api/files/op/cancel', { job_id: activeOp.id });
    } catch (e) {
      message.error(e.message || '取消失败');
    }
  }, [activeOp, message]);

  const runTransfer = useCallback(async (op, items, dst) => {
    if (!items?.length) return false;
    setBusy(true);
    try {
      const start = await api('POST', '/api/files/op/start', {
        op,
        paths: items.map((e) => e.path),
        dst,
      });
      const job = await pollOp(start.job_id, op);
      if (job.status === 'error') {
        message.error(job.error || '操作失败');
        return false;
      }
      const d = job.result || {};
      const ok = (d.results || []).filter((r) => r.ok && !r.skipped);
      const bad = (d.results || []).filter((r) => !r.ok);
      if (job.status === 'cancelled') {
        message.info(`已取消${op === 'copy' ? '复制' : '移动'}${ok.length ? `（已完成 ${ok.length} 项）` : ''}`);
      } else if (ok.length) {
        message.success(`${op === 'copy' ? '已复制' : '已移动'} ${ok.length} 项`);
      }
      if (op === 'move' && ok.length) {
        const pairs = ok.map((r) => ({ src: r.src, dest: r.dest, srcDir: r.src.replace(/[\\/][^\\/]*$/, '') }));
        pushUndo({
          label: `移动 ${pairs.length} 项`,
          run: async () => {
            for (const p of pairs) {
              await api('POST', '/api/files/move', { paths: [p.dest], dst: p.srcDir });
            }
          },
        });
      }
      if (bad.length) {
        modal.warning({
          title: `有 ${bad.length} 项未完成`,
          content: bad.slice(0, 8).map((r) => `${baseName(r.src)}：${r.error}`).join('；'),
        });
      }
      await refreshAfterWrite();
      return bad.length === 0 && job.status !== 'cancelled';
    } catch (e) {
      message.error(e.message || '操作失败');
      return false;
    } finally {
      setBusy(false);
    }
  }, [message, modal, pollOp, pushUndo, refreshAfterWrite, setBusy]);

  const doExtract = useCallback(async (entry, mode) => {
    setBusy(true);
    try {
      const start = await api('POST', '/api/files/op/start', {
        op: 'extract',
        path: entry.path,
        mode,
      });
      const job = await pollOp(start.job_id, 'extract');
      if (job.status === 'error') {
        message.error(job.error || '解压失败');
        return;
      }
      const d = job.result || {};
      if (job.status === 'cancelled') {
        message.info(`已取消解压（已解出 ${d.count || 0} 项）`);
      } else {
        message.success(`已解压 ${d.count || 0} 项 → ${baseName(d.dest)}`);
      }
      await refreshAfterWrite();
    } catch (e) {
      message.error(e.message || '解压失败');
    } finally {
      setBusy(false);
    }
  }, [message, pollOp, refreshAfterWrite, setBusy]);

  const doCompress = useCallback(async (items, dstDir) => {
    if (!items?.length) return;
    setBusy(true);
    try {
      const start = await api('POST', '/api/files/op/start', {
        op: 'compress',
        paths: items.map((e) => e.path),
        dst: dstDir || undefined,
      });
      const job = await pollOp(start.job_id, 'compress');
      if (job.status === 'error') {
        message.error(job.error || '压缩失败');
        return;
      }
      const d = job.result || {};
      if (job.status === 'cancelled') {
        message.info('已取消打包');
      } else {
        message.success(`已打包 ${d.count || 0} 项 → ${d.name || 'archive.zip'}`);
      }
      await refreshAfterWrite();
    } catch (e) {
      message.error(e.message || '压缩失败');
    } finally {
      setBusy(false);
    }
  }, [message, pollOp, refreshAfterWrite, setBusy]);

  const doExternalImport = useCallback(async (files, dstDir) => {
    if (!files?.length || !dstDir) return;
    const list = Array.from(files);
    // 桌面端若全部暴露了本机路径，直接走本地异步复制
    if (list.every((f) => typeof f.path === 'string' && f.path)) {
      await runTransfer('copy', list.map((f) => ({ path: f.path, name: f.name })), dstDir);
      return;
    }
    const ctrl = new AbortController();
    uploadAbortRef.current = ctrl;
    setBusy(true);
    let okCount = 0;
    const errors = [];
    try {
      for (let i = 0; i < list.length; i += 1) {
        if (ctrl.signal.aborted) break;
        const file = list[i];
        setActiveOp({
          id: 'upload',
          op: 'upload',
          label: OP_LABELS.upload,
          percent: Math.round((i / list.length) * 99),
          done: i,
          total: list.length,
          current: file.name,
          cancelling: false,
        });
        const qs = new URLSearchParams({ dir: dstDir, name: file.name });
        try {
          const resp = await fetch(`/api/files/upload?${qs}`, {
            method: 'POST',
            headers: { 'Content-Type': 'application/octet-stream' },
            body: file,
            signal: ctrl.signal,
          });
          const data = await resp.json().catch(() => ({}));
          if (!resp.ok) throw new Error(data.error || `HTTP ${resp.status}`);
          okCount += 1;
        } catch (err) {
          if (err.name === 'AbortError') break;
          errors.push(`${file.name}：${err.message}`);
        }
      }
      if (ctrl.signal.aborted) {
        message.info(`已取消导入${okCount ? `（已导入 ${okCount} 个）` : ''}`);
      } else if (okCount) {
        message.success(`已导入 ${okCount} 个文件到当前目录`);
      }
      if (errors.length) {
        modal.warning({
          title: `有 ${errors.length} 个文件导入失败`,
          content: errors.slice(0, 8).join('；'),
        });
      }
      if (okCount) await refreshAfterWrite();
    } finally {
      uploadAbortRef.current = null;
      setActiveOp(null);
      setBusy(false);
    }
  }, [message, modal, refreshAfterWrite, runTransfer, setBusy]);

  return {
    activeOp,
    cancelOp,
    runTransfer,
    doExtract,
    doCompress,
    doExternalImport,
  };
}
