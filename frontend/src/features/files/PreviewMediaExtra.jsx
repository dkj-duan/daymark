/* 3D 模型 / Parquet 列式表 / FFmpeg 媒体兜底 / 文件夹概览 / 二进制 Hex 与 PE 预览 */
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Spin } from 'antd';
import {
  AppstoreOutlined, CodeOutlined, FolderFilled, LeftOutlined,
  RightOutlined, VideoCameraOutlined,
} from '@ant-design/icons';
import { fmtBytes } from '../../pages/upload/constants.jsx';
import { fmIcon, fmKindLabel, fmtStamp } from './fmShared.jsx';
import { usePreviewRequest } from './usePreviewRequest.js';
import SheetGrid from './SheetGrid.jsx';

const rawUrl = (p) => `/api/files/raw?path=${encodeURIComponent(p)}`;

function EmptyMsg({ children }) {
  return <div className="fm-pane-msg">{children}</div>;
}

/* ---------- 1. 3D 模型预览（STL / OBJ / GLB / GLTF — 懒加载 Three.js） ---------- */

const MODEL3D_MAX_BYTES = 48 * 1024 * 1024;

export function Model3DPane({ file }) {
  const hostRef = useRef(null);
  const ctrlRef = useRef(null);
  const meshGroupRef = useRef(null);
  const gridRef = useRef(null);
  const autoRotRef = useRef(true);
  const [state, setState] = useState({ loading: true, error: '', stats: null });
  const [wireframe, setWireframe] = useState(false);
  const [showGrid, setShowGrid] = useState(true);
  const [autoRotate, setAutoRotate] = useState(true);

  useEffect(() => {
    autoRotRef.current = autoRotate;
    if (ctrlRef.current) ctrlRef.current.autoRotate = autoRotate;
  }, [autoRotate]);

  useEffect(() => {
    if (gridRef.current) gridRef.current.visible = showGrid;
  }, [showGrid]);

  useEffect(() => {
    const grp = meshGroupRef.current;
    if (!grp) return;
    grp.traverse((obj) => {
      if (obj.isMesh && obj.material) {
        const mats = Array.isArray(obj.material) ? obj.material : [obj.material];
        mats.forEach((m) => { if ('wireframe' in m) m.wireframe = wireframe; });
      }
    });
  }, [wireframe]);

  useEffect(() => {
    if (Number(file.size || 0) > MODEL3D_MAX_BYTES) {
      setState({ loading: false, error: '3D 模型超过 48MB，请用专业三维软件查看', stats: null });
      return undefined;
    }
    let alive = true;
    let raf = 0;
    let renderer = null;
    let scene = null;
    let controls = null;
    let ro = null;
    const host = hostRef.current;
    if (!host) return undefined;
    setState({ loading: true, error: '', stats: null });

    (async () => {
      try {
        const THREE = await import('three');
        const { OrbitControls } = await import('three/examples/jsm/controls/OrbitControls.js');
        if (!alive) return;

        const w = Math.max(host.clientWidth, 360);
        const h = Math.max(host.clientHeight, 260);
        const isDark = document.documentElement.dataset.theme === 'dark';

        scene = new THREE.Scene();
        scene.background = new THREE.Color(isDark ? 0x11161f : 0xf4f6fa);

        const camera = new THREE.PerspectiveCamera(42, w / h, 0.01, 5000);
        renderer = new THREE.WebGLRenderer({ antialias: true, powerPreference: 'high-performance' });
        renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
        renderer.setSize(w, h);
        renderer.toneMapping = THREE.ACESFilmicToneMapping;
        renderer.toneMappingExposure = 1.1;
        host.innerHTML = '';
        host.appendChild(renderer.domElement);

        scene.add(new THREE.HemisphereLight(0xffffff, isDark ? 0x263244 : 0xcbd5e1, 1.1));
        const keyLight = new THREE.DirectionalLight(0xffffff, 1.35);
        keyLight.position.set(6, 10, 8);
        scene.add(keyLight);
        const rimLight = new THREE.DirectionalLight(0x93c5fd, 0.55);
        rimLight.position.set(-8, 4, -6);
        scene.add(rimLight);

        const grid = new THREE.GridHelper(10, 20, isDark ? 0x334155 : 0xcbd5e1, isDark ? 0x1e293b : 0xe2e8f0);
        gridRef.current = grid;
        scene.add(grid);

        controls = new OrbitControls(camera, renderer.domElement);
        controls.enableDamping = true;
        controls.dampingFactor = 0.08;
        controls.autoRotate = autoRotRef.current;
        controls.autoRotateSpeed = 1.6;
        ctrlRef.current = controls;

        const ext = String(file.ext || '').replace(/^\./, '').toLowerCase();
        const url = rawUrl(file.path);
        const rootObj = new THREE.Group();
        const defaultMat = new THREE.MeshStandardMaterial({
          color: 0x3b82f6, metalness: 0.15, roughness: 0.45, side: THREE.DoubleSide,
        });

        if (ext === 'stl') {
          const { STLLoader } = await import('three/examples/jsm/loaders/STLLoader.js');
          const res = await fetch(url);
          if (!res.ok) throw new Error(`读取模型失败（HTTP ${res.status}）`);
          const geom = new STLLoader().parse(await res.arrayBuffer());
          geom.computeVertexNormals();
          rootObj.add(new THREE.Mesh(geom, defaultMat));
        } else if (ext === 'obj') {
          const { OBJLoader } = await import('three/examples/jsm/loaders/OBJLoader.js');
          const res = await fetch(url);
          if (!res.ok) throw new Error(`读取模型失败（HTTP ${res.status}）`);
          const obj = new OBJLoader().parse(await res.text());
          obj.traverse((c) => {
            if (c.isMesh && !c.material) c.material = defaultMat;
          });
          rootObj.add(obj);
        } else if (ext === 'glb' || ext === 'gltf') {
          const { GLTFLoader } = await import('three/examples/jsm/loaders/GLTFLoader.js');
          const res = await fetch(url);
          if (!res.ok) throw new Error(`读取模型失败（HTTP ${res.status}）`);
          const loader = new GLTFLoader();
          const gltf = await new Promise((resolve, reject) => {
            if (ext === 'glb') {
              res.arrayBuffer().then((ab) => loader.parse(ab, '', resolve, reject)).catch(reject);
            } else {
              res.text().then((txt) => loader.parse(txt, '', resolve, reject)).catch(reject);
            }
          });
          rootObj.add(gltf.scene);
        } else {
          throw new Error(`暂不支持 .${ext} 三维格式`);
        }

        if (!alive) return;

        // 统计顶点/三角面并自动居中缩放
        let verts = 0;
        let tris = 0;
        rootObj.traverse((c) => {
          if (c.isMesh && c.geometry) {
            const pos = c.geometry.attributes?.position;
            if (pos) verts += pos.count;
            if (c.geometry.index) tris += Math.floor(c.geometry.index.count / 3);
            else if (pos) tris += Math.floor(pos.count / 3);
          }
        });

        const box = new THREE.Box3().setFromObject(rootObj);
        const sz = box.getSize(new THREE.Vector3());
        const center = box.getCenter(new THREE.Vector3());
        const maxDim = Math.max(sz.x, sz.y, sz.z, 0.0001);
        const scale = 4.2 / maxDim;
        rootObj.scale.setScalar(scale);
        rootObj.position.set(-center.x * scale, -box.min.y * scale, -center.z * scale);
        scene.add(rootObj);
        meshGroupRef.current = rootObj;

        const targetY = (sz.y * scale) * 0.45;
        controls.target.set(0, targetY, 0);
        camera.position.set(5.2, targetY + 3.4, 5.8);
        camera.lookAt(0, targetY, 0);
        controls.update();

        ro = new ResizeObserver(([entry]) => {
          const nw = Math.max(entry.contentRect.width, 200);
          const nh = Math.max(entry.contentRect.height, 160);
          camera.aspect = nw / nh;
          camera.updateProjectionMatrix();
          renderer.setSize(nw, nh);
        });
        ro.observe(host);

        const tick = () => {
          if (!alive) return;
          raf = requestAnimationFrame(tick);
          controls.update();
          renderer.render(scene, camera);
        };
        tick();
        setState({ loading: false, error: '', stats: { verts, tris, ext: ext.toUpperCase() } });
      } catch (err) {
        if (alive) setState({ loading: false, error: err?.message || '3D 模型加载失败', stats: null });
      }
    })();

    return () => {
      alive = false;
      cancelAnimationFrame(raf);
      ro?.disconnect();
      controls?.dispose();
      ctrlRef.current = null;
      meshGroupRef.current = null;
      gridRef.current = null;
      if (scene) {
        scene.traverse((obj) => {
          if (obj.geometry) obj.geometry.dispose?.();
          if (obj.material) {
            const ms = Array.isArray(obj.material) ? obj.material : [obj.material];
            ms.forEach((m) => m.dispose?.());
          }
        });
      }
      renderer?.dispose();
    };
  }, [file.path, file.ext, file.size]);

  return (
    <div className="pv-3d">
      <div className="pv-tools">
        <small>
          {state.stats
            ? `${state.stats.ext} · ${state.stats.tris.toLocaleString()} 面 · ${state.stats.verts.toLocaleString()} 顶点 · 拖拽旋转 / 滚轮缩放`
            : '3D 模型预览'}
        </small>
        <span className="fm-spacer" />
        <button type="button" aria-pressed={autoRotate} onClick={() => setAutoRotate((v) => !v)}>自动旋转</button>
        <button type="button" aria-pressed={wireframe} onClick={() => setWireframe((v) => !v)}>线框</button>
        <button type="button" aria-pressed={showGrid} onClick={() => setShowGrid((v) => !v)}>网格</button>
      </div>
      <div className="pv-3d-stage">
        <div className="pv-3d-canvas" ref={hostRef} />
        {state.loading && <div className="fm-office-loading"><Spin size="small" /> 加载三维模型…</div>}
        {state.error && <div className="pv-3d-err">{state.error}</div>}
      </div>
    </div>
  );
}

