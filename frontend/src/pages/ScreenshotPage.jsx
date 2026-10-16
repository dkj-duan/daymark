import React, { useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Empty, Input, Popconfirm, Space, Spin, Tag, Tooltip } from 'antd';
import SearchInput from '../components/SearchInput.jsx';
import { Image as AntImage } from 'antd';
import {
  AimOutlined, CameraOutlined, ClearOutlined, CopyOutlined, FileImageOutlined,
  FolderOpenOutlined, AppstoreOutlined, PushpinOutlined, ReloadOutlined,
  ScissorOutlined, SearchOutlined, DeleteOutlined, TranslationOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import { fmtAgo } from '../lib/util.js';
import PageHead from '../components/PageHead.jsx';
import '../styles/screenshot.css';

/** 工具箱 · 截图 OCR：微信式框选 → 识别文字 → 复制；可把截图钉到桌面置顶。
    识别成功的截图按设置自动入库（截图库），支持按图里的文字检索 */

/* 引擎状态模块级缓存：状态接口要现场 import 引擎（首次可达秒级），
   二次进入直接渲染上次终态、接口回来再校准——进场不闪「不可用」/安装条 */
let enginesCached = null;

export default function ScreenshotPage() {
  const { message } = AntApp.useApp();
  const [img, setImg] = useState('');           // data URL
  const [text, setText] = useState('');
  const [engine, setEngine] = useState('');
  const [meta, setMeta] = useState(null);       // { w, h, kb }
  const [busy, setBusy] = useState(false);      // 截全屏 / 选图识别中
  const [snipping, setSnipping] = useState(false);
  const [installing, setInstalling] = useState(false);
  const [pinBusy, setPinBusy] = useState(false);
  const [ocrErr, setOcrErr] = useState('');
  const [trans, setTrans] = useState('');       // AI 译文（空 = 未翻译）
  const [transBusy, setTransBusy] = useState(false);
  // null = 未知（首进且接口未回），[] = 确认无引擎
  const [engines, setEngines] = useState(enginesCached);
  const applyEngines = (list) => { enginesCached = list; setEngines(list); };
  const fileRef = useRef(null);

  const readSize = (dataUrl) => {
    // window.Image：antd 的 Image 组件也叫 Image，直接 new 会撞成 "xx is not a constructor"
    const probe = new window.Image();
    probe.onload = () => setMeta({
      w: probe.naturalWidth, h: probe.naturalHeight,
      kb: Math.round((dataUrl.length - (dataUrl.indexOf(',') + 1)) * 0.75 / 1024),
    });
    probe.src = dataUrl;
  };

  const applyOcr = (r) => {
    setText(r.text || '');
    setTrans('');   // 原文换了，旧译文跟着作废（别挂着上一张图的译文）
    setEngine(r.engine || '');
    setOcrErr(r.ocr_error || '');
    if (r.text) message.success('已识别文字');
    else if (r.ocr_error) message.warning(r.ocr_error);
  };

  const freeSnip = async () => {
    setSnipping(true);
    try {
      const r = await api('POST', '/api/ocr/snip', {});
      if (r.ok && r.image) {
        const url = `data:image/png;base64,${r.image}`;
        setImg(url);
        readSize(url);
        applyOcr(r);
      } else if (r.timeout) {
        message.warning('框选超时已退出，请重试');
      }
    } catch (e) {
      message.error(e.message || '无法启动截图');
    } finally {
      setSnipping(false);
    }
  };

  const capture = async () => {
    setBusy(true);
    try {
      const r = await api('POST', '/api/ocr/capture', { ocr: true });
      const url = `data:image/png;base64,${r.image}`;
      setImg(url);
      readSize(url);
      applyOcr(r);
    } catch (e) {
      message.error(e.message || '截图失败');
    } finally {
      setBusy(false);
    }
  };

  const recognizeFile = async (f) => {
    setBusy(true);
    try {
      const bytes = new Uint8Array(await f.arrayBuffer());
      // 大文件分段转 binary，避免 fromCharCode 展开爆栈
      let bin = '';
      for (let i = 0; i < bytes.length; i += 8192) {
        bin += String.fromCharCode(...bytes.subarray(i, i + 8192));
      }
      const b64 = btoa(bin);
      const r = await api('POST', '/api/ocr/image', { image: b64 });
      const url = `data:image/png;base64,${b64}`;
      setImg(url);
      readSize(url);
      applyOcr(r);
    } catch (err) {
      message.error(err.message || '识别失败');
    } finally {
      setBusy(false);
    }
  };

  const onFile = async (e) => {
    const f = e.target.files?.[0];
    e.target.value = '';
    if (f) await recognizeFile(f);
  };

  const recognizeAgain = async () => {
    if (!img || busy) return;
    setBusy(true);
    try {
      const r = await api('POST', '/api/ocr/image', { image: img.split(',')[1] || '' });
      setEngine(r.engine || '');
      setText(r.text || '');
      setTrans('');
      setOcrErr('');
      if (r.text) message.success('已识别文字');
    } catch (e) {
      message.error(e.message || '识别失败');
    } finally {
      setBusy(false);
    }
  };

  const copyText = async () => {
    if (!text) return;
    try {
      await navigator.clipboard.writeText(text);
      message.success('已复制文字');
    } catch {
      message.warning('复制失败，请手动选中');
    }
  };

  const translateText = async () => {
    if (!text.trim() || transBusy) return;
    setTransBusy(true);
    try {
      const r = await api('POST', '/api/ocr/translate', { text });
      setTrans(r.translation || '');
    } catch (e) {
      message.error(e.message || '翻译失败');
    } finally {
      setTransBusy(false);
    }
  };

  const copyTrans = async () => {
    if (!trans) return;
    try {
      await navigator.clipboard.writeText(trans);
      message.success('已复制译文');
    } catch {
      message.warning('复制失败，请手动选中');
    }
  };

  const pinToDesktop = async () => {
    if (!img) return;
    setPinBusy(true);
    try {
      await api('POST', '/api/ocr/pin', { image: img.split(',')[1] || '', title: '截图钉住' });
      message.success('已钉到桌面（双击图可关闭）');
    } catch (e) {
      message.error(e.message || '钉图失败');
    } finally {
      setPinBusy(false);
    }
  };

  const installEngine = async () => {
    if (installing) return;
    setInstalling(true);
    try {
      const r = await api('POST', '/api/ocr/install', {});
      if (r.ok) {
        message.success(r.message || '本地识别引擎安装成功');
        const d = await api('GET', '/api/ocr/status');
        applyEngines(d.engines || []);
      } else {
        message.error(r.message || '安装失败');
      }
    } catch (e) {
      message.error(e.message || '安装失败');
    } finally {
      setInstalling(false);
    }
  };

  useEffect(() => {
    api('GET', '/api/ocr/status').then((d) => {
      applyEngines(d.engines || []);
      if (!d.available) message.warning('未检测到 OCR 引擎，可点击下方「安装本地识别引擎」');
    }).catch(() => { if (enginesCached === null) applyEngines([]); });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  /* ---------- 截图库（snips） ---------- */
  const [libItems, setLibItems] = useState(null);   // null = 首次加载中
  const [libTotal, setLibTotal] = useState(0);
  const [libFrames, setLibFrames] = useState(null); // 搜索时附带的屏幕记忆帧命中
  const [libStats, setLibStats] = useState(null);   // {count, bytes}
  const [libQ, setLibQ] = useState('');
  const [libLoading, setLibLoading] = useState(false);

  const loadLib = async (q = libQ) => {
    setLibLoading(true);
    try {
      const d = await api('GET', `/api/snips?q=${encodeURIComponent(q)}&limit=60`);
      setLibItems(d.items || []);
      setLibTotal(d.total || 0);
      setLibFrames(d.frames || null);
      const s = await api('GET', '/api/snips/stats');
      setLibStats(s || null);
    } catch {
      setLibItems([]);
      setLibFrames(null);
    } finally {
      setLibLoading(false);
    }
  };

  useEffect(() => { loadLib(''); /* 首次进入拉一次 */ }, []);  // eslint-disable-line react-hooks/exhaustive-deps

  const deleteSnip = async (id) => {
    try {
      await api('DELETE', `/api/snips/${id}`);
      message.success('已删除');
      loadLib();
    } catch (e) {
      message.error(e.message || '删除失败');
    }
  };

  const clearLib = async () => {
    try {
      const r = await api('POST', '/api/snips/clear', {});
      message.success(`已清空 ${r.removed} 张入库截图`);
      loadLib();
    } catch (e) {
      message.error(e.message || '清空失败');
    }
  };

  const openOutDir = async () => {
    const apiObj = window.pywebview?.api;
    if (!apiObj?.open_path || !libStats?.path) {
      message.info(libStats?.path ? `入库截图在：${libStats.path}` : '打开目录需在桌面端使用');
      return;
    }
    await apiObj.open_path(libStats.path);
  };

  const probed = engines !== null;   // 接口已返回才下发结论
  const engineLabel = engines?.includes('rapidocr') ? '本地模型引擎'
    : engines?.[0] || '不可用';

  /* 主操作按钮组：只在顶栏出现一次（空态热区点击 = 自由框选，不再重复按钮） */
  const snipActions = (size) => (
    <>
      <Button type="primary" size={size} icon={<AimOutlined />}
        loading={snipping} onClick={freeSnip}>
        自由框选
      </Button>
      <Button size={size} icon={<CameraOutlined />} loading={busy} onClick={capture}>
        截取全屏
      </Button>
      <Button size={size} icon={<ScissorOutlined />}
        onClick={() => fileRef.current?.click()}>
        选择图片
      </Button>
      <Tooltip title="把当前截图钉在桌面最顶层，双击关闭">
        <Button size={size} icon={<PushpinOutlined />} loading={pinBusy}
          disabled={!img} onClick={pinToDesktop}>
          钉到桌面
        </Button>
      </Tooltip>
    </>
  );

  return (
    <div className="page ocr-screen">
      {/* 顶栏：标题 + 引擎状态 + 主操作 */}
      <PageHead
        icon={<CameraOutlined />}
        title="截图 OCR"
        sub="微信式框选截图 · 支持标注 · 离线识别文字 · 可钉到桌面置顶"
        stats={probed ? (
          <Tag className="ocr-engine-tag" color={engines.length ? 'blue' : 'red'}>
            {engineLabel}
          </Tag>
        ) : (
          /* 首进未知态：中性占位，不先闪「不可用」再翻蓝 */
          <Tag className="ocr-engine-tag" color="default">检测中…</Tag>
        )}
        acts={<Space wrap size={8}>{snipActions('middle')}</Space>}
      />

      <input ref={fileRef} type="file" accept="image/*" hidden onChange={onFile} />

      {probed && !engines.includes('rapidocr') && engines.length > 0 && (
        <div className="ocr-install">
          <span>
            当前使用系统引擎 <Tag>{engines[0]}</Tag>
            部分电脑的系统识别会失效——建议安装本地模型引擎（约 60 MB，装完离线识别更准）
          </span>
          <Button size="small" type="primary" ghost loading={installing}
            onClick={installEngine}>
            {installing ? '安装中，约 1-2 分钟…' : '安装本地识别引擎'}
          </Button>
        </div>
      )}
      {probed && !engines.length && (
        <div className="ocr-install">
          <span>未检测到可用 OCR 引擎，建议安装本地模型引擎（约 60 MB，离线识别）</span>
          <Button size="small" type="primary" ghost loading={installing}
            onClick={installEngine}>
            {installing ? '安装中，约 1-2 分钟…' : '安装本地识别引擎'}
          </Button>
        </div>
      )}

      {snipping && (
        <div className="ocr-waiting">
          <Spin size="small" />
          正在等待框选：在屏幕上拖出区域，工具条里「完成」回传到这里，Esc 取消
        </div>
      )}

      {/* 工作台：左预览舞台 | 右识别结果，全部内滚 */}
      <div className="ocr-work">
        <div className="ocr-preview card">
          <div className="ocr-canvas">
            {img ? (
              <img src={img} alt="截图预览" />
            ) : (
              <div
                className="ocr-empty"
                onClick={freeSnip}
                onDragOver={(e) => {
                  if (!e.dataTransfer.types.includes('Files')) return;
                  e.preventDefault();
                }}
                onDrop={(e) => {
                  e.preventDefault();
                  const f = e.dataTransfer.files?.[0];
                  if (f) recognizeFile(f);
                }}
              >
                <CameraOutlined />
                <p>点击「自由框选」截屏，或把图片拖到这里识别</p>
                <span>框选时支持矩形、箭头、画笔、马赛克等标注，可钉到桌面置顶</span>
              </div>
            )}
            {busy && <div className="ocr-loading"><Spin /> 识别中…</div>}
          </div>
          <div className="ocr-preview-foot">
            <span>{meta ? `${meta.w} × ${meta.h} · ${meta.kb} KB` : '暂无截图'}</span>
            {engine && <Tag color="blue">{engine}</Tag>}
          </div>
        </div>

        <div className="ocr-text card">
          <div className="ocr-text-head">
            <span><FileImageOutlined /> 识别结果</span>
            <Space size={4}>
              <Button size="small" type="text" icon={<TranslationOutlined />}
                disabled={!text.trim() || transBusy} loading={transBusy}
                onClick={translateText}>
                {transBusy ? '翻译中…' : '翻译'}
              </Button>
              <Button size="small" type="text" icon={<CopyOutlined />}
                disabled={!text} onClick={copyText}>
                复制
              </Button>
              <Button size="small" type="text" icon={<ReloadOutlined />}
                disabled={!img || busy} onClick={recognizeAgain}>
                重新识别
              </Button>
            </Space>
          </div>
          <textarea
            className="ocr-textarea"
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="识别出的文字会出现在这里，可编辑后复制"
            spellCheck={false}
          />
          {trans && (
            <div className="ocr-trans">
              <div className="ocr-trans-head">
                <span><TranslationOutlined /> 译文</span>
                <Button size="small" type="text" icon={<CopyOutlined />}
                  onClick={copyTrans}>
                  复制译文
                </Button>
              </div>
              <div className="ocr-trans-body">{trans}</div>
            </div>
          )}
          <div className="ocr-text-foot">
            <span>{text ? `${text.length} 字` : ''}</span>
            {ocrErr && <span className="ocr-err">{ocrErr}</span>}
          </div>
        </div>
      </div>

      {/* 截图库：固定高度抽屉，内部滚动 */}
      <div className="ocr-lib card">
        <div className="ocr-lib-head">
          <span>
            <AppstoreOutlined /> 截图库
            {libStats && (
              <span className="ocr-lib-meta">
                {libStats.count} 张 · {(libStats.bytes / 1024 / 1024).toFixed(1)} MB · 识别成功自动入库
              </span>
            )}
          </span>
          <Space size={6}>
            <SearchInput
              size="small"
              value={libQ}
              placeholder="搜图里的文字…"
              style={{ width: 200 }}
              onChange={(e) => setLibQ(e.target.value)}
              onPressEnter={() => loadLib()}
            />
            <Button size="small" type="text" icon={<SearchOutlined />}
              onClick={() => loadLib()} title="搜索" />
            <Tooltip title="打开所在文件夹">
              <Button size="small" type="text" icon={<FolderOpenOutlined />} onClick={openOutDir} />
            </Tooltip>
            <Tooltip title="刷新">
              <Button size="small" type="text" icon={<ReloadOutlined />} onClick={() => loadLib()} />
            </Tooltip>
            <Popconfirm
              title="清空截图库？"
              description="所有入库截图（含文件）都会删除，不可恢复"
              okText="清空"
              cancelText="取消"
              okButtonProps={{ danger: true }}
              onConfirm={clearLib}
            >
              <Button size="small" type="text" danger icon={<ClearOutlined />} title="清空" />
            </Popconfirm>
          </Space>
        </div>
        <div className="ocr-lib-body ocr-scroll">
          {/* 跨库搜索：一句话同时命中截图与屏幕记忆帧，胶片条点开看原图 */}
          {libQ && libFrames?.items?.length > 0 && (
            <div className="ocr-lib-frames">
              <div className="ocr-lib-frames-head">
                <span>屏幕记忆也命中 <b>{libFrames.total}</b> 帧</span>
                <span className="ocr-lib-meta">后台屏幕记忆 · 点开看原图</span>
              </div>
              <div className="ocr-lib-frames-row">
                {libFrames.items.map((f) => (
                  <a key={f.id} className="ocr-lib-frame" target="_blank" rel="noreferrer"
                    href={`/api/memory/frame/${f.id}.jpg`}
                    title={[f.app, f.title].filter(Boolean).join(' · ')}>
                    <img loading="lazy" src={`/api/memory/frame/${f.id}.jpg`} alt="" />
                    <span className="t">{f.excerpt || f.title || f.app}</span>
                  </a>
                ))}
              </div>
            </div>
          )}
          {libItems === null || libLoading ? (
            <div className="ocr-lib-loading"><Spin size="small" /></div>
          ) : libItems.length ? (
            <>
              <div className="ocr-lib-grid">
                {libItems.map((s) => (
                  <div key={s.id} className="ocr-lib-card">
                    <div className="ocr-lib-thumb">
                      <AntImage
                        src={`/api/snips/${s.id}.png`}
                        alt={s.name}
                        width={150}
                        style={{ borderRadius: 6, objectFit: 'cover' }}
                      />
                    </div>
                    <div className="ocr-lib-info">
                      <div className="time">{fmtAgo(s.ts)}</div>
                      <div className="txt" title={s.text}>{s.text || '（无识别文字）'}</div>
                      <div className="ops">
                        <Button size="small" type="text" icon={<CopyOutlined />}
                          disabled={!s.text}
                          onClick={async () => {
                            try {
                              const d = await api('GET', `/api/snips/${s.id}`);
                              await navigator.clipboard.writeText(d.snip.text || '');
                              message.success('已复制文字');
                            } catch {
                              message.warning('复制失败');
                            }
                          }} title="复制文字" />
                        <Popconfirm
                          title="删除这张截图？"
                          description="文件与记录会一起删除"
                          okText="删除"
                          cancelText="取消"
                          okButtonProps={{ danger: true }}
                          onConfirm={() => deleteSnip(s.id)}
                        >
                          <Button size="small" type="text" danger icon={<DeleteOutlined />} title="删除" />
                        </Popconfirm>
                      </div>
                    </div>
                  </div>
                ))}
              </div>
              {libTotal > libItems.length && (
                <div className="ocr-lib-more">
                  共 {libTotal} 条，当前显示 {libItems.length} 条（可输入关键词缩小范围）
                </div>
              )}
            </>
          ) : !(libQ && libFrames?.items?.length) && (
            <Empty
              image={Empty.PRESENTED_IMAGE_SIMPLE}
              description={libQ ? '没有命中的截图，换个关键词试试' : '还没有入库截图——识别成功后会自动存进来'}
              style={{ margin: '24px 0' }}
            />
          )}
        </div>
      </div>
    </div>
  );
}
