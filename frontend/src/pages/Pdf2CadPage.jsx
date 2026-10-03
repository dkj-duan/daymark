import React, { useCallback, useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Checkbox, InputNumber, Select, Space, Spin, Tag } from 'antd';
import {
  FilePdfOutlined, ReloadOutlined, ScanOutlined, SelectOutlined,
} from '@ant-design/icons';
import { api } from '../api.js';
import { allowUserPath } from '../util.js';

const hasBridge = () => typeof window !== 'undefined' && !!window.pywebview?.api;

async function uploadPdf(file, onProgress) {
  if (hasBridge() && typeof file === 'string') {
    return { path: file, name: file.split(/[\\/]/).pop() };
  }
  const res = await fetch(`/api/pdf2cad/upload?name=${encodeURIComponent(file.name)}`, {
    method: 'POST',
    headers: { 'Content-Type': 'application/octet-stream' },
    body: file,
  });
  const d = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(d.error || `HTTP ${res.status}`);
  return d;
}

/** PDF → CAD（DXF）：矢量图纸还原为可编辑几何。
 *  只接受矢量 PDF；扫描件明确拒绝。界面不显示文件大小。 */
export default function Pdf2CadPage() {
  const { message } = AntApp.useApp();
  const [pdfPath, setPdfPath] = useState(null);       // 服务端路径
  const [pdfName, setPdfName] = useState('');
  const [preview, setPreview] = useState(null);       // base64 PNG
  const [unit, setUnit] = useState('mm');
  const [textMode, setTextMode] = useState('auto');
  const [fitText, setFitText] = useState(true);
  const [busy, setBusy] = useState('');               // '' | 'upload' | 'preview' | 'convert' | 'install'
  const [saving, setSaving] = useState(false);
  const [previewTab, setPreviewTab] = useState('pdf'); // pdf | dxf
  const [dxfPreview, setDxfPreview] = useState(null);
  const [dxfBusy, setDxfBusy] = useState(false);
  const [viewer, setViewer] = useState(null);          // {src, title} | null
  const [result, setResult] = useState(null);
  const fileRef = useRef(null);
  const dropRef = useRef(null);

  const loadPreview = useCallback(async (path) => {
    setBusy('preview');
    try {
      const d = await api('POST', '/api/pdf2cad/preview', { path, page: 1 });
      setPreview(d.image);
    } catch (e) {
      setPreview(null);
      message.warning(`预览失败：${e.message}`);
    }
    setBusy('');
  }, [message]);

  const pickFiles = async (files) => {
    // 兼容四种入口形态：File 数组（input/drop）、单个 File、桥路径字符串、
    // 桥返回的路径数组。File 对象在 WebView2 桥模式下可能带 path 属性。
    let f = Array.isArray(files) ? files[0] : files;
    if (f && typeof f === 'object' && typeof f.path === 'string' && f.path) {
      f = f.path;
    }
    if (!f) return;
    console.info('[pdf2cad] 选择结果:', typeof f, typeof f === 'string' ? f : f?.name);
    const nameOf = typeof f === 'string'
      ? f.split(/[\\/]/).pop()
      : (f.name || '');
    if (!/\.pdf$/i.test(nameOf)) {
      message.warning(`请选择 PDF 文件（拿到的是 ${nameOf || typeof f}）`);
      return;
    }
    setBusy('upload');
    setResult(null);
    setPreview(null);
    try {
      if (typeof f === 'string') {
        // 桌面端：本地路径直用（不过服务端，大文件零拷贝）
        setPdfPath(f);
        setPdfName(nameOf);
        await loadPreview(f);
      } else {
        const d = await uploadPdf(f);
        setPdfPath(d.path);
        setPdfName(d.name || nameOf);
        await loadPreview(d.path);
      }
    } catch (e) {
      message.error(e.message);
    }
    setBusy('');
  };

  const onPickBridge = async () => {
    const apiObj = typeof window !== 'undefined' ? window.pywebview?.api : null;
    if (!apiObj?.pick_compare_file) {
      message.info('选择文件需在桌面端使用；浏览器模式请用拖入方式');
      return;
    }
    try {
      const p = await apiObj.pick_compare_file('all');
      if (!p) return;                      // 用户取消
      allowUserPath(p);
      await pickFiles(p);
    } catch (e) {
      message.error(`选择文件失败：${e?.message || e}`);
    }
  };

  const doConvert = async () => {
    if (!pdfPath || busy) return;
    setBusy('convert');
    try {
      const d = await api('POST', '/api/pdf2cad/convert', {
        path: pdfPath, unit, text_mode: fitText ? textMode : 'path', tolerance: 0.35,
      });
      setResult(d);
      setDxfPreview(null);
      setPreviewTab('pdf');
      message.success(`转换完成：${d.entities} 个图元，可点「DXF 效果」对比预览`);
    } catch (e) {
      message.error(e.message);
    }
    setBusy('');
  };

  const showDxfPreview = useCallback(async () => {
    if (!result?.file) return;
    if (dxfPreview) { setPreviewTab('dxf'); return; }   // 已渲染过直接显示
    setDxfBusy(true);
    try {
      const d = await api('POST', '/api/pdf2cad/render', { file: result.file });
      setDxfPreview(d.image);  // base64 SVG：矢量缩放永不发虚
      setPreviewTab('dxf');
    } catch (e) {
      message.error(`${e.message}`);
    }
    setDxfBusy(false);
  }, [result, dxfPreview, message]);

  const installDeps = async () => {
    setBusy('install');
    try {
      const r = await api('POST', '/api/pdf2cad/install', {});
      if (r.ok) message.success(r.message);
      else message.error(r.message);
    } catch (e) { message.error(e.message); }
    setBusy('');
  };

  /* 保存 DXF：桌面端选目录后端落盘（WebView2 里 href/<a download> 不落盘）；
     浏览器端走下载链接。 */
  const saveDxf = async () => {
    if (!result?.file) return;
    const bridge = typeof window !== 'undefined' ? window.pywebview?.api : null;
    if (bridge?.pick_folder) {
      try {
        const dir = await bridge.pick_folder();
        if (!dir) return;                       // 用户取消
        setSaving(true);
        const r = await api('POST', '/api/pdf2cad/save',
                            { file: result.file, target_dir: dir });
        message.success(`已保存到 ${r.path}`);
      } catch (e) { message.error(e.message); }
      setSaving(false);
      return;
    }
    location.href = result.download;
  };

  const onDrop = (e) => {
    e.preventDefault();
    dropRef.current?.classList.remove('drag');
    pickFiles(e.dataTransfer?.files);
  };

  return (
    <div className="page p2c-screen">
      <header className="p2c-head">
        <div className="p2c-head-main">
          <h3>
            <span className="p2c-head-icon"><FilePdfOutlined /></span>
            PDF 转 CAD
          </h3>
          <p className="p2c-sub">
            矢量 PDF 图纸还原为可编辑 DXF（圆是圆、弧是弧、文字可编辑）· 数据不出本机
          </p>
        </div>
      </header>

      <div className="p2c-split">
        <section className="card p2c-io">
          <div className="p2c-io-head">
            <span className="p2c-io-title">{pdfName || '选择 PDF 图纸'}</span>
            <Space size={8}>
              <Button size="small" icon={<FolderOpenIcon />} onClick={hasBridge() ? onPickBridge : () => fileRef.current?.click()}>
                选择文件
              </Button>
              {pdfPath && (
                <Button size="small" type="text" icon={<ReloadOutlined />}
                        disabled={!!busy} onClick={() => loadPreview(pdfPath)} />
              )}
            </Space>
          </div>

          <input ref={fileRef} type="file" accept=".pdf" hidden
                 onChange={(e) => { pickFiles(e.target.files); e.target.value = ''; }} />

          {!pdfPath && (
            <div ref={dropRef} className="p2c-drop"
                 onDragOver={(e) => { e.preventDefault(); dropRef.current?.classList.add('drag'); }}
                 onDragLeave={() => dropRef.current?.classList.remove('drag')}
                 onDrop={onDrop}
                 onClick={() => (hasBridge() ? onPickBridge() : fileRef.current?.click())}>
              <ScanOutlined className="p2c-drop-ico" />
              <p>拖入 PDF 图纸，或点击选择</p>
              <span>矢量 PDF（CAD 软件导出）可完美还原；扫描件无法转换，会明确提示</span>
            </div>
          )}

          {busy === 'upload' && <div className="p2c-loading"><Spin /> 上传中…</div>}
          {busy === 'preview' && <div className="p2c-loading"><Spin /> 渲染预览…</div>}

          {pdfPath && preview && (
            <div className="p2c-preview">
              <div className="p2c-preview-tabs">
                <button type="button"
                        className={`p2c-ptab${previewTab === 'pdf' ? ' on' : ''}`}
                        onClick={() => setPreviewTab('pdf')}>原 PDF</button>
                <button type="button"
                        className={`p2c-ptab${previewTab === 'dxf' ? ' on' : ''}`}
                        disabled={!result?.file}
                        onClick={() => showDxfPreview()}
                        title={result?.file ? '' : '转换完成后可查看'}>DXF 效果</button>
              </div>
              {previewTab === 'dxf' && dxfBusy ? (
                <div className="p2c-loading"><Spin /> 渲染 DXF…</div>
              ) : (
                <img
                  className={previewTab === 'dxf' ? 'dxf-dark' : ''}
                  src={previewTab === 'dxf' && dxfPreview
                    ? `data:image/svg+xml;base64,${dxfPreview}`
                    : `data:image/png;base64,${preview}`}
                  alt={previewTab === 'dxf' ? 'DXF 效果' : 'PDF 预览'}
                  onClick={() => setViewer({
                    src: previewTab === 'dxf' && dxfPreview
                      ? `data:image/svg+xml;base64,${dxfPreview}`
                      : `data:image/png;base64,${preview}`,
                    title: previewTab === 'dxf' ? 'DXF 效果' : '原 PDF',
                  })} />
              )}
            </div>
          )}

          {result && (
            <div className="p2c-result card">
              <div className="p2c-result-head">
                <Tag color="green">转换完成</Tag>
                <span>{result.pages} 页 · {result.entities} 个图元</span>
              </div>
              <div className="p2c-stats">
                <span>直线 {result.lines}</span>
                <span>圆 {result.circles}</span>
                <span>圆弧 {result.arcs}</span>
                <span>多段线 {result.polylines}</span>
                <span>文字 {result.texts}</span>
                <span>图层 {result.layers}</span>
              </div>
              <Button type="primary" icon={<DownloadIcon />} loading={saving}
                      onClick={saveDxf}>
                保存 DXF
              </Button>
            </div>
          )}
        </section>

        <section className="card p2c-config">
          <div className="p2c-cfg-head">转换设置</div>
          <div className="p2c-fields">
            <div className="p2c-field">
              <label>图形单位</label>
              <Select value={unit} onChange={setUnit} style={{ width: '100%' }}
                      options={[
                        { value: 'mm', label: '毫米（1:1，推荐）' },
                        { value: 'cm', label: '厘米' },
                        { value: 'inch', label: '英寸' },
                        { value: 'pt', label: '磅（PDF 原始坐标）' },
                      ]} />
            </div>
            <div className="p2c-field">
              <label>文字模式</label>
              <Select value={textMode} onChange={setTextMode} style={{ width: '100%' }}
                      disabled={!fitText}
                      options={[
                        { value: 'auto', label: '自动（推荐）' },
                        { value: 'tt', label: '可编辑文字（TEXT 实体）' },
                        { value: 'path', label: '转几何线条' },
                      ]} />
            </div>
            <div className="p2c-field">
              <Checkbox checked={fitText}
                        onChange={(e) => setFitText(e.target.checked)}>
                输出可编辑文字（编码不可靠时自动转几何）
              </Checkbox>
            </div>
            <div className="p2c-note">
              圆与圆弧会从 PDF 曲线中拟合还原（微米级精度），而不是打散成折线；
              颜色、线宽、虚线映射为图层与线型。
            </div>
          </div>
          <div className="p2c-actions">
            <Button type="primary" block size="large" icon={<SelectOutlined />}
                    loading={busy === 'convert'} disabled={!pdfPath || !!busy}
                    onClick={doConvert}>
              {busy === 'convert' ? '转换中…' : '转换为 DXF'}
            </Button>
            <Button block disabled={busy === 'install'} onClick={installDeps}>
              {busy === 'install' ? '安装中…' : 'DXF 组件'}
            </Button>
          </div>
        </section>
      </div>
      {viewer && (
        <ImageViewer viewer={viewer} onClose={() => setViewer(null)} />
      )}
    </div>
  );
}