/* ---------- 2. Apache Parquet 列式数据表预览（纯 JS 懒加载 hyparquet） ---------- */

const PARQUET_MAX_BYTES = 64 * 1024 * 1024;
const PARQUET_PREVIEW_ROWS = 300;
const PARQUET_PREVIEW_COLS = 40;

export function ParquetPane({ file }) {
  const [state, setState] = useState({ loading: true, error: '', data: null, meta: null });

  useEffect(() => {
    if (Number(file.size || 0) > PARQUET_MAX_BYTES) {
      setState({ loading: false, error: 'Parquet 文件超过 64MB，暂不支持浏览器直接预览', data: null, meta: null });
      return undefined;
    }
    let alive = true;
    const ctrl = new AbortController();
    setState({ loading: true, error: '', data: null, meta: null });

    (async () => {
      try {
        const { parquetMetadata, parquetRead } = await import('hyparquet');
        const res = await fetch(rawUrl(file.path), { signal: ctrl.signal });
        if (!res.ok) throw new Error(`读取文件失败（HTTP ${res.status}）`);
        const ab = await res.arrayBuffer();
        if (!alive) return;
        const meta = parquetMetadata(ab);
        const totalRows = Number(meta.num_rows || 0);
        const colNames = (meta.schema || []).slice(1).filter((s) => !s.num_children).map((s) => s.name);
        const useCols = colNames.slice(0, PARQUET_PREVIEW_COLS);
        const rowsData = await new Promise((resolve, reject) => {
          parquetRead({
            file: ab,
            columns: useCols,
            rowStart: 0,
            rowEnd: Math.min(totalRows, PARQUET_PREVIEW_ROWS),
            onComplete: resolve,
          }).catch(reject);
        });
        if (!alive) return;
        const fmtVal = (v) => {
          if (v == null) return '';
          if (typeof v === 'bigint') return v.toString();
          if (v instanceof Date) return v.toISOString();
          if (typeof v === 'object') return JSON.stringify(v);
          return String(v);
        };
        const gridRows = [{ n: 1, cells: useCols }];
        (rowsData || []).forEach((r, idx) => {
          gridRows.push({ n: idx + 2, cells: r.map(fmtVal) });
        });
        setState({
          loading: false,
          error: '',
          meta: { totalRows, totalCols: colNames.length, rowGroups: (meta.row_groups || []).length },
          data: {
            sheets: [{
              name: 'Parquet',
              cols: Math.max(1, useCols.length),
              rows: gridRows,
              total_rows: totalRows + 1,
              partial: totalRows > PARQUET_PREVIEW_ROWS,
              truncated: totalRows > PARQUET_PREVIEW_ROWS || colNames.length > PARQUET_PREVIEW_COLS,
            }],
          },
        });
      } catch (err) {
        if (alive && !ctrl.signal.aborted) {
          setState({ loading: false, error: `Parquet 解析失败：${err?.message || err}`, data: null, meta: null });
        }
      }
    })();

    return () => { alive = false; ctrl.abort(); };
  }, [file.path, file.size]);

  if (state.loading) return <EmptyMsg><Spin size="small" /> 解析 Parquet 列式数据…</EmptyMsg>;
  if (state.error) return <EmptyMsg>{state.error}</EmptyMsg>;
  return (
    <div className="fm-text-wrap">
      <div className="pv-tools">
        <small>
          Apache Parquet · {state.meta.totalRows.toLocaleString()} 行 · {state.meta.totalCols} 列 · {state.meta.rowGroups} 个行组
        </small>
      </div>
      <SheetGrid data={state.data} />
    </div>
  );
}

