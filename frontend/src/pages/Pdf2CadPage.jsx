import React, { useCallback, useEffect, useRef, useState } from 'react';
import { usePagePending } from '../components/PagePreparation.jsx';
import { App as AntApp, Button, Checkbox, Segmented, Select, Spin, Tag } from 'antd';
import {
  DownloadOutlined, FilePdfOutlined, FolderOpenOutlined, ReloadOutlined,
  ScanOutlined, ThunderboltOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import PageHead from '../components/PageHead.jsx';
import { allowUserPath } from '../lib/util.js';
import Particles from '../components/Particles.jsx';

const hasBridge = () => typeof window !== 'undefined' && !!window.pywebview?.api;

/* DXF 目标版本（与后端 pdf2cad.DXF_VERSIONS 白名单对齐） */
const DXF_VERSIONS = [
  { value: 'R2018', label: 'R2018（AutoCAD 2018+）' },
  { value: 'R2013', label: 'R2013（AutoCAD 2013-2017）' },
  { value: 'R2010', label: 'R2010（AutoCAD 2010-2012）· 默认' },
  { value: 'R2007', label: 'R2007（AutoCAD 2007-2009）' },
  { value: 'R2004', label: 'R2004（AutoCAD 2004-2006）' },
  { value: 'R2000', label: 'R2000（AutoCAD 2000-2002）' },
  { value: 'R12', label: 'R12（最老兼容 · 老设备/CNC）' },
];
/* 降级统计里的实体类型中文 */
const TYPE_CN = {
  LWPOLYLINE: '多段线', POLYLINE: '多段线', MTEXT: '多行文字', TEXT: '文字',
  SPLINE: '样条', ELLIPSE: '椭圆', LINE: '直线', CIRCLE: '圆', ARC: '圆弧',
  HATCH: '填充', IMAGE: '图像', MLEADER: '引线', TABLE: '表格',
  INSERT: '块参照', DIMENSION: '标注',
};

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
  const [result, setResult] = useState(null);
  const [dxfReady, setDxfReady] = useState(null);     // null=未知 / true / false
  const [engineChecked, setEngineChecked] = useState(false);
  usePagePending(!engineChecked);
  const [dwgConv, setDwgConv] = useState('');         // ''=未知 / 'none' / 'odafc' / 'libredwg'
  const fileRef = useRef(null);
  const dropRef = useRef(null);
  const [mode, setMode] = useState('convert');   // convert=PDF→DXF / downgrade=DXF 版本重写
  const [dxfVer, setDxfVer] = useState('R2010'); // 目标 DXF 版本

  /* 组件探测：决定状态标签与安装条是否出现（失败保持未知，不打扰） */
  useEffect(() => {
    api('GET', '/api/pdf2cad/status').then((d) => {
      setDxfReady(!!d.ezdxf);
      setDwgConv(d.dwg || 'none');
    }).catch(() => {}).finally(() => setEngineChecked(true));
  }, []);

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
    const nameOf = typeof f === 'string'
      ? f.split(/[\\/]/).pop()
      : (f.name || '');
    const wantDxf = mode === 'downgrade';
    const ok = wantDxf ? /\.(dxf|dwg)$/i.test(nameOf) : /\.pdf$/i.test(nameOf);
    if (!ok) {
      message.warning(`请选择 ${wantDxf ? 'DXF / DWG' : 'PDF'} 文件（拿到的是 ${nameOf || typeof f}）`);
      return;
    }
    if (wantDxf && /\.dwg$/i.test(nameOf) && dwgConv === 'none') {
      message.warning('未检测到 DWG 转换器（ODA File Converter 或 dwg2dxf），降级时会给出安装提示');
    }
    setBusy('upload');
    setResult(null);
    setPreview(null);
    try {
      if (typeof f === 'string') {
        // 桌面端：本地路径直用（不过服务端，大文件零拷贝）
        setPdfPath(f);
        setPdfName(nameOf);
        if (mode === 'convert') await loadPreview(f);
      } else {
        const d = await uploadPdf(f);
        setPdfPath(d.path);
        setPdfName(d.name || nameOf);
        if (mode === 'convert') await loadPreview(d.path);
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

  const pickFile = () => (hasBridge() ? onPickBridge() : fileRef.current?.click());

  /* 切换模式：文件类型不同，切模式即清空当前文件与结果 */
  const switchMode = (m) => {
    if (m === mode || busy) return;
    setMode(m);
    setPdfPath(null);
    setPdfName('');
    setPreview(null);
    setResult(null);
  };

  const doConvert = async () => {
    if (!pdfPath || busy) return;
    setBusy('convert');
    try {
      if (mode === 'downgrade') {
        const d = await api('POST', '/api/pdf2cad/downgrade',
                            { path: pdfPath, dxf_version: dxfVer });
        setResult({ ...d, kind: 'downgrade' });
        const dropN = Object.values(d.dropped || {}).reduce((a, b) => a + b, 0);
        const viaDwg = d.source_format === 'dwg' ? '（DWG 已转 DXF）' : '';
        message.success(dropN
          ? `已降级为 ${d.target_version}${viaDwg}（移除 ${dropN} 个不兼容实体）`
          : `已降级为 ${d.target_version}${viaDwg}：${d.entities} 个图元`);
      } else {
        const d = await api('POST', '/api/pdf2cad/convert', {
          path: pdfPath, unit, text_mode: fitText ? textMode : 'path',
          tolerance: 0.35, dxf_version: dxfVer,
        });
        setResult({ ...d, kind: 'convert' });
        message.success(`转换完成：${d.entities} 个图元`);
      }
    } catch (e) {
      if (e.message && e.message.includes('未安装')) setDxfReady(false);
      message.error(e.message);
    }
    setBusy('');
  };

  const installDeps = async () => {
    setBusy('install');
    try {
      const r = await api('POST', '/api/pdf2cad/install', {});
      if (r.ok) {
        setDxfReady(true);
        message.success(r.message);
      } else {
        message.error(r.message);
      }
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

  const onDragOver = (e) => {
    e.preventDefault();
    dropRef.current?.classList.add('drag');
  };
  const onDragLeave = () => dropRef.current?.classList.remove('drag');
  const onDrop = (e) => {
    e.preventDefault();
    dropRef.current?.classList.remove('drag');
    pickFiles(e.dataTransfer?.files);
  };

  const loadingNow = busy === 'upload' || busy === 'preview';

  return (
    <div className="page p2c-screen">
      {/* 转换全屏加载（对齐图片/视频处理浮层）：大图纸解析耗时，
          遮罩盖住整窗防误操作，请求出错/完成即撤 */}
      {busy === 'convert' && (
        <div className="p2c-busy-overlay" role="status" aria-live="polite">
          <div className="p2c-busy-card">
            <div className="busy-pts" aria-hidden="true">
              <Particles shape="Circle" idle grain="Coarse" reach={70} force={40} />
            </div>
            <div className="p2c-busy-label">
              {mode === 'downgrade' ? '正在降级 DXF 版本' : '正在转换为 DXF'}
            </div>
            <div className="p2c-busy-sub" title={pdfName}>
              {mode === 'downgrade'
                ? `${pdfName ? `${pdfName} · ` : ''}按 ${dxfVer} 重写，大文件请稍候…`
                : `${pdfName ? `${pdfName} · ` : ''}解析矢量几何并拟合圆弧，大图纸请稍候…`}
            </div>
            <div className="p2c-busy-bar"><span /></div>
          </div>
        </div>
      )}

      <PageHead
        icon={<FilePdfOutlined />}
        title="PDF 转 CAD"
        sub={mode === 'downgrade'
          ? '任意版本 DXF / DWG 按目标版本重写 · 不兼容实体转换或移除并统计 · 数据不出本机'
          : '矢量 PDF 图纸还原为可编辑 DXF（圆是圆、弧是弧、文字可编辑）· 支持 DXF 版本选择 · 数据不出本机'}
        stats={dxfReady !== null ? (
          <>
            <Tag className="p2c-ready-tag" color={dxfReady ? 'green' : 'orange'}>
              {dxfReady ? 'DXF 组件就绪' : 'DXF 组件未安装'}
            </Tag>
            {mode === 'downgrade' && dwgConv !== '' && (
              <Tag className="p2c-ready-tag" color={dwgConv === 'none' ? 'orange' : 'green'}>
                {dwgConv === 'none' ? 'DWG 需装转换器' : 'DWG 可用'}
              </Tag>
            )}
          </>
        ) : null}
        tools={(
          <Segmented value={mode} onChange={switchMode} disabled={!!busy}
            options={[
              { label: 'PDF 转换', value: 'convert' },
              { label: 'DXF 降级', value: 'downgrade' },
            ]} />
        )}
        acts={(
          <Button type="primary" icon={<FolderOpenOutlined />} onClick={pickFile}>
            {pdfPath ? '更换文件' : '选择文件'}
          </Button>
        )}
      />

      {dxfReady === false && (
        <div className="p2c-install">
          <span>DXF 写出组件（ezdxf）未安装——转换/降级前需先安装，约几 MB，仅首次需要</span>
          <Button size="small" type="primary" ghost loading={busy === 'install'}
                  onClick={installDeps}>
            {busy === 'install' ? '安装中…' : '安装组件'}
          </Button>
        </div>
      )}

      <div className="p2c-split">
        <section className="card p2c-io">
          <div className="p2c-io-head">
            <span className="p2c-io-title">{pdfName || '图纸预览'}</span>
            {pdfPath && mode === 'convert' && (
              <Button size="small" type="text" icon={<ReloadOutlined />}
                      disabled={!!busy} onClick={() => loadPreview(pdfPath)}>
                刷新预览
              </Button>
            )}
          </div>

          <input ref={fileRef} type="file"
                 accept={mode === 'downgrade' ? '.dxf,.dwg' : '.pdf'} hidden
                 onChange={(e) => { pickFiles(e.target.files); e.target.value = ''; }} />

          <div ref={dropRef} className="p2c-body"
               onDragOver={onDragOver} onDragLeave={onDragLeave} onDrop={onDrop}>
            {!pdfPath && (
              <div className="p2c-drop" onClick={pickFile}>
                <span className="p2c-drop-ico"><ScanOutlined /></span>
                <p>{mode === 'downgrade' ? '拖入 DXF / DWG 图纸，或点击选择' : '拖入 PDF 图纸，或点击选择'}</p>
                <span>{mode === 'downgrade'
                  ? '任意版本的 DXF / DWG 都可读取；按所选目标版本重写，不兼容实体会转换或移除并统计'
                  : '矢量 PDF（CAD 软件导出）可完美还原；扫描件无法转换，会明确提示'}</span>
              </div>
            )}
            {pdfPath && preview && (
              <img src={`data:image/png;base64,${preview}`} alt="PDF 预览" />
            )}
            {pdfPath && !preview && !loadingNow && (mode === 'downgrade' ? (
              <div className="p2c-nopreview">
                <p>图纸文件已就绪</p>
                <span>选择右侧目标版本后点击「降级」，源文件不会被修改</span>
                {dwgConv === 'none' && /\.dwg$/i.test(pdfName || '') && (
                  <span>未检测到 DWG 转换器（ODA File Converter 或 dwg2dxf），降级时会给出安装提示</span>
                )}
              </div>
            ) : (
              <div className="p2c-nopreview">
                <p>预览未渲染</p>
                <span>不影响转换，可直接点右侧「转换为 DXF」</span>
                <Button size="small" onClick={() => loadPreview(pdfPath)}>重新渲染</Button>
              </div>
            ))}
            {loadingNow && (
              <div className="p2c-loading">
                <Spin /> {busy === 'upload' ? '上传中…' : '渲染预览…'}
              </div>
            )}
          </div>

          {result ? (
            <div className="p2c-result">
              <div className="p2c-result-main">
                <Tag color="green">{result.kind === 'downgrade' ? '降级完成' : '转换完成'}</Tag>
                <span className="p2c-result-sum">
                  {result.kind === 'downgrade'
                    ? `${result.source_format === 'dwg' ? 'DWG ' : ''}${result.source_version} → ${result.target_version} · ${result.entities} 个图元`
                    : `${result.pages} 页 · ${result.entities} 个图元`}
                </span>
                <div className="p2c-stats">
                  {result.kind === 'downgrade' ? (
                    <>
                      {Object.entries(result.converted || {}).filter(([, n]) => n > 0)
                        .map(([t, n]) => (
                          <span className="p2c-stat" key={`c-${t}`}>
                            {TYPE_CN[t] || t} {n}
                          </span>
                        ))}
                      {Object.entries(result.dropped || {}).map(([t, n]) => (
                        <span className="p2c-stat warn" key={`d-${t}`}>
                          {TYPE_CN[t] || t} {n} 已移除
                        </span>
                      ))}
                    </>
                  ) : (
                    <>
                      <span className="p2c-stat">直线 {result.lines}</span>
                      <span className="p2c-stat">圆 {result.circles}</span>
                      <span className="p2c-stat">圆弧 {result.arcs}</span>
                      <span className="p2c-stat">多段线 {result.polylines}</span>
                      <span className="p2c-stat">文字 {result.texts}</span>
                      <span className="p2c-stat">图层 {result.layers}</span>
                    </>
                  )}
                </div>
              </div>
              <Button type="primary" icon={<DownloadOutlined />} loading={saving}
                      onClick={saveDxf}>
                保存 DXF
              </Button>
            </div>
          ) : (
            <div className="p2c-foot">
              {mode === 'downgrade'
                ? (pdfName ? '选择目标版本后点击「降级」· 源文件不会被修改' : '选择 DXF / DWG 后选择目标版本即可降级')
                : (pdfName ? '预览为第 1 页 · 转换后可保存 DXF' : '选择 PDF 后自动渲染首页预览')}
            </div>
          )}
        </section>

        <section className="card p2c-config">
          <div className="p2c-cfg-head">{mode === 'downgrade' ? '降级设置' : '转换设置'}</div>
          <div className="p2c-fields">
            <div className="p2c-field">
              <label>{mode === 'downgrade' ? '目标版本' : 'DXF 版本'}</label>
              <Select value={dxfVer} onChange={setDxfVer} style={{ width: '100%' }}
                      options={DXF_VERSIONS} />
            </div>
            {mode === 'convert' && (
              <>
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
              </>
            )}
            <div className="p2c-note">
              {mode === 'downgrade' ? (
                dxfVer === 'R12'
                  ? 'R12 目标：多段线/多行文字/样条/椭圆自动转为旧格式；填充等无法保留的实体会被移除并在结果中统计。源文件不会被修改。'
                  : `按目标版本重写文件，常见实体在 ${dxfVer} 均原样保留。源文件不会被修改。`
              ) : (
                <>
                  圆与圆弧会从 PDF 曲线中拟合还原（微米级精度），而不是打散成折线；
                  颜色、线宽、虚线映射为图层与线型。
                </>
              )}
            </div>
            {(dxfVer === 'R12' || dxfVer === 'R2000') && (
              <div className="p2c-note">
                {dxfVer === 'R12'
                  ? 'R12：颜色映射为索引色，多段线写为旧式 POLYLINE。'
                  : 'R2000：颜色映射为索引色（真彩色 R2004 起才支持）。'}
              </div>
            )}
          </div>
          <div className="p2c-actions">
            <Button type="primary" block size="large" className="p2c-convert"
                    icon={<ThunderboltOutlined />}
                    loading={busy === 'convert'} disabled={!pdfPath || !!busy}
                    onClick={doConvert}>
              {busy === 'convert'
                ? (mode === 'downgrade' ? '降级中…' : '转换中…')
                : (mode === 'downgrade' ? `降级为 ${dxfVer}` : '转换为 DXF')}
            </Button>
            <div className="p2c-actions-hint">
              {mode === 'downgrade'
                ? '源文件不会被修改 · 结果另存为新文件'
                : (dxfReady === false ? '先安装 DXF 组件再转换' : '矢量几何精确还原 · 数据不出本机')}
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}
