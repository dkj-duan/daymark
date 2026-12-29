import React, { useCallback, useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Tooltip } from 'antd';
import {
  ClearOutlined, DiffOutlined, FileTextOutlined, FolderOutlined,
  PictureOutlined, SwapOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import { allowUserPath } from '../lib/util.js';
import {
  cmpSide, cmpSlotEmpty, emptyCmpSlots, loadCmpMode, loadCmpSlots, placeCmpSlots,
  saveCmpMode, saveCmpSlots, stripInParam,
} from '../features/files/fmShared.jsx';
import PageHead from '../components/PageHead.jsx';
import SegTabs from '../components/SegTabs.jsx';
import CompareSourceCard from '../features/compare/CompareSourceCard.jsx';
import CompareTextResult from '../features/compare/CompareTextResult.jsx';
import { DocxResult, GridResult, PdfResult } from '../features/compare/CompareRichResults.jsx';
import CompareImageResult from '../features/compare/CompareImageResult.jsx';
import CompareDirResult from '../features/compare/CompareDirResult.jsx';
import { baseName, joinPath } from '../features/compare/compareUtils.js';
import '../styles/compare.css';
import '../styles/images.css';

/* 内容对比工作台：支持文本/代码/Office/PDF、图片像素对比、目录树比对。
   支持直接输入粘贴、拖放、跨页 ?in= / 剪贴板一键对比 / 抓包交棒。 */
export default function ComparePage({ initialIn, initialIns, clipA = '', clipB = '' }) {
  const { message } = AntApp.useApp();
  const [mode, setMode] = useState(() => {
    const saved = loadCmpMode();
    const slots = loadCmpSlots();
    const has = (m) => !cmpSlotEmpty(slots[m].A) || !cmpSlotEmpty(slots[m].B);
    if ((saved === 'text' || saved === 'image' || saved === 'dir') && (saved === 'dir' || has(saved))) {
      return saved;
    }
    if (has('text')) return 'text';
    if (has('image')) return 'image';
    return 'text';
  });
  const [view, setView] = useState('input');
  const [srcs, setSrcs] = useState(() => {
    const slot = () => ({
      A: { text: '', path: '', name: '' },
      B: { text: '', path: '', name: '' },
    });
    const saved = loadCmpSlots();
    return {
      text: { A: cmpSide(saved?.text?.A), B: cmpSide(saved?.text?.B) },
      image: { A: cmpSide(saved?.image?.A), B: cmpSide(saved?.image?.B) },
      dir: slot(),
    };
  });
  const [diffOpts, setDiffOpts] = useState({ ignoreWs: false, ignoreCase: false });
  const [textResult, setTextResult] = useState(null);
  const [imgResult, setImgResult] = useState(null);
  const [dirResult, setDirResult] = useState(null);
  const [loading, setLoading] = useState(false);
  const [pdfMissing, setPdfMissing] = useState(false);
  const [installingPdf, setInstallingPdf] = useState(false);
  const [dragSide, setDragSide] = useState(null);
  const autoRunRef = useRef(false);

  const [peek, setPeek] = useState({ A: null, B: null });
  const [peekBump, setPeekBump] = useState(0);
  const peekRef = useRef(peek);
  peekRef.current = peek;
  const peekSeq = useRef({ A: 0, B: 0 });

  useEffect(() => { saveCmpSlots(srcs); }, [srcs]);
  useEffect(() => { saveCmpMode(mode); }, [mode]);
  useEffect(() => () => { saveCmpSlots(emptyCmpSlots()); }, []);

  /* 抓包页交棒 */
  useEffect(() => {
    let raw = null;
    try {
      raw = sessionStorage.getItem('daymark_compare_handoff');
      if (raw) sessionStorage.removeItem('daymark_compare_handoff');
    } catch { return; }
    if (!raw) return;
    try {
      const data = JSON.parse(raw);
      if (data?.left || data?.right) {
        autoRunRef.current = true;
        setMode('text');
        setSrcs((prev) => ({
          ...prev,
          text: {
            A: { text: String(data.left || ''), path: '', name: String(data.leftName || 'Request') },
            B: { text: String(data.right || ''), path: '', name: String(data.rightName || 'Response') },
          },
        }));
      }
    } catch { /* 忽略损坏数据 */ }
  }, []);

  const srcA = srcs[mode].A;
  const srcB = srcs[mode].B;
  const setSide = useCallback((side, updater) => {
    setSrcs((prev) => ({
      ...prev,
      [mode]: {
        ...prev[mode],
        [side]: typeof updater === 'function' ? updater(prev[mode][side]) : updater,
      },
    }));
  }, [mode]);
  const setSrcA = useCallback((u) => setSide('A', u), [setSide]);
  const setSrcB = useCallback((u) => setSide('B', u), [setSide]);

  /* 文件管理 / 搜索小窗 ?in= 交棒 */
  useEffect(() => {
    const ins = (initialIns && initialIns.length) ? initialIns : (initialIn ? [initialIn] : []);
    if (!ins.length) return undefined;
    const plan = placeCmpSlots(srcs, ins);
    if (plan.placed) setSrcs(plan.next);
    if (plan.mode) setMode(plan.mode);
    if (plan.complete) autoRunRef.current = true;
    if (plan.leftover > 0) {
      message.info(plan.placed
        ? `已填入 ${plan.placed} 个；对比页两格已满，其余 ${plan.leftover} 个未覆盖`
        : '对比页 A / B 已就位——本次发送未覆盖已选好的文件');
    } else if (plan.complete) {
      message.success('A / B 已就位，正在开始对比');
    } else if (plan.placed) {
      message.success('已放入对比——再发一个文件即凑齐');
    }
    stripInParam();
    return undefined;
  }, [initialIn, initialIns]); // eslint-disable-line react-hooks/exhaustive-deps

  /* 剪贴板小窗多选 2 条 → 一键对比交棒 */
  useEffect(() => {
    if (!clipA || !clipB) return undefined;
    let alive = true;
    api('GET', `/api/clipboard/compare-pair?a=${encodeURIComponent(clipA)}&b=${encodeURIComponent(clipB)}`)
      .then((d) => {
        if (!alive || !d) return;
        const m = d.mode === 'image' ? 'image' : 'text';
        autoRunRef.current = true;
        setTextResult(null);
        setImgResult(null);
        setDirResult(null);
        setMode(m);
        if (m === 'image') {
          if (d.left?.path) allowUserPath(d.left.path);
          if (d.right?.path) allowUserPath(d.right.path);
          setSrcs((prev) => ({
            ...prev,
            image: {
              A: { text: '', path: d.left?.path || '', name: d.left?.name || '剪贴板图片 A' },
              B: { text: '', path: d.right?.path || '', name: d.right?.name || '剪贴板图片 B' },
            },
          }));
        } else {
          setSrcs((prev) => ({
            ...prev,
            text: {
              A: { text: String(d.left?.text || ''), path: '', name: d.left?.name || '剪贴板 A' },
              B: { text: String(d.right?.text || ''), path: '', name: d.right?.name || '剪贴板 B' },
            },
          }));
        }
        setView('input');
        history.replaceState(null, '', '#/compare');
      })
      .catch((e) => { if (alive) message.error(e.message || '读取剪贴板对比内容失败'); });
    return () => { alive = false; };
  }, [clipA, clipB, message]);

  /* 文本文件选中即预览 */
  useEffect(() => {
    if (mode !== 'text') return undefined;
    const timers = [];
    const loadPeek = (side, path) => {
      const seq = (peekSeq.current[side] += 1);
      setPeek((p) => ({ ...p, [side]: { path, status: 'loading' } }));
      api('POST', '/api/compare/peek', { path }).then((d) => {
        if (peekSeq.current[side] !== seq) return;
        setPdfMissing(false);
        setPeek((p) => ({ ...p, [side]: { path, status: 'ok', ...d } }));
      }).catch((e) => {
        if (peekSeq.current[side] !== seq) return;
        if (/pymupdf/i.test(e.message || '')) setPdfMissing(true);
        setPeek((p) => ({ ...p, [side]: { path, status: 'err', error: e.message } }));
      });
    };
    for (const [side, src] of [['A', srcA], ['B', srcB]]) {
      const cur = peekRef.current[side];
      if (!src.path) {
        if (cur) setPeek((p) => ({ ...p, [side]: null }));
        continue;
      }
      if (cur && cur.path === src.path && cur.status !== 'err') continue;
      timers.push(setTimeout(() => loadPeek(side, src.path), 160));
    }
    return () => timers.forEach((t) => clearTimeout(t));
  }, [mode, srcA.path, srcB.path, peekBump]); // eslint-disable-line react-hooks/exhaustive-deps

  /* 结果态 Esc 返回编辑源 */
  useEffect(() => {
    if (view !== 'result') return undefined;
    const onKey = (e) => {
      if (e.key !== 'Escape' || e.defaultPrevented) return;
      if (e.target.closest?.('input,textarea')) return;
      e.preventDefault();
      setView('input');
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [view]);

  const runCompare = useCallback(async (overrideOpts = null, overridePair = null) => {
    const curA = overridePair ? overridePair.A : srcA;
    const curB = overridePair ? overridePair.B : srcB;
    const opts = overrideOpts || diffOpts;
    if (mode === 'dir') {
      if (!curA.path || !curB.path) { message.warning('请先选择两个文件夹'); return; }
      setLoading(true);
      try {
        const d = await api('POST', '/api/compare/dirs', { left: curA.path, right: curB.path });
        setDirResult(d);
        setTextResult(null);
        setImgResult(null);
        setView('result');
        if (!d.stats.changed_total && !d.stats.left_only_total && !d.stats.right_only_total) {
          message.success('两个目录内容完全一致');
        }
      } catch (e) { message.error(e.message); }
      finally { setLoading(false); }
      return;
    }
    if (mode === 'text') {
      if (!curA.text.trim() && !curA.path) { message.warning('A 侧内容为空'); return; }
      if (!curB.text.trim() && !curB.path) { message.warning('B 侧内容为空'); return; }
      setLoading(true);
      try {
        const d = await api('POST', '/api/compare/text', {
          left: curA.path ? { path: curA.path } : { text: curA.text },
          right: curB.path ? { path: curB.path } : { text: curB.text },
          ignore_ws: !!opts.ignoreWs,
          ignore_case: !!opts.ignoreCase,
        });
        setPdfMissing(false);
        setTextResult(d);
        setImgResult(null);
        setDirResult(null);
        setView('result');
        if (d.same) message.success('两份内容完全一致');
      } catch (e) {
        if (/pymupdf/i.test(e.message || '')) setPdfMissing(true);
        message.error(e.message);
      } finally { setLoading(false); }
      return;
    }
    if (!curA.path || !curB.path) { message.warning('请先选择两张图片'); return; }
    setLoading(true);
    try {
      const d = await api('POST', '/api/compare/image', {
        left: { path: curA.path },
        right: { path: curB.path },
      });
      setImgResult(d);
      setTextResult(null);
      setDirResult(null);
      setView('result');
    } catch (e) { message.error(e.message); }
    finally { setLoading(false); }
  }, [diffOpts, message, mode, srcA, srcB]);

  /* 预填完成自动对比 */
  useEffect(() => {
    if (!autoRunRef.current) return;
    const ready = mode === 'text'
      ? ((srcA.path || srcA.text.trim()) && (srcB.path || srcB.text.trim()))
      : (srcA.path && srcB.path);
    if (!ready) return;
    autoRunRef.current = false;
    runCompare();
  }, [mode, srcA, srcB, runCompare]);

  const uploadFile = async (file) => {
    const res = await fetch(`/api/compare/upload?name=${encodeURIComponent(file.name)}`, {
      method: 'POST', body: file,
    });
    const d = await res.json().catch(() => ({}));
    if (!res.ok || !d.path) throw new Error(d.error || '上传失败');
    return d.path;
  };

  const applyDroppedFile = async (side, file) => {
    if (mode === 'dir') {
      message.info('文件夹模式请点「选择文件夹」或直接粘贴路径');
      return;
    }
    const set = side === 'A' ? setSrcA : setSrcB;
    const name = file.name || 'file';
    const dot = name.lastIndexOf('.');
    const ext = dot >= 0 ? name.slice(dot).toLowerCase() : '';
    try {
      if (mode === 'image') {
        if (!['.png', '.jpg', '.jpeg', '.webp', '.gif', '.bmp'].includes(ext)) {
          message.warning('请拖入图片文件（png / jpg / webp / gif / bmp）');
          return;
        }
        const path = await uploadFile(file);
        set({ text: '', path, name });
        return;
      }
      const docExts = ['.docx', '.xlsx', '.pptx', '.pdf'];
      if (docExts.includes(ext)) {
        const path = await uploadFile(file);
        set({ text: '', path, name });
        return;
      }
      const reader = new FileReader();
      reader.onload = () => set({ text: String(reader.result || ''), path: '', name });
      reader.readAsText(file, 'utf-8');
    } catch (e) { message.error(e.message); }
  };

  const installPdf = async (retry) => {
    setInstallingPdf(true);
    try {
      const d = await api('POST', '/api/compare/install-pdf', {});
      if (d.ok) {
        message.success(d.message || 'PDF 支持安装成功');
        setPdfMissing(false);
        setPeek({ A: null, B: null });
        setPeekBump((x) => x + 1);
        if (retry) await runCompare();
      } else {
        message.error(d.message || '安装失败');
      }
    } catch (e) { message.error(e.message); }
    finally { setInstallingPdf(false); }
  };

  const pickFile = async (side) => {
    const apiObj = window.pywebview?.api;
    if (!apiObj?.pick_compare_file) {
      message.info('选择文件需在桌面端使用；浏览器模式可直接粘贴文本或拖入文件');
      return;
    }
    const p = await apiObj.pick_compare_file(mode === 'image' ? 'image' : 'text');
    if (!p) return;
    allowUserPath(p);
    (side === 'A' ? setSrcA : setSrcB)({ path: p, name: baseName(p), text: '' });
  };

  const pickFolder = async (side) => {
    const apiObj = window.pywebview?.api;
    if (!apiObj?.pick_folder) {
      message.info('选择文件夹需在桌面端使用；浏览器模式可直接手动输入路径');
      return;
    }
    const p = await apiObj.pick_folder(side === 'A' ? srcA.path : srcB.path);
    if (!p) return;
    (side === 'A' ? setSrcA : setSrcB)({ text: '', path: p, name: baseName(p) });
  };

  const swap = (rerun = false) => {
    const nextPair = { A: srcB, B: srcA };
    setSrcA(srcB);
    setSrcB(srcA);
    setPeek((p) => ({ A: p.B, B: p.A }));
    if (rerun && view === 'result') {
      runCompare(diffOpts, nextPair);
    }
  };

  const clearSide = (side) => (side === 'A' ? setSrcA : setSrcB)({ text: '', path: '', name: '' });

  const clearAll = () => {
    setSrcA({ text: '', path: '', name: '' });
    setSrcB({ text: '', path: '', name: '' });
    setTextResult(null);
    setImgResult(null);
    setDirResult(null);
    setView('input');
  };

  const switchMode = (m) => {
    if (m === mode) return;
    setMode(m);
    setTextResult(null);
    setImgResult(null);
    setDirResult(null);
    setView('input');
    autoRunRef.current = false;
  };

  const openDirFileDiff = (rel) => {
    if (!dirResult) return;
    autoRunRef.current = true;
    setTextResult(null);
    setImgResult(null);
    setMode('text');
    setSrcs((prev) => ({
      ...prev,
      text: {
        A: { text: '', path: joinPath(dirResult.left, rel), name: baseName(rel) },
        B: { text: '', path: joinPath(dirResult.right, rel), name: baseName(rel) },
      },
    }));
    setView('input');
  };

  const toggleTextOption = (key) => {
    const next = { ...diffOpts, [key]: !diffOpts[key] };
    setDiffOpts(next);
    if (view === 'result' && mode === 'text') {
      runCompare(next);
    }
  };

  const peekFor = (side, src) => {
    const pk = peek[side];
    return pk && pk.path === src.path ? pk : null;
  };

  const labelA = srcA.name || baseName(srcA.path) || '原内容';
  const labelB = srcB.name || baseName(srcB.path) || '新内容';
  const hasResult = !!(textResult || imgResult || dirResult);
  const canRun = mode === 'text'
    ? ((srcA.path || srcA.text.trim()) && (srcB.path || srcB.text.trim()))
    : (srcA.path && srcB.path);

  return (
    <div className="page-compare">
      <PageHead
        icon={<DiffOutlined />}
        title="内容对比"
        sub={mode === 'dir'
          ? '目录树差异分析 · 内容哈希校验 · 单文件一键深入比对'
          : mode === 'image'
            ? '滑动 / 淡化 / 并排 / 差异热区 · 支持缩放与透明棋盘底纹'
            : '支持文本、代码与 docx / xlsx / pptx / pdf · 并排与统一双视图'}
        tools={(
          <SegTabs
            items={[
              { value: 'text', label: '文本 / 文档', icon: <FileTextOutlined /> },
              { value: 'image', label: '图片', icon: <PictureOutlined /> },
              { value: 'dir', label: '文件夹', icon: <FolderOutlined /> },
            ]}
            value={mode}
            onChange={switchMode}
            ariaLabel="对比模式"
          />
        )}
        acts={(
          <>
            {view === 'input' && hasResult && (
              <Button onClick={() => setView('result')}>查看上次结果</Button>
            )}
            <Button danger icon={<ClearOutlined />} onClick={clearAll}>清空</Button>
          </>
        )}
      />

      {view === 'input' ? (
        <>
          <div className="cmp-sources">
            <CompareSourceCard
              side="A"
              mode={mode}
              src={srcA}
              setSrc={setSrcA}
              peek={peekFor('A', srcA)}
              dragActive={dragSide === 'A'}
              onDragActive={setDragSide}
              onDropFile={applyDroppedFile}
              onPickFile={pickFile}
              onPickFolder={pickFolder}
              onClear={clearSide}
              onRunShortcut={() => runCompare()}
            />
            <div className="cmp-swap-wrap">
              <Tooltip title="交换 A / B 两侧内容">
                <button type="button" className="cmp-swap" onClick={() => swap(false)} aria-label="交换 A 和 B">
                  <SwapOutlined />
                </button>
              </Tooltip>
            </div>
            <CompareSourceCard
              side="B"
              mode={mode}
              src={srcB}
              setSrc={setSrcB}
              peek={peekFor('B', srcB)}
              dragActive={dragSide === 'B'}
              onDragActive={setDragSide}
              onDropFile={applyDroppedFile}
              onPickFile={pickFile}
              onPickFolder={pickFolder}
              onClear={clearSide}
              onRunShortcut={() => runCompare()}
            />
          </div>

          <div className="cmp-actions">
            {mode === 'text' && (
              <div className="cmp-pre-opts">
                <button
                  type="button"
                  className={`cmp-chip btn${diffOpts.ignoreWs ? ' on' : ''}`}
                  onClick={() => setDiffOpts((o) => ({ ...o, ignoreWs: !o.ignoreWs }))}
                >
                  忽略空白
                </button>
                <button
                  type="button"
                  className={`cmp-chip btn${diffOpts.ignoreCase ? ' on' : ''}`}
                  onClick={() => setDiffOpts((o) => ({ ...o, ignoreCase: !o.ignoreCase }))}
                >
                  忽略大小写
                </button>
              </div>
            )}
            <Button
              type="primary"
              size="large"
              icon={<DiffOutlined />}
              loading={loading}
              disabled={!canRun}
              onClick={() => runCompare()}
            >
              开始对比
            </Button>
          </div>

          {pdfMissing && (
            <div className="cmp-pdf-install">
              <span>对比 PDF 需要安装 PyMuPDF 组件（约 20MB，走国内镜像）。</span>
              <Button type="primary" size="small" loading={installingPdf} onClick={() => installPdf(true)}>
                一键安装 PDF 支持
              </Button>
            </div>
          )}
        </>
      ) : (
        <>
          {dirResult && (
            <CompareDirResult result={dirResult} onBack={() => setView('input')} onOpenDiff={openDirFileDiff} />
          )}
          {textResult && textResult.type === 'grid' && (
            <GridResult result={textResult} onBack={() => setView('input')} />
          )}
          {textResult && textResult.type === 'docx' && (
            <DocxResult
              result={textResult}
              pathA={srcA.path}
              pathB={srcB.path}
              labelA={labelA}
              labelB={labelB}
              onBack={() => setView('input')}
            />
          )}
          {textResult && textResult.type === 'pdf' && (
            <PdfResult result={textResult} labelA={labelA} labelB={labelB} onBack={() => setView('input')} />
          )}
          {textResult && (!textResult.type || textResult.type === 'text') && (
            <CompareTextResult
              result={textResult}
              labelA={labelA}
              labelB={labelB}
              onBack={() => setView('input')}
              onSwap={() => swap(true)}
              ignoreWs={diffOpts.ignoreWs}
              ignoreCase={diffOpts.ignoreCase}
              onToggleOption={toggleTextOption}
              loading={loading}
            />
          )}
          {imgResult && (
            <CompareImageResult
              result={imgResult}
              labelA={labelA}
              labelB={labelB}
              onBack={() => setView('input')}
              onSwap={() => swap(true)}
            />
          )}
        </>
      )}
    </div>
  );
}