/* ---------------- 全屏图片查看器：滚轮缩放 / 拖拽平移 / Esc 关闭 ---------------- */

function ImageViewer({ viewer, onClose }) {
  const [scale, setScale] = useState(1);
  const [offset, setOffset] = useState({ x: 0, y: 0 });
  const stageRef = useRef(null);
  const drag = useRef({ on: false, sx: 0, sy: 0, ox: 0, oy: 0 });

  // 换图/关闭时复位
  useEffect(() => {
    setScale(1);
    setOffset({ x: 0, y: 0 });
  }, [viewer?.src]);

  useEffect(() => {
    const onKey = (e) => {
      if (e.key === 'Escape') onClose();
      if (e.key === '0') { setScale(1); setOffset({ x: 0, y: 0 }); }
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  }, [onClose]);

  const clampScale = (v) => Math.max(0.2, Math.min(12, v));

  const zoomAt = useCallback((factor, cx, cy) => {
    setScale((old) => {
      const next = clampScale(old * factor);
      const k = next / old;
      // 以指针为中心缩放：调整平移使指针下的内容点保持不动
      setOffset((o) => ({
        x: cx - (cx - o.x) * k,
        y: cy - (cy - o.y) * k,
      }));
      return next;
    });
  }, []);

  const onWheel = (e) => {
    e.preventDefault();
    const rect = stageRef.current?.getBoundingClientRect();
    if (!rect) return;
    const factor = e.deltaY < 0 ? 1.15 : 1 / 1.15;
    zoomAt(factor, e.clientX - rect.left - rect.width / 2,
           e.clientY - rect.top - rect.height / 2);
  };

  const onPointerDown = (e) => {
    drag.current = { on: true, sx: e.clientX, sy: e.clientY, ox: offset.x, oy: offset.y };
    e.currentTarget.setPointerCapture?.(e.pointerId);
    e.currentTarget.classList.add('dragging');
  };
  const onPointerMove = (e) => {
    if (!drag.current.on) return;
    setOffset({
      x: drag.current.ox + (e.clientX - drag.current.sx),
      y: drag.current.oy + (e.clientY - drag.current.sy),
    });
  };
  const onPointerUp = (e) => {
    drag.current.on = false;
    e.currentTarget.classList.remove('dragging');
  };

  const zoomStep = (factor) => zoomAt(factor, 0, 0);

  return (
    <div className="p2c-viewer-mask" onClick={(e) => { if (e.target === e.currentTarget) onClose(); }}>
      <div className="p2c-viewer-bar">
        <button type="button" className="p2c-viewer-btn" onClick={() => zoomStep(1 / 1.25)}>−</button>
        <span className="p2c-viewer-zoom">{Math.round(scale * 100)}%</span>
        <button type="button" className="p2c-viewer-btn" onClick={() => zoomStep(1.25)}>＋</button>
        <button type="button" className="p2c-viewer-btn"
                onClick={() => { setScale(1); setOffset({ x: 0, y: 0 }); }}>1:1</button>
        <span className="p2c-viewer-zoom" style={{ opacity: 0.7 }}>{viewer.title}</span>
      </div>
      <button type="button" className="p2c-viewer-btn p2c-viewer-close" onClick={onClose}>✕ 关闭</button>
      <div
        className="p2c-viewer-stage"
        ref={stageRef}
        onWheel={onWheel}
        onPointerDown={onPointerDown}
        onPointerMove={onPointerMove}
        onPointerUp={onPointerUp}
        onPointerLeave={onPointerUp}
      >
        <img
          className={viewer.title === 'DXF 效果' ? 'dxf-dark' : ''}
          src={viewer.src}
          alt={viewer.title}
          draggable={false}
          style={{
            transform: `translate(${offset.x}px, ${offset.y}px) scale(${scale})`,
          }}
        />
      </div>
    </div>
  );
}

function FolderOpenIcon() {
  return <span role="img" aria-label="folder-open">📂</span>;
}
function DownloadIcon() {
  return <span role="img" aria-label="download">⬇</span>;
}
