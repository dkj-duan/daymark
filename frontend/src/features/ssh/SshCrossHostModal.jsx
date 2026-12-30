import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { App as AntApp, Button, Input, Modal, Select, Spin } from 'antd';
import {
  ArrowLeftOutlined, ArrowRightOutlined, ArrowUpOutlined, CheckCircleFilled,
  CheckOutlined, DiffOutlined, EnterOutlined, FileOutlined, FolderFilled,
  HomeOutlined, ReloadOutlined, SwapOutlined,
} from '@ant-design/icons';
import { api } from '../../lib/api.js';
import { fmtSize, joinRemote, normRemote, parentRemote, sortRemoteFiles } from './sftpFs.js';
import { buildLineDiff } from './simpleDiff.js';

/**
 * 跨主机文件对比 / 流式直传弹窗（固定尺寸工作台布局）。
 * - 上半区：源/目标双端卡片（并排对照 + 目标会话切换）
 * - 下半区：统一地址栏 + 远端目录浏览器（Enter 直接跳转，目录优先识别）
 * - Diff 态：原地切换为带行号与「仅看差异」过滤的对比视图
 */
export default function SshCrossHostModal({
  target,
  sessions,
  onClose,
  onTransferred,
  onCrossJobStarted,
  onOpenCompare,
}) {
  const { message } = AntApp.useApp();
  const allSessions = useMemo(() => sessions || [], [sessions]);
  const others = useMemo(
    () => allSessions.filter((s) => !s.closed && s.id !== target?.sessionId),
    [allSessions, target?.sessionId],
  );
  const srcSess = useMemo(
    () => allSessions.find((s) => s.id === target?.sessionId) || null,
    [allSessions, target?.sessionId],
  );

  const [mode, setMode] = useState('compare'); // 'compare' | 'transfer'
  const [dstSid, setDstSid] = useState('');
  const [dstPath, setDstPath] = useState('');
  const [addrText, setAddrText] = useState('');
  const [busy, setBusy] = useState(false);

  // 目标会话目录浏览器
  const [browseDir, setBrowseDir] = useState('');
  const [browseEntries, setBrowseEntries] = useState([]);
  const [browseBusy, setBrowseBusy] = useState(false);
  const [browseHint, setBrowseHint] = useState('');
  const [browseErr, setBrowseErr] = useState('');
  const reqRef = useRef(null);

  // 对比结果
  const [diffRows, setDiffRows] = useState(null);
  const [diffStats, setDiffStats] = useState(null);
  const [diffLabels, setDiffLabels] = useState(null);
  const [diffPayload, setDiffPayload] = useState(null);
  const [onlyDiff, setOnlyDiff] = useState(false);
  const [wrapLines, setWrapLines] = useState(false);

  const dstSess = useMemo(
    () => others.find((s) => s.id === dstSid) || null,
    [others, dstSid],
  );
  const srcDir = target?.path ? parentRemote(target.path) : '/';
  const srcName = target?.path ? target.path.split('/').pop() || '' : '';

  const clearDiff = () => {
    setDiffRows(null);
    setDiffStats(null);
    setDiffLabels(null);
    setDiffPayload(null);
    setOnlyDiff(false);
  };

  /**
   * 读取目标主机目录。
   * - fallbackPath: 失败时的兜底目录（如父目录、cwd 或 ~）
   * - selectIfFile: 当用户直接输入了某个文件路径且目录读取失败时，自动打开其父目录并选中该文件
   */
  const loadRemoteDir = useCallback(async (sid, wantPath, opts = {}) => {
    if (!sid) return;
    reqRef.current?.abort();
    const ac = new AbortController();
    reqRef.current = ac;
    setBrowseBusy(true);
    setBrowseErr('');
    if (!opts.keepHint) setBrowseHint('');
    const cleanWant = wantPath === '~' || String(wantPath || '').startsWith('~/')
      ? String(wantPath).trim()
      : normRemote(wantPath || '/');
    try {
      const qs = new URLSearchParams({ session_id: sid, path: cleanWant });
      const res = await api('GET', `/api/ssh/sftp/list?${qs}`, undefined, { signal: ac.signal });
      if (ac.signal.aborted) return;
      const resolved = res?.path || cleanWant;
      const entries = sortRemoteFiles(res?.entries || [], 'name', 1);
      setBrowseDir(resolved);
      setBrowseEntries(entries);
      setAddrText(resolved);

      if (opts.selectFileName) {
        const hit = entries.find((e) => !e.is_dir && e.name === opts.selectFileName);
        if (hit) setDstPath(joinRemote(resolved, hit.name));
      } else if (opts.syncTarget) {
        if (opts.mode === 'transfer') {
          setDstPath(resolved);
        } else if (srcName && entries.some((e) => !e.is_dir && e.name === srcName)) {
          setDstPath(joinRemote(resolved, srcName));
        }
      }
      if (opts.fallbackHint) setBrowseHint(opts.fallbackHint);
    } catch (e) {
      if (ac.signal.aborted) return;
      if (opts.tryParentAsFile && cleanWant !== '/' && !cleanWant.startsWith('~')) {
        const pDir = parentRemote(cleanWant);
        const fName = cleanWant.split('/').pop() || '';
        await loadRemoteDir(sid, pDir, {
          syncTarget: false,
          mode: opts.mode,
          selectFileName: opts.mode === 'compare' ? fName : '',
        });
        return;
      }
      if (opts.fallbackPath && opts.fallbackPath !== cleanWant) {
        await loadRemoteDir(sid, opts.fallbackPath, {
          syncTarget: opts.syncTarget,
          mode: opts.mode,
          fallbackHint: `无「${cleanWant}」，已切至${opts.fallbackLabel || '主目录'}`,
        });
        return;
      }
      setBrowseEntries([]);
      setBrowseErr(e.message || '读取目标目录失败');
    } finally {
      if (reqRef.current === ac) {
        reqRef.current = null;
        setBrowseBusy(false);
      }
    }
  }, [srcName]);

  useEffect(() => () => { reqRef.current?.abort(); }, []);

  // 打开弹窗时初始化
  useEffect(() => {
    if (!target) return;
    const initMode = target.mode || 'compare';
    const initSid = others[0]?.id || '';
    const initDir = target.path ? parentRemote(target.path) : '/';
    setMode(initMode);
    setDstSid(initSid);
    setDstPath(initMode === 'transfer' ? initDir : target.path);
    setAddrText(initDir);
    clearDiff();
    setBrowseDir('');
    setBrowseEntries([]);
    setBrowseHint('');
    setBrowseErr('');
  }, [target]); // eslint-disable-line react-hooks/exhaustive-deps

  // 切换目标会话时自动探测目录
  useEffect(() => {
    if (!target || !dstSid) return;
    const fallback = dstSess?.cwd || '~';
    const fallbackLabel = dstSess?.cwd ? `终端目录 (${dstSess.cwd})` : '主目录';
    loadRemoteDir(dstSid, srcDir, {
      syncTarget: true,
      mode,
      fallbackPath: fallback,
      fallbackLabel,
    });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [target, dstSid]);

  // 地址栏 Enter / 点「跳转」：优先把输入当目录直接打开（输入 /data 就进 /data！）
  const jumpToAddr = () => {
    const raw = addrText.trim();
    if (!raw || !dstSid) return;
    loadRemoteDir(dstSid, raw, {
      syncTarget: true,
      mode,
      tryParentAsFile: true,
    });
  };

  const switchMode = (next) => {
    if (next === mode) return;
    setMode(next);
    clearDiff();
    if (next === 'transfer') {
      setDstPath(browseDir || srcDir);
    } else {
      const sameFile = browseDir && srcName && browseEntries.some((it) => !it.is_dir && it.name === srcName);
      setDstPath(sameFile ? joinRemote(browseDir, srcName) : (target?.path || ''));
    }
  };

  const handleEntryClick = (entry) => {
    if (!browseDir) return;
    const full = joinRemote(browseDir, entry.name);
    if (entry.is_dir) {
      loadRemoteDir(dstSid, full, { syncTarget: mode === 'transfer', mode });
    } else if (mode === 'compare') {
      setDstPath(full);
    }
  };

  const openInComparePage = () => {
    if (!diffPayload) return;
    try {
      sessionStorage.setItem('daymark_compare_handoff', JSON.stringify(diffPayload));
      if (onOpenCompare) onOpenCompare();
      else {
        onClose?.();
        window.location.hash = '#/compare';
      }
    } catch {
      message.error('无法跳转到内容对比页');
    }
  };

  const runAction = async () => {
    if (!target || !dstSid) { message.warning('请先选择目标会话'); return; }
    setBusy(true);
    try {
      if (mode === 'transfer') {
        const res = await api('POST', '/api/ssh/sftp/transfer-between', {
          src_session_id: target.sessionId,
          src_path: target.path,
          dst_session_id: dstSid,
          dst_dir: dstPath || browseDir || '/',
          async: !!onCrossJobStarted,
        });
        if (onCrossJobStarted && res?.job_id) {
          onCrossJobStarted(res);
          message.info('已转入后台跨机直传，可在右上角「文件传输」查看进度与速度');
          onClose();
        } else {
          message.success(`已直传到 ${res.dst_path}（${fmtSize(res.size)}）`);
          onTransferred?.(dstSid);
          onClose();
        }
      } else {
        const rightPath = dstPath || (browseDir && srcName ? joinRemote(browseDir, srcName) : target.path);
        const res = await api('POST', '/api/ssh/sftp/compare-pair', {
          left_session_id: target.sessionId,
          left_path: target.path,
          right_session_id: dstSid,
          right_path: rightPath,
        });
        const diff = buildLineDiff(res.left.content || '', res.right.content || '');
        setDiffRows(diff.rows || []);
        setDiffStats({
          added: diff.added || 0,
          removed: diff.removed || 0,
          truncated: !!diff.truncated,
        });
        setDiffLabels([res.left.label, res.right.label]);
        setDiffPayload({
          left: res.left.content || '',
          right: res.right.content || '',
          leftName: res.left.label,
          rightName: res.right.label,
        });
        setOnlyDiff(false);
      }
    } catch (e) {
      message.error(e.message || '操作失败');
    } finally {
      setBusy(false);
    }
  };

  const showingDiff = !!(diffRows && mode === 'compare');
  const visibleRows = useMemo(() => {
    if (!diffRows) return [];
    if (!onlyDiff) return diffRows;
    return diffRows.filter((r) => (r.kind || r.type || 'eq') !== 'eq');
  }, [diffRows, onlyDiff]);
  const isIdentical = !!(diffStats && diffStats.added === 0 && diffStats.removed === 0);
  const splitLabel = (raw) => {
    const s = String(raw || '');
    const idx = s.indexOf(':/');
    if (idx === -1) return { host: '', file: s.split('/').pop() || s, full: s };
    const host = s.slice(0, idx);
    const path = s.slice(idx + 1);
    return { host, file: path.split('/').pop() || path, full: s };
  };
  const leftMeta = splitLabel(diffLabels?.[0]);
  const rightMeta = splitLabel(diffLabels?.[1]);

  const targetSummary = mode === 'transfer'
    ? (dstPath || browseDir || '/')
    : (dstPath || '请在下方点击要对比的文件');
  const targetReady = mode === 'transfer' ? !!(dstPath || browseDir) : !!dstPath;

  const modalTitle = (
    <div className="xh-head">
      <div className="xh-title">
        <SwapOutlined className="xh-title-ico" />
        <span>跨主机文件操作</span>
      </div>
      <div className="xh-seg" role="tablist" aria-label="操作模式">
        <button
          type="button"
          role="tab"
          aria-selected={mode === 'compare'}
          className={mode === 'compare' ? 'is-on' : ''}
          onClick={() => switchMode('compare')}
        >
          <DiffOutlined /> 配置对比
        </button>
        <button
          type="button"
          role="tab"
          aria-selected={mode === 'transfer'}
          className={mode === 'transfer' ? 'is-on' : ''}
          onClick={() => switchMode('transfer')}
        >
          <ArrowRightOutlined /> 流式直传
        </button>
      </div>
    </div>
  );

  return (
    <Modal
      title={modalTitle}
      className="xh-modal"
      open={!!target}
      onCancel={onClose}
      width={760}
      centered
      destroyOnClose
      footer={showingDiff ? (
        <div className="xh-foot">
          <Button icon={<ArrowLeftOutlined />} onClick={clearDiff}>
            返回重选
          </Button>
          <div className="xh-foot-right">
            <Button onClick={openInComparePage}>在内容对比页打开</Button>
            <Button type="primary" onClick={onClose}>完成</Button>
          </div>
        </div>
      ) : (
        <div className="xh-foot">
          <div className="xh-foot-status" title={targetSummary}>
            <span className={`xh-status-dot${targetReady ? ' is-ready' : ''}`} />
            <span className="xh-status-lbl">{mode === 'transfer' ? '直传至：' : '对比目标：'}</span>
            <code>{targetSummary}</code>
          </div>
          <div className="xh-foot-right">
            <Button onClick={onClose}>取消</Button>
            <Button
              type="primary"
              loading={busy}
              disabled={!dstSid || !others.length || !targetReady}
              onClick={runAction}
            >
              {mode === 'transfer' ? '开始直传' : '拉取并对比 Diff'}
            </Button>
          </div>
        </div>
      )}
    >
      {!others.length ? (
        <div className="xh-empty-host">
          <SwapOutlined className="xh-empty-ico" />
          <b>还没有可协作的另一台主机</b>
          <span>请先在 SSH 顶栏再连接至少一台其他服务器，即可对比配置或跨机直传文件。</span>
        </div>
      ) : showingDiff ? (
        <div className="xh-diff-view">
          <div className="xh-diff-bar">
            <div className="xh-diff-names">
              <div className="xh-diff-end" title={leftMeta.full}>
                <span className="h">{leftMeta.host || '源'}</span>
                <span className="f">{leftMeta.file}</span>
              </div>
              <SwapOutlined className="xh-diff-sep" />
              <div className="xh-diff-end is-dst" title={rightMeta.full}>
                <span className="h">{rightMeta.host || '目标'}</span>
                <span className="f">{rightMeta.file}</span>
              </div>
            </div>
            <div className="xh-diff-tools">
              {isIdentical ? (
                <span className="xh-stat is-eq">
                  <CheckCircleFilled /> 完全一致
                </span>
              ) : (
                <>
                  <span className="xh-stat is-add">+{diffStats?.added || 0}</span>
                  <span className="xh-stat is-del">-{diffStats?.removed || 0}</span>
                  <button
                    type="button"
                    className={`xh-filter-btn${onlyDiff ? ' is-on' : ''}`}
                    onClick={() => setOnlyDiff((v) => !v)}
                  >
                    仅看差异
                  </button>
                </>
              )}
              <button
                type="button"
                className={`xh-filter-btn${wrapLines ? ' is-on' : ''}`}
                onClick={() => setWrapLines((v) => !v)}
                title="切换长行自动换行"
              >
                换行
              </button>
              {diffStats?.truncated && <span className="xh-stat is-warn">已截断</span>}
            </div>
          </div>
          {isIdentical && (
            <div className="xh-diff-same-banner">
              <CheckCircleFilled />
              <span>两台主机文件内容完全一致（共 {diffRows.length} 行）</span>
            </div>
          )}
          <div className={`xh-diff-pane${wrapLines ? ' is-wrap' : ''}${isIdentical ? ' is-single-col' : ''}`}>
            <div className="xh-diff-track">
              {visibleRows.length === 0 ? (
                <div className="xh-pane-empty">两份文件内容完全一致，无差异行</div>
              ) : visibleRows.map((row, idx) => {
                const kind = row.kind || row.type || 'eq';
                return (
                  <div key={idx} className={`xh-dline is-${kind}`}>
                    {isIdentical ? (
                      <span className="no">{row.aNo ?? idx + 1}</span>
                    ) : (
                      <>
                        <span className="no">{row.aNo ?? ''}</span>
                        <span className="no">{row.bNo ?? ''}</span>
                      </>
                    )}
                    {!isIdentical && (
                      <span className="mk">{kind === 'add' ? '+' : kind === 'del' ? '-' : ''}</span>
                    )}
                    <span className="tx">{row.text ?? row.line ?? ''}</span>
                  </div>
                );
              })}
            </div>
          </div>
        </div>
      ) : (
        <div className="xh-workspace">
          {/* 顶部双端卡片 */}
          <div className="xh-endpoints">
            <div className="xh-card">
              <div className="xh-card-top">
                <span className="xh-badge is-src">源</span>
                <span className="xh-host-name" title={srcSess?.label}>
                  {srcSess?.alias || srcSess?.label || '当前会话'}
                </span>
                {target?.size != null && <span className="xh-size">{fmtSize(target.size)}</span>}
              </div>
              <div className="xh-file-main" title={target?.path}>
                <FileOutlined className="xh-file-ico" />
                <b>{srcName}</b>
              </div>
              <div className="xh-file-dir" title={srcDir}>{srcDir}</div>
            </div>

            <div className={`xh-arrow${mode === 'transfer' ? ' is-transfer' : ''}`} aria-hidden="true">
              {mode === 'transfer' ? <ArrowRightOutlined /> : <SwapOutlined />}
            </div>

            <div className="xh-card is-dst">
              <div className="xh-card-top">
                <span className="xh-badge is-dst">目标</span>
                <Select
                  size="small"
                  className="xh-host-select"
                  value={dstSid || undefined}
                  onChange={(val) => {
                    setDstSid(val);
                    clearDiff();
                  }}
                  options={others.map((s) => ({
                    value: s.id,
                    label: s.alias || s.label,
                  }))}
                />
              </div>
              <div className="xh-dst-preview" title={targetSummary}>
                {mode === 'transfer' ? (
                  <>
                    <FolderFilled className="xh-folder-ico" />
                    <b>{dstPath || browseDir || '/'}</b>
                  </>
                ) : (
                  <>
                    <FileOutlined className="xh-file-ico" />
                    <b>{dstPath ? dstPath.split('/').pop() : '待选择'}</b>
                  </>
                )}
              </div>
              <div className="xh-file-dir" title={mode === 'transfer' ? '将保留原文件名写入该目录' : dstPath}>
                {mode === 'transfer'
                  ? `保存为：${joinRemote(dstPath || browseDir || '/', srcName)}`
                  : (dstPath ? parentRemote(dstPath) : '在下方点选目标文件')}
              </div>
            </div>
          </div>

          {/* 远端目录浏览器 */}
          <div className="xh-explorer">
            <div className="xh-exp-bar">
              <div className="xh-exp-nav">
                <Button
                  size="small"
                  type="text"
                  icon={<ArrowUpOutlined />}
                  title="返回上级目录"
                  disabled={browseBusy || !browseDir || browseDir === '/'}
                  onClick={() => loadRemoteDir(dstSid, parentRemote(browseDir), { syncTarget: mode === 'transfer', mode })}
                />
                <Button
                  size="small"
                  type="text"
                  icon={<HomeOutlined />}
                  title="主目录 (~)"
                  disabled={browseBusy}
                  onClick={() => loadRemoteDir(dstSid, '~', { syncTarget: mode === 'transfer', mode })}
                />
                {dstSess?.cwd && (
                  <Button
                    size="small"
                    type="text"
                    title={`目标终端当前目录：${dstSess.cwd}`}
                    disabled={browseBusy}
                    onClick={() => loadRemoteDir(dstSid, dstSess.cwd, { syncTarget: mode === 'transfer', mode })}
                  >
                    终端
                  </Button>
                )}
                <Button
                  size="small"
                  type="text"
                  title={`同源目录：${srcDir}`}
                  disabled={browseBusy}
                  onClick={() => loadRemoteDir(dstSid, srcDir, { syncTarget: mode === 'transfer', mode })}
                >
                  同源
                </Button>
              </div>
              <Input
                size="small"
                className="xh-addr"
                value={addrText}
                placeholder="输入目录或文件路径，按 Enter 跳转（如 /data）"
                onChange={(e) => setAddrText(e.target.value)}
                onPressEnter={jumpToAddr}
                suffix={(
                  <button
                    type="button"
                    className="xh-go-btn"
                    title="跳转"
                    onClick={jumpToAddr}
                  >
                    <EnterOutlined />
                  </button>
                )}
              />
              <Button
                size="small"
                type="text"
                icon={<ReloadOutlined />}
                title="刷新当前目录"
                disabled={browseBusy}
                onClick={() => loadRemoteDir(dstSid, browseDir || '~', { mode })}
              />
            </div>

            {browseHint && (
              <div className="xh-exp-hint">{browseHint}</div>
            )}

            <div className="xh-exp-list">
              {browseBusy ? (
                <div className="xh-pane-empty"><Spin size="small" /> 正在读取目标目录…</div>
              ) : browseErr ? (
                <div className="xh-pane-empty is-err">{browseErr}</div>
              ) : (
                <>
                  {browseDir && browseDir !== '/' && (
                    <button
                      type="button"
                      className="xh-row is-parent"
                      onClick={() => loadRemoteDir(dstSid, parentRemote(browseDir), { syncTarget: mode === 'transfer', mode })}
                    >
                      <ArrowUpOutlined className="ico" />
                      <span className="nm">..</span>
                      <span className="meta">返回上级</span>
                    </button>
                  )}
                  {!browseEntries.length ? (
                    <div className="xh-pane-empty">当前目录为空</div>
                  ) : browseEntries.map((entry) => {
                    const full = joinRemote(browseDir, entry.name);
                    const isSelected = !entry.is_dir && mode === 'compare' && dstPath === full;
                    const isSameName = !entry.is_dir && entry.name === srcName;
                    const disabled = !entry.is_dir && mode === 'transfer';
                    return (
                      <button
                        key={entry.name}
                        type="button"
                        disabled={disabled}
                        className={`xh-row${entry.is_dir ? ' is-dir' : ''}${isSelected ? ' is-sel' : ''}${isSameName && mode === 'compare' && !isSelected ? ' is-hint' : ''}`}
                        onClick={() => handleEntryClick(entry)}
                        title={entry.is_dir
                          ? `进入目录：${full}`
                          : mode === 'compare' ? `选为对比文件：${full}` : '目录中已有此文件'}
                      >
                        {entry.is_dir
                          ? <FolderFilled className="ico is-dir" />
                          : <FileOutlined className="ico" />}
                        <span className="nm">{entry.name}</span>
                        {isSameName && !isSelected && (
                          <span className="tag">{mode === 'transfer' ? '同名(将覆盖)' : '同名'}</span>
                        )}
                        <span className="meta">{entry.is_dir ? '目录' : fmtSize(entry.size)}</span>
                        {isSelected && <CheckOutlined className="chk" />}
                      </button>
                    );
                  })}
                </>
              )}
            </div>
          </div>
        </div>
      )}
    </Modal>
  );
}