/* ---------- 3. FFmpeg 音视频信息与多帧缩略图兜底 ---------- */

export function MediaProbeFallback({ file, reason = '' }) {
  const { data, error } = usePreviewRequest('media-probe', file.path);
  const [sheetErr, setSheetErr] = useState(false);

  if (!data && !error) return <EmptyMsg><Spin size="small" /> 正在用 FFmpeg 读取媒体流信息…</EmptyMsg>;
  if (error) return <EmptyMsg>{reason ? `${reason} · ` : ''}{error}</EmptyMsg>;

  const v0 = data.video?.[0];
  const a0 = data.audio?.[0];

  return (
    <div className="pv-mprobe fm-scroll">
      {reason && <div className="fm-prev-note">{reason}（已通过 FFmpeg 提取流信息与画面预览）</div>}
      <div className="pv-mprobe-cards">
        <div className="pv-mprobe-stat"><span>时长</span><b>{data.duration}</b></div>
        <div className="pv-mprobe-stat"><span>总码率</span><b>{data.bitrate}</b></div>
        <div className="pv-mprobe-stat"><span>文件大小</span><b>{fmtBytes(data.size)}</b></div>
        {v0 && <div className="pv-mprobe-stat"><span>视频流</span><b>{[v0.codec, v0.resolution, v0.fps].filter(Boolean).join(' · ')}</b></div>}
        {a0 && <div className="pv-mprobe-stat"><span>音频流</span><b>{[a0.codec, a0.sample_rate].filter(Boolean).join(' · ')}</b></div>}
        {data.subtitles?.length > 0 && (
          <div className="pv-mprobe-stat"><span>字幕轨</span><b>{data.subtitles.length} 条</b></div>
        )}
      </div>
      {data.has_video && !sheetErr && (
        <div className="pv-mprobe-sheet">
          <div className="pv-cert-sec-title"><VideoCameraOutlined /> 关键帧画面速览（3×2）</div>
          <img
            src={`/api/files/media-sheet?path=${encodeURIComponent(file.path)}`}
            alt="视频关键帧缩略图"
            onError={() => setSheetErr(true)}
          />
        </div>
      )}
    </div>
  );
}

