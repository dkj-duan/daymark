import { useCallback, useEffect, useRef, useState } from 'react';

const EMPTY_SNAPSHOT = {
  items: [],
  activeKey: null,
  eraseStrokes: [],
  nowmAreas: [],
  aiCompareMap: [],
  lastResult: null,
  compareOn: false,
  label: '空画布',
};

/**
 * 图片工作区快照历史（撤回 / 重做 / 步骤跳转 / 恢复初始）。
 */
const history = { stack: [], idx: -1 };

export default function useImageHistory(stateRef, applySnap) {
  const histRef = useRef(history);
  const [histTick, setHistTick] = useState(0);

  const commitHistory = useCallback((snap) => {
    const next = { ...(snap || stateRef.current) };
    if (!next.label) next.label = '操作';
    const h = histRef.current;
    h.stack = h.stack.slice(0, h.idx + 1);
    h.stack.push(next);
    if (h.stack.length > 24) {
      h.stack.splice(1, h.stack.length - 24);
    }
    h.idx = h.stack.length - 1;
    setHistTick((t) => t + 1);
  }, [stateRef]);

  useEffect(() => {
    if (histRef.current.idx < 0) {
      histRef.current.stack = [{ ...EMPTY_SNAPSHOT }];
      histRef.current.idx = 0;
      setHistTick((t) => t + 1);
    }
  }, []);

  const jumpHistory = useCallback((idx) => {
    const h = histRef.current;
    if (idx < 0 || idx >= h.stack.length) return;
    h.idx = idx;
    applySnap(h.stack[idx]);
    setHistTick((t) => t + 1);
  }, [applySnap]);

  const undoHistory = useCallback(() => {
    const h = histRef.current;
    if (h.idx <= 0) return false;
    h.idx -= 1;
    applySnap(h.stack[h.idx]);
    setHistTick((t) => t + 1);
    return true;
  }, [applySnap]);

  const redoHistory = useCallback(() => {
    const h = histRef.current;
    if (h.idx < 0 || h.idx >= h.stack.length - 1) return false;
    h.idx += 1;
    applySnap(h.stack[h.idx]);
    setHistTick((t) => t + 1);
    return true;
  }, [applySnap]);

  const resetHistory = useCallback(() => {
    histRef.current.stack = [{ ...EMPTY_SNAPSHOT }];
    histRef.current.idx = 0;
    setHistTick((t) => t + 1);
  }, []);

  const canUndoHist = histRef.current.idx > 0;
  const canRedoHist = histRef.current.idx >= 0
    && histRef.current.idx < histRef.current.stack.length - 1;

  void histTick;
  return {
    histRef,
    histStack: histRef.current.stack,
    histIdx: histRef.current.idx,
    canUndoHist,
    canRedoHist,
    commitHistory,
    jumpHistory,
    undoHistory,
    redoHistory,
    resetHistory,
  };
}
