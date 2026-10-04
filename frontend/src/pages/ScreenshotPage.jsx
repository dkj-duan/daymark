import React, { useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Space, Spin, Tag, Tooltip } from 'antd';
import {
  AimOutlined, CameraOutlined, CopyOutlined, FileImageOutlined, PushpinOutlined,
  ReloadOutlined, ScissorOutlined,
} from '@ant-design/icons';
import { api } from '../api.js';
import '../styles/screenshot.css';

/** 工具箱 · 截图 OCR：微信式框选 → 识别文字 → 复制；可把截图钉到桌面置顶 */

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
  // null = 未知（首进且接口未回），[] = 确认无引擎
  const [engines, setEngines] = useState(enginesCached);
  const applyEngines = (list) => { enginesCached = list; setEngines(list); };
  const fileRef = useRef(null);

  const readSize = (dataUrl) => {
    const probe = new Image();
    probe.onload = () => setMeta({
      w: probe.naturalWidth, h: probe.naturalHeight,
      kb: Math.round((dataUrl.length - (dataUrl.indexOf(',') + 1)) * 0.75 / 1024),
    });
    probe.src = dataUrl;
  };

  const applyOcr = (r) => {
    setText(r.text || '');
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

  const onFile = async (e) => {
    const f = e.target.files?.[0];
    e.target.value = '';
    if (!f) return;
    setBusy(true);
    try {
      const buf = await f.arrayBuffer();
      const b64 = btoa(String.fromCharCode(...new Uint8Array(buf)));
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

  const recognizeAgain = async () => {
    if (!img || busy) return;
    setBusy(true);
    try {
      const r = await api('POST', '/api/ocr/image', { image: img.split(',')[1] || '' });
      setEngine(r.engine || '');
      setText(r.text || '');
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

  const probed = engines !== null;   // 接口已返回才下发结论
  const engineLabel = engines?.includes('rapidocr') ? '本地模型引擎'
    : engines?.[0] || '不可用';

  return (
    <div className="page ocr-screen">
      <div className="ocr-head">
        <div className="ocr-head-txt">
          <h3>截图 OCR
            {probed ? (
              <Tag className="ocr-engine-tag" color={engines.length ? 'blue' : 'red'}>
                {engineLabel}
              </Tag>
            ) : (
              /* 首进未知态：中性占位，不先闪「不可用」再翻蓝 */
              <Tag className="ocr-engine-tag" color="default">检测中…</Tag>
            )}
          </h3>
          <div className="ocr-sub">微信式框选截图 · 支持标注 · 离线识别文字 · 可钉到桌面置顶</div>
        </div>
        <Space wrap size={10}>
          <Button type="primary" size="large" icon={<AimOutlined />}
            loading={snipping} onClick={freeSnip}>
            自由框选
          </Button>
          <Button size="large" icon={<CameraOutlined />} loading={busy} onClick={capture}>
            截取全屏
          </Button>
          <Button size="large" icon={<ScissorOutlined />} onClick={() => fileRef.current?.click()}>
            选择图片
          </Button>
          <Tooltip title="把当前截图钉在桌面最顶层，双击关闭">
            <Button size="large" icon={<PushpinOutlined />} loading={pinBusy}
              disabled={!img} onClick={pinToDesktop}>
              钉到桌面
            </Button>
          </Tooltip>
          <input ref={fileRef} type="file" accept="image/*" hidden onChange={onFile} />
        </Space>
      </div>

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

      <div className="ocr-body">
        <div className="ocr-preview card">
          <div className="ocr-canvas">
            {img ? (
              <img src={img} alt="截图预览" />
            ) : (
              <div className="ocr-empty">
                <CameraOutlined />
                <p>还没有截图</p>
                <span>框选时支持矩形、箭头、画笔、马赛克等标注，可钉到桌面置顶</span>
                <Space size={10} className="ocr-empty-actions">
                  <Button type="primary" icon={<AimOutlined />}
                    loading={snipping} onClick={freeSnip}>
                    自由框选
                  </Button>
                  <Button icon={<CameraOutlined />} loading={busy} onClick={capture}>
                    截取全屏
                  </Button>
                  <Button icon={<ScissorOutlined />} onClick={() => fileRef.current?.click()}>
                    选择图片
                  </Button>
                </Space>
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
          <div className="ocr-text-foot">
            <span>{text ? `${text.length} 字` : ''}</span>
            {ocrErr && <span className="ocr-err">{ocrErr}</span>}
          </div>
        </div>
      </div>
    </div>
  );
}