/* ---------- 4. 文件夹快速概览卡 ---------- */

const CAT_COLORS = {
  dir: '#f59e0b', image: '#ec4899', video: '#8b5cf6', audio: '#06b6d4',
  pdf: '#ef4444', office: '#2563eb', text: '#10b981', markdown: '#14b8a6',
  archive: '#f97316', sqlite: '#6366f1', unknown: '#94a3b8',
};

export function DirSummaryPane({ file }) {
  const { data, error } = usePreviewRequest('dir-summary', file.path);
  if (!data && !error) return <EmptyMsg><Spin size="small" /> 正在统计文件夹内容…</EmptyMsg>;
  if (error) {
    return (
      <div className="pv-meta-wrap">
        <div className="pv-meta-card">
          <div className="pv-meta-hero"><FolderFilled /></div>
          <div className="pv-meta-title">
            <strong title={file.path}>{file.name}</strong>
            <span className="pv-meta-pill">文件夹</span>
          </div>
          <div className="fm-meta">
            <div className="fm-meta-row"><span className="fm-meta-k">修改时间</span><span className="fm-meta-v">{fmtStamp(file.mtime)}</span></div>
            <div className="fm-meta-row"><span className="fm-meta-k">路径</span><span className="fm-meta-v" title={file.path}>{file.path}</span></div>
          </div>
        </div>
      </div>
    );
  }

  const totalItems = data.file_count + data.dir_count;
  return (
    <div className="pv-dir fm-scroll">
      <div className="pv-dir-hero">
        <div className="pv-dir-ico"><FolderFilled /></div>
        <div className="pv-dir-info">
          <strong title={data.path}>{data.name}</strong>
          <div className="pv-dir-stats">
            <span>{data.file_count} 个文件</span>
            <span>{data.dir_count} 个子文件夹</span>
            <span>当前层总计 {fmtBytes(data.total_size)}</span>
            {data.truncated && <span>（仅统计前 1,000 项）</span>}
          </div>
        </div>
      </div>

      {data.categories?.length > 0 && totalItems > 0 && (
        <div className="pv-dir-cats">
          <div className="pv-dir-bar">
            {data.categories.map((c) => (
              <span
                key={c.kind}
                style={{
                  width: `${Math.max(3, (c.count / totalItems) * 100)}%`,
                  background: CAT_COLORS[c.kind] || '#64748b',
                }}
                title={`${fmKindLabel(c.kind, '')}：${c.count} 项`}
              />
            ))}
          </div>
          <div className="pv-dir-legend">
            {data.categories.map((c) => (
              <span key={c.kind}>
                <i style={{ background: CAT_COLORS[c.kind] || '#64748b' }} />
                {fmKindLabel(c.kind, '')} {c.count}
              </span>
            ))}
          </div>
        </div>
      )}

      <div className="pv-dir-list">
        {(data.items || []).map((it, idx) => {
          const [ico] = fmIcon(it.kind, String(it.ext || '').replace(/^\./, ''));
          return (
            <div className="pv-dir-row" key={idx}>
              <span className="pv-dir-rico">{ico}</span>
              <span className="pv-dir-rname" title={it.name}>{it.name}</span>
              <span className="pv-dir-rsize">{it.is_dir ? '文件夹' : fmtBytes(it.size)}</span>
              <span className="pv-dir-rtime">{fmtStamp(it.mtime)}</span>
            </div>
          );
        })}
        {!data.items?.length && <div className="pv-empty">空文件夹</div>}
      </div>
    </div>
  );
}

