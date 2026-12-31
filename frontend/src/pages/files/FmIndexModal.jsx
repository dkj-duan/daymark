import React, { useEffect, useMemo, useState } from 'react';
import { Button, Input, InputNumber, Modal, Progress, Spin, Switch, Tag, Tooltip } from 'antd';
import {
  CompressOutlined, DeleteOutlined, FolderOpenOutlined, FolderOutlined,
  HddOutlined, ThunderboltOutlined, WarningOutlined,
} from '@ant-design/icons';
import { api } from '../../lib/api.js';
import { fmtStamp } from '../../features/files/fmShared.jsx';
import { fmtBytes } from '../upload/constants.jsx';

const isDriveRoot = (p) => /^[A-Za-z]:\\?$/.test(String(p || '').trim());
const normKey = (p) => String(p || '').trim().toLowerCase().replace(/[\\/]+$/, '');
const RECOMMENDED_EXCLUDES = ['build', 'dist', 'target', 'Library', 'Logs', 'Cache', 'out'];

const fmtElapsed = (sec) => {
  const s = Math.max(0, Number(sec || 0));
  if (s < 60) return `${s} 秒`;
  const m = Math.floor(s / 60);
  return `${m} 分 ${s % 60} 秒`;
};

/** 本地搜索索引配置弹窗：实时任务进度条 + KPI 指标卡 + 分盘统计 + 快捷预设 + 优化压缩。 */
export default function FmIndexModal({
  open, onCancel, idx, busy,
  rootDraft, setRootDraft, rootInput, setRootInput,
  intervalMin, setIntervalMin, excludesText, setExcludesText,
  contentRoots, setContentRoots, budgetMb, setBudgetMb,
  onClear, onOptimize, onSave, onAddWholeDisks, onPickRoot, onAddManual,
}) {
  const [rootStats, setRootStats] = useState([]);

  useEffect(() => {
    if (!open || idx?.running) return;
    let alive = true;
    api('GET', '/api/files/index/status?details=1')
      .then((d) => { if (alive && Array.isArray(d?.roots_stats)) setRootStats(d.roots_stats); })
      .catch(() => {});
    return () => { alive = false; };
  }, [open, idx?.count, idx?.running]);

  const statMap = useMemo(() => {
    const m = new Map();
    rootStats.forEach((r) => m.set(normKey(r.root), r));
    return m;
  }, [rootStats]);

  const usedMb = (idx?.content_used_bytes || 0) / 1048576;
  const budgetPct = budgetMb > 0 ? Math.min(100, Math.round((usedMb / budgetMb) * 100)) : 0;
  const isBudgetFull = budgetMb > 0 && usedMb >= budgetMb * 0.99;
  const isRunning = !!idx?.running;
  const isOptimizing = isRunning && idx?.phase === 'optimizing';
  const isClearing = isRunning && idx?.phase === 'clearing';
  const anyDriveContent = rootDraft.some(
    (r) => isDriveRoot(r) && contentRoots.some((c) => normKey(c) === normKey(r)),
  );

  const applyNameOnly = () => setContentRoots([]);
  const applyRecommendedExcludes = () => {
    const cur = excludesText.split(/[,，]/).map((x) => x.trim()).filter(Boolean);
    const seen = new Set(cur.map((x) => x.toLowerCase()));
    const next = [...cur];
    RECOMMENDED_EXCLUDES.forEach((item) => {
      if (!seen.has(item.toLowerCase())) {
        seen.add(item.toLowerCase());
        next.push(item);
      }
    });
    setExcludesText(next.join(', '));
  };

  return (
    <Modal
      title="本地搜索索引"
      open={open}
      width={620}
      onCancel={onCancel}
      footer={(
        <div className="fm-idx-footer">
          <div className="fm-idx-footer-l">
            <Button
              size="small"
              icon={<CompressOutlined />}
              loading={isOptimizing}
              onClick={onOptimize}
              disabled={isRunning || !idx?.count}
              title="合并 FTS 倒排段、运行 PRAGMA optimize 并压缩释放碎片空间"
            >
              {isOptimizing ? '压缩中…' : '优化压缩'}
            </Button>
            <Button
              size="small"
              danger
              type="text"
              onClick={onClear}
              disabled={isRunning || (!idx?.count && !idx?.last_at)}
            >
              删除索引
            </Button>
          </div>
          <div className="fm-idx-footer-r">
            <Button onClick={onCancel}>{isRunning ? '后台运行' : '取消'}</Button>
            <Button onClick={() => onSave(false)} loading={busy} disabled={isRunning}>保存</Button>
            <Button
              type="primary"
              onClick={() => onSave(true)}
              loading={busy}
              disabled={isRunning}
            >
              {idx?.count ? '保存并扫描' : '建立索引'}
            </Button>
          </div>
        </div>
      )}
    >
      <div className="fm-idx-modal">
        {/* 运行中实时进度条（覆盖优化压缩 / 扫描 / 清库） */}
        {isRunning && (
          <div className="fm-idx-progress">
            <div className="fm-idx-prog-head">
              <span className="fm-idx-prog-title">
                <Spin size="small" />
                {isOptimizing
                  ? (idx.current || '正在优化压缩索引库…')
                  : isClearing
                    ? '正在删除索引并压缩数据库…'
                    : idx.phase === 'scheduled' ? '正在自动更新文件索引…'
                      : `正在扫描：已处理 ${Number(idx.scanned || 0).toLocaleString()} 项`}
              </span>
              <span className="fm-idx-prog-meta">
                {idx.phase !== 'scheduled' && (idx.elapsed_sec > 0 ? `已用 ${fmtElapsed(idx.elapsed_sec)}` : '刚刚开始')}
                {isOptimizing && idx.percent > 0 ? ` · ${idx.percent}%` : ''}
              </span>
            </div>
            <Progress
              percent={isOptimizing ? Math.max(5, Number(idx.percent || 10)) : 100}
              status="active"
              size="small"
              showInfo={false}
              strokeColor="var(--primary)"
            />
            <span className="fm-idx-prog-hint">
              {isOptimizing
                ? '大索引库（数 GB）VACUUM 通常需要数十秒到数分钟，期间可关闭弹窗转后台继续执行。'
                : '扫描期间可正常浏览文件；完成后自动更新统计。'}
            </span>
          </div>
        )}

        {/* 顶部 3 张核心 KPI 指标卡 */}
        <div className="fm-idx-kpis">
          <div className="fm-idx-kpi">
            <span className="lbl">已收录条目</span>
            <strong className="val">{Number(idx?.count || 0).toLocaleString()}</strong>
            <span className="sub">
              {idx?.last_at ? `上次 ${fmtStamp(idx.last_at)}` : '尚未扫描'}
            </span>
          </div>
          <div className="fm-idx-kpi">
            <span className="lbl">索引库体积</span>
            <strong className="val">{fmtBytes(idx?.db_size || 0) || '0 B'}</strong>
            <span className="sub">
              {idx?.last_optimize?.at
                ? `优化省 ${fmtBytes(idx.last_optimize.saved || 0)} · ${idx.last_optimize.elapsed_sec || 0}s`
                : (idx?.last_error_count ? `跳过 ${idx.last_error_count} 无权限目录` : '独立 WAL + 二级索引')}
            </span>
          </div>
          <div className="fm-idx-kpi">
            <span className="lbl">
              正文预算
              {isBudgetFull && <Tag color="orange" style={{ marginLeft: 6, marginRight: 0 }}>已满</Tag>}
            </span>
            <strong className="val">
              {usedMb.toFixed(0)}{budgetMb > 0 ? ` / ${budgetMb} MB` : ' MB'}
            </strong>
            {budgetMb > 0 ? (
              <Progress
                percent={budgetPct}
                size="small"
                showInfo={false}
                strokeColor={budgetPct >= 95 ? '#ef4444' : budgetPct >= 80 ? '#f59e0b' : 'var(--primary)'}
              />
            ) : (
              <span className="sub">不限容量</span>
            )}
          </div>
        </div>

        <div className="fm-idx-sec-row">
          <span className="fm-idx-sec">索引目录</span>
          <div className="fm-idx-presets">
            <button type="button" className="fm-idx-chip-btn" onClick={applyNameOnly}>
              <ThunderboltOutlined /> 仅名称模式（省空间）
            </button>
            <button type="button" className="fm-idx-chip-btn" onClick={applyRecommendedExcludes}>
              推荐排除缓存目录
            </button>
          </div>
        </div>

        {anyDriveContent && (
          <div className="fm-idx-alert">
            <WarningOutlined />
            <span>已对整盘开启正文索引，容易打满预算并使索引库膨胀至数 GB；建议仅对文档/笔记目录开启正文。</span>
          </div>
        )}

        {rootDraft.length ? (
          <div className="fm-idx-roots">
            {rootDraft.map((r) => {
              const st = statMap.get(normKey(r));
              const contentOn = contentRoots.some((c) => normKey(c) === normKey(r));
              return (
                <div className="fm-idx-root" key={r}>
                  <FolderOutlined className="fm-idx-root-ico" />
                  <div className="fm-idx-root-info">
                    <span className="fm-idx-path" title={r}>
                      {r}
                      {isDriveRoot(r) && contentOn && (
                        <Tag color="warning" className="fm-idx-tag">整盘正文</Tag>
                      )}
                    </span>
                    {st && (
                      <span className="fm-idx-rstat">
                        {Number(st.n || 0).toLocaleString()} 项 · {fmtBytes(st.bytes || 0)}
                      </span>
                    )}
                  </div>
                  <Tooltip title="开启后索引该目录文本正文（供「内容:词」检索，占用较大空间）">
                    <span className="fm-idx-sw">
                      <span className="fm-muted">正文</span>
                      <Switch
                        size="small"
                        checked={contentOn}
                        onChange={(on) => setContentRoots((p) => {
                          const k = normKey(r);
                          const has = p.some((x) => normKey(x) === k);
                          if (on && !has) return [...p, r];
                          if (!on && has) return p.filter((x) => normKey(x) !== k);
                          return p;
                        })}
                      />
                    </span>
                  </Tooltip>
                  <Button
                    size="small"
                    type="text"
                    danger
                    icon={<DeleteOutlined />}
                    onClick={() => setRootDraft((p) => p.filter((x) => x !== r))}
                  />
                </div>
              );
            })}
          </div>
        ) : (
          <div className="fm-idx-empty">
            还没选择目录——「全盘」一键扫描所有本地磁盘，或挑选常用文件夹
          </div>
        )}

        <div className="fm-idx-addbar">
          <Button icon={<HddOutlined />} onClick={onAddWholeDisks}>全盘（本地磁盘）</Button>
          <Button icon={<FolderOpenOutlined />} onClick={onPickRoot}>选择文件夹</Button>
          <div className="fm-idx-pathrow" style={{ flex: 1 }}>
            <Input
              value={rootInput}
              placeholder={'粘贴绝对路径，如 D:\\资料'}
              onChange={(e) => setRootInput(e.target.value)}
              onPressEnter={onAddManual}
            />
            <Button onClick={onAddManual} disabled={!rootInput.trim()}>添加</Button>
          </div>
        </div>

        <div className="fm-idx-sec">扫描参数</div>
        <div className="fm-idx-grid">
          <div className="fm-idx-line">
            <span className="fm-idx-label">自动增量</span>
            <InputNumber size="small" min={0} max={1440} value={intervalMin} onChange={(v) => setIntervalMin(v ?? 60)} addonAfter="分钟" />
          </div>
          <div className="fm-idx-line">
            <span className="fm-idx-label">正文预算</span>
            <InputNumber size="small" min={0} max={65536} value={budgetMb} onChange={(v) => setBudgetMb(v ?? 1024)} addonAfter="MB" />
          </div>
        </div>
        <div className="fm-idx-line">
          <span className="fm-idx-label">额外排除</span>
          <Input
            size="small"
            value={excludesText}
            placeholder="目录名，逗号分隔（已默认排除 node_modules / .git / .cache / site-packages 等）"
            onChange={(e) => setExcludesText(e.target.value)}
          />
        </div>
      </div>
    </Modal>
  );
}
