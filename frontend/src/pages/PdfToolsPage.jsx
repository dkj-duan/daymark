import React, { useEffect, useRef, useState } from 'react';
import {
  App as AntApp, Button, Input, InputNumber, Progress, Radio, Select, Space, Tag, Tooltip,
} from 'antd';
import {
  CopyOutlined, FileAddOutlined, FilePdfOutlined, FolderOpenOutlined, SaveOutlined,
  ClearOutlined, ArrowUpOutlined, ArrowDownOutlined, PlayCircleOutlined, PictureOutlined,
  ReloadOutlined, UndoOutlined,
} from '@ant-design/icons';
import { api } from '../api.js';
import '../styles/pdfs.css';

const baseName = (p) => String(p || '').split(/[\\/]/).pop();
const fileUrl = (p) => `/api/videos/file?path=${encodeURIComponent(p)}`;
const fmtMB = (n) => `${(n / 1024 / 1024).toFixed(2)} MB`;

const TOOL_ITEMS = [
  ['merge', '合并'], ['split', '拆分'], ['pages', '页面编辑'], ['compress', '压缩'],
  ['to-images', '转图片'], ['text', '提取文字'], ['protect', '加密'], ['unlock', '解密'],
  ['images', '图片转PDF'],
];

const fmtBytes = (n) => {
  if (n == null) return '';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / 1024 / 1024).toFixed(1)} MB`;
  return `${(n / 1024 / 1024 / 1024).toFixed(2)} GB`;
};

/** 工具箱 · PDF 工具集：合并 / 拆分 / 压缩 / 转图片 / 提取文字 / 加密解密 */
export default function PdfToolsPage() {
  const { message } = AntApp.useApp();
  const [status, setStatus] = useState(null);        // {available, version, hint}
  const [installing, setInstalling] = useState(false);
  const [tool, setTool] = useState('merge');
  const [paths, setPaths] = useState([]);
  const [splitMode, setSplitMode] = useState('range');
  const [ranges, setRanges] = useState('1-3');
  const [dpi, setDpi] = useState(150);
  const [imgFmt, setImgFmt] = useState('png');
  const [userPwd, setUserPwd] = useState('');
  const [ownerPwd, setOwnerPwd] = useState('');
  const [allowPrint, setAllowPrint] = useState(true);
  const [allowCopy, setAllowCopy] = useState(true);
  const [unlockPwd, setUnlockPwd] = useState('');
  const [running, setRunning] = useState(false);
  const [percent, setPercent] = useState(0);
  const [result, setResult] = useState(null);
  // 页级编辑：[{page(1-based), thumb, rotate}]；thumbs 由后端渲染落临时目录
  const [editPages, setEditPages] = useState(null);
  const [thumbsLoading, setThumbsLoading] = useState(false);
  const [thumbsErr, setThumbsErr] = useState('');
  const dragIdxRef = useRef(null);
  const isImagesTool = tool === 'images';
  const [savedMap, setSavedMap] = useState({});   // 临时路径 -> 保存后路径
  const [savingAll, setSavingAll] = useState(false);
  const [targetDir, setTargetDir] = useState('');
  const [dataDir, setDataDir] = useState('');
  const inputRef = useRef(null);

  /* 保存位置（与视频/图片/音频统一）：localStorage + 设置域 + 默认数据目录 */
  useEffect(() => {
    const remembered = (() => {
      try { return localStorage.getItem('vigil_pdfs_outdir') || ''; } catch { return ''; }
    })();
    if (remembered) setTargetDir(remembered);
    api('GET', '/api/settings')
      .then((d) => {
        const saved = d?.pdfs?.output_dir;
        if (saved && !remembered) setTargetDir(saved);
        return api('GET', '/api/data-dir');
      })
      .then((dd) => {
        const base = dd?.data_dir || '';
        if (base) {
          setDataDir(base);
          setTargetDir((prev) => prev || `${base}/pdfs`);
        }
      })
      .catch(() => { /* 稍后手动填 */ });
  }, []);

  useEffect(() => {
    const dir = (targetDir || '').trim();
    if (!dir) return undefined;
    try { localStorage.setItem('vigil_pdfs_outdir', dir); } catch { /* ignore */ }
    const t = setTimeout(() => {
      api('POST', '/api/settings', { pdfs: { output_dir: dir } }).catch(() => { /* ignore */ });
    }, 400);
    return () => clearTimeout(t);
  }, [targetDir]);

  const pickOutDir = async () => {
    const apiObj = window.pywebview?.api;
    if (apiObj?.pick_folder) {
      const dir = await apiObj.pick_folder(targetDir || '');
      if (dir) setTargetDir(dir);
      return;
    }
    message.info('浏览器模式请粘贴输出目录绝对路径');
  };

  useEffect(() => {
    api('GET', '/api/pdfs/status').then(setStatus).catch(() => setStatus({ available: false }));
  }, []);

  const install = async () => {
    setInstalling(true);
    try {
      const r = await api('POST', '/api/pdfs/install', {});
      if (r.ok) {
        message.success(r.message || 'PDF 支持安装成功');
        setStatus(await api('GET', '/api/pdfs/status'));
      } else {
        message.error(r.message || '安装失败');
      }
    } catch (e) {
      message.error(e.message);
    } finally {
      setInstalling(false);
    }
  };

  /* 桌面端走原生对话框；浏览器/拖放场景把文件流上传换回路径 */
  const pickFiles = async () => {
    const apiObj = window.pywebview?.api;
    const bridge = isImagesTool ? apiObj?.pick_image_files : apiObj?.pick_pdf_files;
    if (bridge) {
      const picked = await bridge();
      if (picked?.length) addPaths(picked);
      return;
    }
    inputRef.current?.click();
  };

  const uploadDropped = async (files) => {
    const okRe = isImagesTool
      ? /\.(jpe?g|png|bmp|gif|tiff?|webp)$/i
      : /\.pdf$/i;
    const hide = message.loading(`正在导入 ${files.length} 个${isImagesTool ? '图片' : 'PDF'}…`, 0);
    const got = [];
    try {
      for (const f of files) {
        if (!okRe.test(f.name || '')) {
          message.warning(`仅支持${isImagesTool ? '图片' : 'PDF'}：${f.name}`);
          continue;
        }
        const res = await fetch(`/api/compare/upload?name=${encodeURIComponent(f.name)}`,
          { method: 'POST', body: f });
        const d = await res.json().catch(() => ({}));
        if (!res.ok || !d.path) throw new Error(d.error || `导入失败（HTTP ${res.status}）`);
        got.push(d.path);
      }
    } catch (e) {
      message.error(e.message);
    } finally {
      hide();
    }
    if (got.length) addPaths(got);
  };

  const addPaths = (list) => {
    setPaths((prev) => {
      const next = [...prev];
      let dup = 0;
      for (const p of list) {
        const s = String(p || '').trim();
        if (!s) continue;
        if (next.some((x) => x.toLowerCase() === s.toLowerCase())) { dup += 1; continue; }
        next.push(s);
      }
      if (dup) message.warning(`${dup} 个文件已在列表里`);
      return next;
    });
    setResult(null);
  };

  const removeAt = (i) => { setPaths((prev) => prev.filter((_, k) => k !== i)); setResult(null); };
  const move = (i, d) => setPaths((prev) => {
    const next = [...prev];
    const j = i + d;
    if (j < 0 || j >= next.length) return prev;
    [next[i], next[j]] = [next[j], next[i]];
    return next;
  });

  const buildOptions = () => {
    if (tool === 'split') return { mode: splitMode, ranges };
    if (tool === 'to-images') return { dpi, format: imgFmt, ranges };
    if (tool === 'images') return { dpi };
    if (tool === 'pages') {
      return { pages: (editPages || []).map((p) => ({ page: p.page - 1, rotate: p.rotate })) };
    }
    if (tool === 'text') return { ranges };
    if (tool === 'protect') return { user_pwd: userPwd, owner_pwd: ownerPwd,
      allow_print: allowPrint, allow_copy: allowCopy };
    if (tool === 'unlock') return { password: unlockPwd };
    return {};
  };

  const pollJob = async (id) => {
    for (let i = 0; i < 1800; i += 1) {
      // eslint-disable-next-line no-await-in-loop
      await new Promise((r) => { setTimeout(r, 700); });
      try {
        // eslint-disable-next-line no-await-in-loop
        const p = await api('GET', `/api/pdfs/progress?job_id=${encodeURIComponent(id)}`);
        setPercent(p.percent || 0);
        if (p.status === 'done') {
          setResult(p.result || { files: [] });
          setRunning(false);
          setPercent(100);
          message.success('处理完成，预览满意后点「保存」');
          return;
        }
        if (p.status === 'error') {
          setRunning(false);
          message.error(p.error || '处理失败');
          return;
        }
      } catch { /* 轮询抖动继续 */ }
    }
    setRunning(false);
    message.error('任务超时');
  };

  const run = async () => {
    if (tool === 'images' ? !paths.length : !paths.length) {
      message.warning(isImagesTool ? '请先添加图片' : '请先添加 PDF 文件');
      return;
    }
    if (tool === 'merge' && paths.length < 2) { message.warning('合并至少需要两个 PDF'); return; }
    if (tool === 'protect' && (userPwd || '').length < 4) {
      message.warning('打开密码至少 4 位'); return;
    }
    if (tool === 'pages' && (!editPages || !editPages.length)) {
      message.warning('请至少保留一页'); return;
    }
    setRunning(true);
    setPercent(5);
    setSavedMap({});
    try {
      const d = await api('POST', '/api/pdfs/process', {
        tool, paths, options: buildOptions(),
      });
      if (d.job_id) {
        await pollJob(d.job_id);
      } else {
        // 兼容：后端若未异步直接回结果
        setResult(d);
        setRunning(false);
        message.success('处理完成');
      }
    } catch (e) {
      setRunning(false);
      message.error(e.message);
    }
  };

  /* 页级编辑操作 */
  const rotatePageAt = (i) => setEditPages(
    (prev) => prev.map((p, k) => (k === i ? { ...p, rotate: (p.rotate + 90) % 360 } : p)));
  const removePageAt = (i) => setEditPages((prev) => prev.filter((_, k) => k !== i));
  const reorderPages = (from, to) => setEditPages((prev) => {
    if (from == null || to == null || from === to) return prev;
    const next = [...prev];
    const [moved] = next.splice(from, 1);
    next.splice(to, 0, moved);
    return next;
  });

  const saveItems = async (items) => {
    setSavingAll(true);
    try {
      const d = await api('POST', '/api/pdfs/save', { items });
      // 服务端按 items 顺序返回 saved，一一对应回填
      setSavedMap((prev) => {
        const next = { ...prev };
        d.saved.forEach((s, i) => { if (items[i]) next[items[i].path] = s.path; });
        return next;
      });
      message.success(`已保存 ${d.saved.length} 个文件 → ${d.path}`);
    } catch (e) {
      message.error(e.message || '保存失败');
    } finally {
      setSavingAll(false);
    }
  };

  const saveOne = (item) => {
    if (savedMap[item.path]) {
      const apiObj = window.pywebview?.api;
      if (apiObj?.open_path) apiObj.open_path(savedMap[item.path]);
      else message.info(`已保存：${savedMap[item.path]}`);
      return;
    }
    saveItems([item]);
  };

  const openSaveDir = async () => {
    const apiObj = window.pywebview?.api;
    const dir = (targetDir || '').trim();
    if (apiObj?.open_path && dir) await apiObj.open_path(dir);
    else if (dir) message.info(`保存位置：${dir}`);
  };

  /* 页级编辑缩略图：进入工具或换文件时渲染 */
  useEffect(() => {
    if (tool !== 'pages' || !paths.length) {
      setEditPages(null);
      setThumbsErr('');
      return undefined;
    }
    let alive = true;
    setThumbsLoading(true);
    setThumbsErr('');
    api('POST', '/api/pdfs/thumbs', { src: paths[0] })
      .then((d) => {
        if (!alive) return;
        setEditPages((d.pages || []).map((p) => ({
          page: p.page, thumb: p.path, rotate: 0,
        })));
      })
      .catch((e) => { if (alive) setThumbsErr(e.message || '缩略图加载失败'); })
      .finally(() => { if (alive) setThumbsLoading(false); });
    return () => { alive = false; };
  }, [tool, paths]);

  const reloadThumbs = () => {
    // 重置：重新走一遍 effect（清空 editPages 触发不了，直接拉一次）
    if (!paths.length) return;
    let alive = true;
    setThumbsLoading(true);
    setThumbsErr('');
    api('POST', '/api/pdfs/thumbs', { src: paths[0] })
      .then((d) => {
        if (!alive) return;
        setEditPages((d.pages || []).map((p) => ({
          page: p.page, thumb: p.path, rotate: 0,
        })));
      })
      .catch((e) => { if (alive) setThumbsErr(e.message || '缩略图加载失败'); })
      .finally(() => { if (alive) setThumbsLoading(false); });
  };

  const copyText = async () => {
    const full = (result?.pages || []).map((p) => p.text).join('\n\n');
    if (!full) return;
    try {
      await navigator.clipboard.writeText(full);
      message.success('已复制全部文字');
    } catch {
      message.warning('复制失败，请手动选中');
    }
  };

  const probed = status !== null;
  const ready = !!status?.available;

  return (
    <div className="page pdfs-screen">
      <div className="pdfs-head">
        <div className="pdfs-head-txt">
          <h3>PDF 工具集
            {probed ? (
              <Tag color={ready ? 'blue' : 'red'}>{ready ? `PyMuPDF ${status.version || ''}` : '组件未安装'}</Tag>
            ) : (
              <Tag color="default">检测中…</Tag>
            )}
          </h3>
          <div className="pdfs-sub">合并 · 拆分 · 页面编辑 · 压缩 · 转图片 · 提取文字 · 加密 / 解密 · 图片转 PDF，全程本地处理</div>
        </div>
        <Space wrap>
          <Button size="large" icon={<FileAddOutlined />} onClick={pickFiles}>
            {isImagesTool ? '添加图片' : '添加 PDF'}
          </Button>
          <Button type="primary" size="large" icon={<PlayCircleOutlined />}
            loading={running} disabled={!ready} onClick={run}>
            开始处理
          </Button>
        </Space>
        <input ref={inputRef} type="file"
          accept={isImagesTool
            ? '.jpg,.jpeg,.png,.bmp,.gif,.tif,.tiff,.webp,image/*'
            : 'application/pdf,.pdf'} multiple hidden
          onChange={(e) => {
            const files = Array.from(e.target.files || []);
            e.target.value = '';
            if (files.length) uploadDropped(files);
          }} />
      </div>

      {probed && !ready && (
        <div className="pdfs-install">
          <span>{status.hint || '未安装 PyMuPDF'}</span>
          <Button size="small" type="primary" ghost loading={installing} onClick={install}>
            {installing ? '安装中，约 1 分钟…' : '一键安装 PDF 支持'}
          </Button>
        </div>
      )}

      {/* 保存位置（与视频/图片/音频统一）：处理结果先临时预览，点「保存」写入这里 */}
      <div className="card pdfs-outdir">
        <span className="pdfs-opt-label">保存位置</span>
        <Input
          size="small"
          placeholder={dataDir ? `${dataDir}/pdfs` : '默认数据目录/pdfs'}
          value={targetDir}
          onChange={(e) => setTargetDir(e.target.value)}
          title={dataDir ? `数据目录：${dataDir}` : '默认保存到软件数据目录'}
        />
        <Button size="small" icon={<FolderOpenOutlined />} onClick={pickOutDir}
          title="选择文件夹（留空则存数据目录）" />
        <span className="pdfs-hint">写入 保存位置/daymark-pdfs-日期/ 子文件夹</span>
      </div>

      <div
        className="pdfs-drop"
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault();
          const files = Array.from(e.dataTransfer.files || []);
          if (files.length) uploadDropped(files);
        }}
      >
        <div className="pdfs-tools">
          {TOOL_ITEMS.map(([key, label]) => (
            <button key={key} type="button"
              className={`pdfs-tool${tool === key ? ' on' : ''}`}
              onClick={() => {
                setTool(key);
                setResult(null);
                if (key !== 'pages') setEditPages(null);
              }}>
              {label}
            </button>
          ))}
        </div>

        <div className="pdfs-files card">
          <div className="pdfs-files-head">
            <span><FilePdfOutlined /> 文件列表
              {tool === 'merge' && <span className="pdfs-hint">（按此顺序合并）</span>}
              {tool === 'images' && <span className="pdfs-hint">（按此顺序合成，每图一页）</span>}
              {['split', 'compress', 'to-images', 'text', 'protect', 'unlock', 'pages'].includes(tool)
                && <span className="pdfs-hint">（仅第一个文件参与处理）</span>}
            </span>
            <Space size={4}>
              <Button size="small" type="text" icon={<FileAddOutlined />} onClick={pickFiles}>添加</Button>
              <Button size="small" type="text" danger icon={<ClearOutlined />}
                disabled={!paths.length} onClick={() => { setPaths([]); setResult(null); }}>清空</Button>
            </Space>
          </div>
          {paths.length ? (
            <div className="pdfs-file-list">
              {paths.map((p, i) => (
                <div key={p} className="pdfs-file-row">
                  <span className="idx">{i + 1}</span>
                  <span className="name" title={p}>{baseName(p)}</span>
                  <span className="dir" title={p}>{p}</span>
                  <Space size={0}>
                    {tool === 'merge' && (
                      <>
                        <Button size="small" type="text" icon={<ArrowUpOutlined />}
                          disabled={i === 0} onClick={() => move(i, -1)} title="上移" />
                        <Button size="small" type="text" icon={<ArrowDownOutlined />}
                          disabled={i === paths.length - 1} onClick={() => move(i, 1)} title="下移" />
                      </>
                    )}
                    <Button size="small" type="text" danger icon={<ClearOutlined />}
                      onClick={() => removeAt(i)} title="移除" />
                  </Space>
                </div>
              ))}
            </div>
          ) : (
            <div className="pdfs-empty" onClick={pickFiles}>
              {isImagesTool ? <PictureOutlined className="icon" /> : <FilePdfOutlined className="icon" />}
              <div className="t1">点击选择，或把{isImagesTool ? '图片' : ' PDF'}拖到这里</div>
              <div className="t2">{isImagesTool ? '单图最大 100MB · 一次最多 30 张' : '单文件最大 500MB · 一次最多 30 个'}</div>
            </div>
          )}
        </div>

        {tool === 'pages' && (
          paths.length ? (
            <div className="pdfs-pages card">
              <div className="pdfs-pages-head">
                <span>页面编辑
                  <span className="pdfs-hint">拖拽缩略图排序 · 旋转 / 删除页面 · 「开始处理」导出新 PDF</span>
                </span>
                <Space size={6}>
                  <span className="pdfs-hint">{editPages?.length ?? 0} 页</span>
                  <Button size="small" icon={<UndoOutlined />} disabled={!editPages}
                    onClick={reloadThumbs}>重置</Button>
                </Space>
              </div>
              {thumbsLoading ? (
                <div className="pdfs-pages-loading"><ReloadOutlined spin /> 正在渲染缩略图…</div>
              ) : thumbsErr ? (
                <div className="pdfs-pages-loading">{thumbsErr}</div>
              ) : (
                <div className="pdfs-pages-grid">
                  {(editPages || []).map((p, i) => (
                    <div
                      key={`${p.page}-${i}`}
                      className="pdfs-page-card"
                      draggable
                      onDragStart={(e) => {
                        dragIdxRef.current = i;
                        e.dataTransfer.effectAllowed = 'move';
                      }}
                      onDragOver={(e) => e.preventDefault()}
                      onDrop={(e) => {
                        e.preventDefault();
                        reorderPages(dragIdxRef.current, i);
                        dragIdxRef.current = null;
                      }}
                      onDragEnd={() => { dragIdxRef.current = null; }}
                    >
                      <div className="ph">
                        <img
                          src={fileUrl(p.thumb)}
                          alt={`第${p.page}页`}
                          style={{
                            transform: `rotate(${p.rotate}deg)`,
                            ...(p.rotate % 180 === 90
                              ? { width: 'auto', height: 96 }
                              : {}),
                          }}
                        />
                        <span className="no">{p.page}{p.rotate ? ` · ${p.rotate}°` : ''}</span>
                      </div>
                      <div className="ops">
                        <Button size="small" type="text" icon={<ReloadOutlined />}
                          onClick={() => rotatePageAt(i)} title="旋转 90°" />
                        <Button size="small" type="text" danger icon={<ClearOutlined />}
                          onClick={() => removePageAt(i)} title="删除该页" />
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          ) : (
            <div className="pdfs-pages card pdfs-pages-loading">先在上方添加一个 PDF</div>
          )
        )}

        <div className="pdfs-opts card">
          <div className="pdfs-opts-row">
            {tool === 'split' && (
              <>
                <Radio.Group value={splitMode} onChange={(e) => setSplitMode(e.target.value)}
                  optionType="button" buttonStyle="solid"
                  options={[{ value: 'range', label: '抽取页码' }, { value: 'each', label: '每页一份' }]} />
                {splitMode === 'range' && (
                  <Input value={ranges} onChange={(e) => setRanges(e.target.value)}
                    placeholder="页码，如 1-3,5" style={{ width: 160 }} />
                )}
              </>
            )}
            {tool === 'to-images' && (
              <>
                <span className="pdfs-opt-label">DPI</span>
                <InputNumber min={72} max={300} value={dpi} onChange={(v) => setDpi(v || 150)} />
                <Select value={imgFmt} onChange={setImgFmt} style={{ width: 96 }}
                  options={[{ value: 'png' }, { value: 'jpg' }]} />
                <Input value={ranges} onChange={(e) => setRanges(e.target.value)}
                  placeholder="页码（空=全部），如 1-3,5" style={{ width: 190 }} />
              </>
            )}
            {tool === 'text' && (
              <Input value={ranges} onChange={(e) => setRanges(e.target.value)}
                placeholder="页码（空=全部），如 1-3,5" style={{ width: 220 }} />
            )}
            {tool === 'images' && (
              <>
                <span className="pdfs-opt-label">DPI</span>
                <InputNumber min={72} max={300} value={dpi} onChange={(v) => setDpi(v || 150)} />
                <span className="pdfs-hint">每张图片一页，页面尺寸 = 像素 ÷ DPI</span>
              </>
            )}
            {tool === 'pages' && (
              <span className="pdfs-hint">在上方缩略图里排序 / 旋转 / 删除，然后点「开始处理」导出</span>
            )}
            {tool === 'protect' && (
              <>
                <Input.Password value={userPwd} onChange={(e) => setUserPwd(e.target.value)}
                  placeholder="打开密码（至少 4 位）" style={{ width: 200 }} />
                <Input.Password value={ownerPwd} onChange={(e) => setOwnerPwd(e.target.value)}
                  placeholder="权限密码（可留空）" style={{ width: 200 }} />
                <label className="pdfs-check">
                  <input type="checkbox" checked={allowPrint}
                    onChange={(e) => setAllowPrint(e.target.checked)} /> 允许打印
                </label>
                <label className="pdfs-check">
                  <input type="checkbox" checked={allowCopy}
                    onChange={(e) => setAllowCopy(e.target.checked)} /> 允许复制文字
                </label>
              </>
            )}
            {tool === 'unlock' && (
              <Input.Password value={unlockPwd} onChange={(e) => setUnlockPwd(e.target.value)}
                placeholder="该 PDF 的打开密码" style={{ width: 240 }} />
            )}
            {['merge', 'compress'].includes(tool) && (
              <span className="pdfs-hint">
                {tool === 'merge' ? '输出按上方顺序拼接为一个 PDF' : '重建文件结构并压缩流，体积通常变小'}
              </span>
            )}
            <div className="spacer" />
          </div>
        </div>

        {running && (
          <div className="pdfs-result card pdfs-progress">
            <Progress percent={percent} size="small" />
            <span className="pdfs-hint">处理中，大文件需要一些时间…</span>
          </div>
        )}

        {result && (
          <div className="pdfs-result card">
            {result.tool === 'text' ? (
              <>
                <div className="pdfs-result-head">
                  <span>提取结果 · {result.count} 页 · {result.chars} 字</span>
                  <Button size="small" type="text" icon={<CopyOutlined />} onClick={copyText}>复制全部</Button>
                </div>
                <div className="pdfs-textout">
                  {result.pages.map((p) => (
                    <div key={p.page} className="pdfs-text-page">
                      <span className="no">第 {p.page} 页</span>
                      <pre>{p.text || '（本页无文字）'}</pre>
                    </div>
                  ))}
                </div>
              </>
            ) : (
              <>
                <div className="pdfs-result-head">
                  <span>
                    已生成 {result.count} 个文件
                    {result.pages ? ` · 共 ${result.pages} 页` : ''}
                    <span className="pdfs-hint">（预览满意后点「保存」写入保存位置）</span>
                  </span>
                  <Space size={6}>
                    <Button size="small" type="primary" icon={<SaveOutlined />}
                      loading={savingAll}
                      disabled={!result.files?.length}
                      onClick={() => saveItems(result.files)}>
                      全部保存
                    </Button>
                    <Button size="small" icon={<FolderOpenOutlined />} onClick={openSaveDir}
                      title={(targetDir || '').trim() || '默认数据目录/pdfs'}>
                      打开保存位置
                    </Button>
                  </Space>
                </div>
                {result.before != null && (
                  <div className="pdfs-stats">
                    <Tag>{fmtBytes(result.before)} → {fmtBytes(result.after)}</Tag>
                    <Tag color={result.ratio > 0 ? 'green' : 'orange'}>
                      {result.ratio > 0 ? `缩小 ${result.ratio}%` : '几乎无可压缩空间'}
                    </Tag>
                  </div>
                )}
                {/* 单 PDF 产物直接内嵌预览 */}
                {result.files?.length === 1 && result.files[0].name.endsWith('.pdf') && (
                  <iframe
                    className="pdfs-preview"
                    src={`/api/videos/file?path=${encodeURIComponent(result.files[0].path)}`}
                    title="预览"
                  />
                )}
                {/* 转图片：缩略图网格 */}
                {result.files?.length > 1 && result.files[0].name.match(/\.(png|jpg)$/i) && (
                  <div className="pdfs-img-grid">
                    {result.files.map((f) => (
                      <a key={f.path} className="pdfs-img-cell" target="_blank" rel="noreferrer"
                        href={`/api/videos/file?path=${encodeURIComponent(f.path)}`}>
                        <img src={`/api/videos/file?path=${encodeURIComponent(f.path)}`} alt={f.name} />
                        <span>{f.name}</span>
                      </a>
                    ))}
                  </div>
                )}
                <div className="pdfs-file-list">
                  {result.files.map((f) => {
                    const savedPath = savedMap[f.path];
                    return (
                      <div key={f.path} className="pdfs-file-row">
                        <FilePdfOutlined className="icon" />
                        <span className="name" title={f.name}>{f.name}</span>
                        <span className="dir">{fmtBytes(f.size)}</span>
                        {savedPath ? (
                          <Tooltip title={savedPath}>
                            <Button size="small" type="text" icon={<FolderOpenOutlined />}
                              onClick={() => {
                                const apiObj = window.pywebview?.api;
                                if (apiObj?.open_path) apiObj.open_path(savedPath);
                                else message.info(`已保存：${savedPath}`);
                              }}>已保存</Button>
                          </Tooltip>
                        ) : (
                          <Button size="small" type="text" icon={<SaveOutlined />}
                            onClick={() => saveOne(f)}
                            title="保存到保存位置">保存</Button>
                        )}
                      </div>
                    );
                  })}
                </div>
              </>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