/* ---------- 5. 二进制 Hex 查看器 + Windows PE 可执行文件检测 ---------- */

export function BinaryHexPane({ file }) {
  const [offset, setOffset] = useState(0);
  const [tab, setTab] = useState('hex');
  const { data, error } = usePreviewRequest('binary', file.path, `&offset=${offset}`);
  const ext = String(file.ext || '').replace(/^\./, '').toLowerCase();
  const [icon] = fmIcon(file.kind, ext);
  const label = fmKindLabel(file.kind, ext);

  const pageSize = data?.window_bytes || 8192;
  const totalSize = data?.size ?? Number(file.size || 0);
  const hasPrev = offset > 0;
  const hasNext = offset + pageSize < totalSize;

  const metaRows = useMemo(() => ([
    ['类型', ext ? `.${ext} · ${label}` : '未知二进制'],
    ['文件签名', data?.magic || '检测中…'],
    ['大小', `${fmtBytes(totalSize)}（${totalSize.toLocaleString()} 字节）`],
    ['修改时间', fmtStamp(file.mtime)],
    ['路径', file.path],
  ]), [ext, label, data?.magic, totalSize, file.mtime, file.path]);

  return (
    <div className="pv-bin">
      <div className="pv-tools">
        <button type="button" aria-pressed={tab === 'hex'} onClick={() => setTab('hex')}>
          <CodeOutlined /> Hex 十六进制
        </button>
        <button type="button" aria-pressed={tab === 'meta'} onClick={() => setTab('meta')}>
          <AppstoreOutlined /> 文件属性
        </button>
        {data?.magic && <small>{data.magic}</small>}
        <span className="fm-spacer" />
        {tab === 'hex' && totalSize > pageSize && (
          <>
            <button type="button" disabled={!hasPrev} onClick={() => setOffset(Math.max(0, offset - pageSize))} title="上一页">
              <LeftOutlined />
            </button>
            <small>
              0x{offset.toString(16).toUpperCase()} – 0x{Math.min(totalSize, offset + pageSize).toString(16).toUpperCase()}
            </small>
            <button type="button" disabled={!hasNext} onClick={() => setOffset(offset + pageSize)} title="下一页">
              <RightOutlined />
            </button>
          </>
        )}
      </div>

      {data?.pe && (
        <div className="pv-pe-strip">
          <span className="pv-pe-badge">{data.pe.kind}</span>
          <span>架构：<b>{data.pe.arch}</b> ({data.pe.format})</span>
          {data.pe.subsystem && <span>子系统：<b>{data.pe.subsystem}</b></span>}
          {data.pe.built_at && <span>编译时间：<b>{data.pe.built_at}</b></span>}
          {data.pe.sections?.length > 0 && (
            <span>节区：<b>{data.pe.sections.slice(0, 6).map((s) => s.name).join(' · ')}</b></span>
          )}
        </div>
      )}

      {tab === 'meta' ? (
        <div className="pv-meta-wrap">
          <div className="pv-meta-card">
            <div className="pv-meta-hero">{icon}</div>
            <div className="pv-meta-title">
              <strong title={file.path}>{file.name}</strong>
              <span className="pv-meta-pill">{ext ? ext.toUpperCase() : 'BIN'}</span>
            </div>
            <div className="fm-meta">
              {metaRows.map(([k, v]) => (
                <div className="fm-meta-row" key={k}>
                  <span className="fm-meta-k">{k}</span>
                  <span className="fm-meta-v" title={String(v)}>{String(v)}</span>
                </div>
              ))}
            </div>
          </div>
        </div>
      ) : !data && !error ? (
        <EmptyMsg><Spin size="small" /> 读取十六进制字节…</EmptyMsg>
      ) : error ? (
        <EmptyMsg>{error}</EmptyMsg>
      ) : !data.lines?.length ? (
        <EmptyMsg>文件内容为空（0 字节）</EmptyMsg>
      ) : (
        <div className="pv-hex fm-scroll">
          <div className="pv-hex-head">
            <span>偏移</span>
            <span>00 01 02 03 04 05 06 07  08 09 0A 0B 0C 0D 0E 0F</span>
            <span>ASCII</span>
          </div>
          {data.lines.map((line) => (
            <div className="pv-hex-row" key={line.addr}>
              <span className="pv-hex-addr">{line.addr}</span>
              <span className="pv-hex-bytes">{line.hex}</span>
              <span className="pv-hex-ascii">{line.ascii}</span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
