import { useCallback, useEffect, useRef, useState } from 'react';
import { api } from '../../lib/api.js';

/**
 * 文件管理搜索索引状态、轮询与配置弹窗操作。
 */
export default function useFmIndex({ fixedDrives, message, modal, setBusy }) {
  const [idx, setIdx] = useState(null);
  const [stopping, setStopping] = useState(false);
  const stopNoticeRef = useRef(false);
  const optNoticeRef = useRef(false);

  const [rootsOpen, setRootsOpen] = useState(false);
  const [rootDraft, setRootDraft] = useState([]);
  const [rootInput, setRootInput] = useState('');
  const [intervalMin, setIntervalMin] = useState(60);
  const [excludesText, setExcludesText] = useState('');
  const [contentRoots, setContentRoots] = useState([]);
  const [budgetMb, setBudgetMb] = useState(1024);

  const refreshIndex = useCallback(async () => {
    try {
      const d = await api('GET', '/api/files/index/status');
      setIdx(d);
      return d;
    } catch {
      return null;
    }
  }, []);

  useEffect(() => { refreshIndex(); }, [refreshIndex]);

  useEffect(() => {
    if (!idx?.running) return undefined;
    let fails = 0;
    const t = setInterval(async () => {
      try {
        const d = await api('GET', '/api/files/index/status');
        fails = 0;
        setIdx(d);
        if (!d.running) clearInterval(t);
      } catch {
        fails += 1;
        if (fails >= 3) {
          clearInterval(t);
          setIdx((cur) => ({ ...(cur || {}), running: false, phase: 'error', error: '状态查询失败' }));
        }
      }
    }, 1200);
    return () => clearInterval(t);
  }, [idx?.running]);

  useEffect(() => {
    if (idx?.running) return;
    if (stopping) setStopping(false);
    if (stopNoticeRef.current) {
      stopNoticeRef.current = false;
      if (idx?.phase === 'stopped') message.success('索引已停止，已扫描的部分会保留');
    }
    if (optNoticeRef.current) {
      optNoticeRef.current = false;
      if (idx?.error) {
        message.error(idx.error);
      } else if (idx?.last_optimize) {
        const opt = idx.last_optimize;
        const mb = (n) => `${((n || 0) / 1048576).toFixed(1)} MB`;
        message.success(`索引优化完成：${mb(opt.before)} → ${mb(opt.after)}（耗时 ${opt.elapsed_sec || 1}s）`);
      }
    }
  }, [idx?.running, idx?.phase, idx?.error, idx?.last_optimize, stopping, message]);

  const openRoots = useCallback((prefillWhole) => {
    setRootDraft(prefillWhole === true ? fixedDrives.slice() : (idx?.roots || []).slice());
    setIntervalMin(idx?.auto_interval_min ?? 60);
    setExcludesText((idx?.custom_excludes || []).join(', '));
    setContentRoots((idx?.content_roots || []).slice());
    setBudgetMb(idx?.content_budget_mb ?? 1024);
    setRootInput('');
    setRootsOpen(true);
  }, [idx, fixedDrives]);

  const saveIndexCfg = useCallback(async (start) => {
    if (start && !rootDraft.length) {
      message.warning('请先添加要索引的目录');
      return;
    }
    setBusy(true);
    try {
      await api('POST', '/api/files/index/cfg', {
        roots: rootDraft,
        auto_interval_min: intervalMin,
        custom_excludes: excludesText.split(/[,，]/).map((x) => x.trim()).filter(Boolean),
        content_roots: contentRoots.filter((c) => rootDraft.some((r) => r.toLowerCase() === c.toLowerCase())),
        content_budget_mb: budgetMb,
      });
      if (start) {
        await api('POST', '/api/files/index/start', { roots: rootDraft });
        const d = await refreshIndex();
        if (d?.running) message.success('索引已开始，可继续浏览');
        else if (d?.count) message.success(`索引已就绪，共 ${d.count} 项`);
      } else {
        message.success('索引设置已保存');
        await refreshIndex();
      }
      setRootsOpen(false);
    } catch (e) {
      message.error(e.message || '保存失败');
    } finally {
      setBusy(false);
    }
  }, [budgetMb, contentRoots, excludesText, intervalMin, message, refreshIndex, rootDraft, setBusy]);

  const stopIndex = useCallback(() => {
    if (stopping) return;
    setStopping(true);
    stopNoticeRef.current = true;
    api('POST', '/api/files/index/stop', {}).catch(() => {
      setStopping(false);
      stopNoticeRef.current = false;
    });
  }, [stopping]);

  const optimizeIndex = useCallback(async () => {
    try {
      await api('POST', '/api/files/index/optimize', {});
      optNoticeRef.current = true;
      setIdx((cur) => ({
        ...(cur || {}),
        running: true,
        phase: 'optimizing',
        percent: 8,
        elapsed_sec: 0,
        current: '准备优化索引库…',
        error: '',
      }));
      message.info('已开始优化压缩，进度会在弹窗顶部实时显示');
      await refreshIndex();
    } catch (e) {
      optNoticeRef.current = false;
      message.error(e.message || '优化请求失败');
    }
  }, [message, refreshIndex]);

  const clearIndex = useCallback(() => modal.confirm({
    title: '删除整个搜索索引？',
    content: `将清空 ${Number(idx?.count || 0).toLocaleString()} 项索引数据并压缩数据库。`,
    okText: '删除索引',
    okButtonProps: { danger: true },
    onOk: async () => {
      await api('POST', '/api/files/index/clear', {});
      message.success('已开始删除索引');
      await refreshIndex();
    },
  }), [idx?.count, message, modal, refreshIndex]);

  return {
    idx,
    stopping,
    rootsOpen,
    setRootsOpen,
    rootDraft,
    setRootDraft,
    rootInput,
    setRootInput,
    intervalMin,
    setIntervalMin,
    excludesText,
    setExcludesText,
    contentRoots,
    setContentRoots,
    budgetMb,
    setBudgetMb,
    refreshIndex,
    openRoots,
    saveIndexCfg,
    stopIndex,
    optimizeIndex,
    clearIndex,
  };
}
