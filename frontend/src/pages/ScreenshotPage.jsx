import React, { useCallback, useEffect, useRef, useState } from 'react';
import { usePagePending } from '../components/PagePreparation.jsx';
import { App as AntApp, Button, Dropdown, Space, Spin, Tag, Tooltip } from 'antd';
import {
  AimOutlined, CameraOutlined, ClockCircleOutlined, CloseCircleOutlined,
  CopyOutlined, DownloadOutlined, DownOutlined, FileImageOutlined,
  FileTextOutlined, LinkOutlined, PushpinOutlined, QrcodeOutlined,
  ReloadOutlined, RobotOutlined, ScissorOutlined, TranslationOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import PageHead from '../components/PageHead.jsx';
import AiModelControl from '../components/AiModelControl.jsx';
import { ocrNotePayload } from '../features/notes/ocrNote.js';
import '../styles/screenshot.css';

/** 工具箱 · 截图 OCR：微信式框选 → 识别文字 / 二维码 → 粘贴 / 历史 / 钉图置顶。 */

/* 引擎状态模块级缓存：避免二次进入时闪「不可用」/安装条 */
let enginesCached = null;
const MAX_HISTORY = 8;

function isSafeHttpUrl(text) {
  const s = String(text || '').trim();
  return /^https?:\/\/\S+$/i.test(s);
}

function dataUrlToBlob(dataUrl) {
  const [head, b64] = String(dataUrl || '').split(',');
  const mime = head?.match(/:(.*?);/)?.[1] || 'image/png';
  const bin = atob(b64 || '');
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i += 1) bytes[i] = bin.charCodeAt(i);
  return new Blob([bytes], { type: mime });
}

export default function ScreenshotPage({ go }) {
  const { message } = AntApp.useApp();
  const [img, setImg] = useState('');           // data URL
  const [text, setText] = useState('');
  const [engine, setEngine] = useState('');
  const [meta, setMeta] = useState(null);       // { w, h, kb }
  const [busy, setBusy] = useState(false);      // 截全屏 / 选图识别中
  const [snipping, setSnipping] = useState(false);
  const [countdown, setCountdown] = useState(0); // 延迟截图倒计时秒数
  const [installing, setInstalling] = useState(false);
  const [pinBusy, setPinBusy] = useState(false);
  const [askAiBusy, setAskAiBusy] = useState(false);
  const [pinnedCount, setPinnedCount] = useState(0);
  const [ocrErr, setOcrErr] = useState('');
  const [trans, setTrans] = useState('');
  const [transBusy, setTransBusy] = useState(false);
  const [qrTexts, setQrTexts] = useState([]);
  const [noteBusy, setNoteBusy] = useState(false);
  const [savedNote, setSavedNote] = useState(null);
  const [savedInbox, setSavedInbox] = useState(null);
  const [history, setHistory] = useState([]);   // [{ id, url, text, engine, ocrErr, qrTexts, at }]
  const [engines, setEngines] = useState(enginesCached);

  const savedNoteUid = savedNote?.image === img && savedNote?.text === text ? savedNote.uid : '';
  const savedInboxId = savedInbox?.image === img && savedInbox?.text === text ? savedInbox.id : '';
  const applyEngines = (list) => { enginesCached = list; setEngines(list); };
  const fileRef = useRef(null);
  const timerRef = useRef(null);
  const imageRequest = useRef(0);
  const translationRequest = useRef(0);

  const cancelCountdown = useCallback(() => {
    if (timerRef.current) {
      clearInterval(timerRef.current);
      timerRef.current = null;
    }
    setCountdown(0);
  }, []);

  const invalidateTranslation = () => {
    translationRequest.current += 1;
    setTransBusy(false);
    setTrans('');
  };

  useEffect(() => () => {
    cancelCountdown();
    imageRequest.current += 1;
    translationRequest.current += 1;
  }, [cancelCountdown]);

  const readSize = (dataUrl, request) => {
    setMeta(null);
    const probe = new window.Image();
    probe.onload = () => request === imageRequest.current && setMeta({
      w: probe.naturalWidth, h: probe.naturalHeight,
      kb: Math.round((dataUrl.length - (dataUrl.indexOf(',') + 1)) * 0.75 / 1024),
    });
    probe.src = dataUrl;
  };

  const pushHistory = (entry) => {
    setHistory((prev) => {
      const next = [entry, ...prev.filter((x) => x.url !== entry.url)];
      return next.slice(0, MAX_HISTORY);
    });
  };

  const detectQr = useCallback((b64, request, url) => {
    setQrTexts([]);
    if (!b64) return;
    api('POST', '/api/qr/decode', { image: b64 })
      .then((d) => {
        if (request !== imageRequest.current) return;
        const found = Array.isArray(d?.texts) ? d.texts.filter(Boolean) : [];
        if (found.length) {
          setQrTexts(found);
          setHistory((prev) => prev.map((x) => (x.url === url ? { ...x, qrTexts: found } : x)));
        }
      })
      .catch(() => { /* 无二维码或 cv2 缺席时静默跳过 */ });
  }, []);

  const applyOcr = (r, url, b64, request) => {
    const outText = r.text || '';
    const outEngine = r.engine || '';
    const outErr = r.ocr_error || '';
    setText(outText);
    setSavedNote(null);
    invalidateTranslation();
    setEngine(outEngine);
    setOcrErr(outErr);
    if (url) {
      pushHistory({
        id: `${Date.now()}-${Math.random().toString(36).slice(2, 6)}`,
        url, text: outText, engine: outEngine, ocrErr: outErr, qrTexts: [],
        at: new Date().toLocaleTimeString([], { hour: '2-digit', minute: '2-digit', second: '2-digit' }),
      });
      detectQr(b64, request, url);
    }
    if (r.format_warning) message.warning(r.format_warning);
    else if (outText) message.success('已识别文字');
    else if (outErr) message.warning(outErr);
  };

  const freeSnip = useCallback(async () => {
    if (busy || snipping) return;
    cancelCountdown();
    const request = ++imageRequest.current;
    setSnipping(true);
    try {
      const r = await api('POST', '/api/ocr/snip', {});
      if (request !== imageRequest.current) return;
      if (r.ok && r.image) {
        const url = `data:image/png;base64,${r.image}`;
        setImg(url);
        readSize(url, request);
        applyOcr(r, url, r.image, request);
      } else if (r.timeout) {
        message.warning('框选超时已退出，请重试');
      }
    } catch (e) {
      message.error(e.message || '无法启动截图');
    } finally {
      if (request === imageRequest.current) setSnipping(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [busy, snipping, cancelCountdown, message]);

  const startDelayedSnip = (seconds) => {
    if (busy || snipping) return;
    cancelCountdown();
    setCountdown(seconds);
    let left = seconds;
    timerRef.current = setInterval(() => {
      left -= 1;
      if (left <= 0) {
        cancelCountdown();
        freeSnip();
      } else {
        setCountdown(left);
      }
    }, 1000);
  };

  const capture = async () => {
    if (snipping) return;
    cancelCountdown();
    const request = ++imageRequest.current;
    setBusy(true);
    try {
      const r = await api('POST', '/api/ocr/capture', { ocr: true });
      if (request !== imageRequest.current) return;
      const url = `data:image/png;base64,${r.image}`;
      setImg(url);
      readSize(url, request);
      applyOcr(r, url, r.image, request);
    } catch (e) {
      if (request === imageRequest.current) message.error(e.message || '截图失败');
    } finally {
      if (request === imageRequest.current) setBusy(false);
    }
  };

  const recognizeFile = useCallback(async (f) => {
    if (snipping) return;
    cancelCountdown();
    const request = ++imageRequest.current;
    setBusy(true);
    try {
      const bytes = new Uint8Array(await f.arrayBuffer());
      if (request !== imageRequest.current) return;
      let bin = '';
      for (let i = 0; i < bytes.length; i += 8192) {
        bin += String.fromCharCode(...bytes.subarray(i, i + 8192));
      }
      const b64 = btoa(bin);
      const mime = f.type?.startsWith('image/') ? f.type : 'image/png';
      const url = `data:${mime};base64,${b64}`;
      setImg(url);
      setText(''); invalidateTranslation(); setSavedNote(null); setOcrErr(''); setEngine(''); setQrTexts([]);
      readSize(url, request);
      const r = await api('POST', '/api/ocr/image', { image: b64 });
      if (request === imageRequest.current) applyOcr(r, url, b64, request);
    } catch (err) {
      if (request === imageRequest.current) message.error(err.message || '识别失败');
    } finally {
      if (request === imageRequest.current) setBusy(false);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [snipping, cancelCountdown, message]);

  /* Ctrl+V 直接粘贴剪贴板图片识别 */
  useEffect(() => {
    const onPaste = (e) => {
      const t = e.target;
      const tag = String(t?.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'textarea' || t?.isContentEditable) return;
      const items = [...(e.clipboardData?.items || [])];
      const imgItem = items.find((it) => it.type?.startsWith('image/'));
      if (!imgItem) return;
      const file = imgItem.getAsFile();
      if (file) {
        e.preventDefault();
        message.info('已粘贴剪贴板图片，正在识别…');
        recognizeFile(file);
      }
    };
    window.addEventListener('paste', onPaste);
    return () => window.removeEventListener('paste', onPaste);
  }, [recognizeFile, message]);

  const onFile = async (e) => {
    const f = e.target.files?.[0];
    e.target.value = '';
    if (f) await recognizeFile(f);
  };

  const recognizeAgain = async () => {
    if (!img || busy || snipping) return;
    const request = ++imageRequest.current;
    const b64 = img.split(',')[1] || '';
    setBusy(true);
    try {
      const r = await api('POST', '/api/ocr/image', { image: b64 });
      if (request === imageRequest.current) applyOcr(r, img, b64, request);
    } catch (e) {
      if (request === imageRequest.current) message.error(e.message || '识别失败');
    } finally {
      if (request === imageRequest.current) setBusy(false);
    }
  };

  const restoreHistory = (item) => {
    if (!item) return;
    const request = ++imageRequest.current;
    setImg(item.url);
    setText(item.text || '');
    setEngine(item.engine || '');
    setOcrErr(item.ocrErr || '');
    setQrTexts(item.qrTexts || []);
    invalidateTranslation();
    setSavedNote(null);
    readSize(item.url, request);
  };

  const copyText = async (val = text, tip = '已复制文字') => {
    if (!val) return;
    try {
      await navigator.clipboard.writeText(val);
      message.success(tip);
    } catch {
      message.warning('复制失败，请手动选中');
    }
  };

  const copyImage = async () => {
    if (!img) return;
    try {
      if (navigator.clipboard?.write && window.ClipboardItem) {
        const blob = dataUrlToBlob(img);
        await navigator.clipboard.write([new window.ClipboardItem({ [blob.type || 'image/png']: blob })]);
        message.success('图片已复制到剪贴板');
        return;
      }
      throw new Error('no-clipboard-api');
    } catch {
      message.warning('当前环境不支持直接复制图片，可点「钉到桌面」或「另存 PNG」');
    }
  };

  const savePng = () => {
    if (!img) return;
    const a = document.createElement('a');
    const ts = new Date().toISOString().replace(/[-:T]/g, '').slice(0, 15);
    a.href = img;
    a.download = `snip-${ts}.png`;
    document.body.appendChild(a);
    a.click();
    a.remove();
    message.success('已触发保存 PNG');
  };

  const saveTextAsNote = async () => {
    if (!img || busy || snipping || noteBusy || savedNoteUid) return;
    setNoteBusy(true);
    try {
      const result = await api('POST', '/api/ocr/save-note', ocrNotePayload(img, text));
      setSavedNote({ uid: result.note.uid, image: img, text });
      message.success('截图和识别文字已保存为笔记');
    } catch (e) { message.error(`保存笔记失败：${e.message}`); }
    finally { setNoteBusy(false); }
  };

  const saveToInbox = async () => {
    if (!img || busy || snipping || noteBusy || savedInboxId) return;
    setNoteBusy(true);
    try {
      const { item } = await api('POST', '/api/ocr/save-inbox', ocrNotePayload(img, text));
      setSavedInbox({ id: item.id, image: img, text });
      message.success('截图和识别文字已存入收件箱');
    } catch (error) { message.error(error.message); }
    finally { setNoteBusy(false); }
  };

  const translateText = async () => {
    if (!text.trim() || transBusy || busy || snipping) return;
    const request = ++translationRequest.current;
    setTransBusy(true);
    try {
      const r = await api('POST', '/api/ocr/translate', { text });
      if (request === translationRequest.current) setTrans(r.translation || '');
    } catch (e) {
      if (request === translationRequest.current) message.error(e.message || '翻译失败');
    } finally {
      if (request === translationRequest.current) setTransBusy(false);
    }
  };

  const pinToDesktop = async () => {
    if (!img) return;
    setPinBusy(true);
    try {
      const r = await api('POST', '/api/ocr/pin', { image: img.split(',')[1] || '', title: '截图钉住' });
      setPinnedCount((n) => n + 1);
      message.success(r.clipboard
        ? '已钉到桌面并复制（Ctrl+滚轮调透明度，右键打开菜单，双击关闭）'
        : '已钉到桌面（Ctrl+滚轮调透明度，右键打开菜单，双击关闭）');
    } catch (e) {
      message.error(e.message || '钉图失败');
    } finally {
      setPinBusy(false);
    }
  };

  const closePins = async () => {
    try {
      const r = await api('POST', '/api/ocr/pin/close', {});
      setPinnedCount(r.remaining || 0);
      if (r.remaining) message.warning(`已关闭 ${r.closed} 张，还有 ${r.remaining} 张正在关闭`);
      else if (r.closed) message.success(`已关闭 ${r.closed} 张桌面钉图`);
      else message.info('桌面已没有钉图');
    } catch (e) {
      message.error(e.message || '关闭钉图失败');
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

  const probed = engines !== null;
  usePagePending(!probed);
  const engineLabel = engines?.includes('rapidocr') ? '本地模型引擎' : engines?.[0] || '不可用';

  const delayMenu = {
    items: [
      { key: '3', label: '延迟 3 秒框选', icon: <ClockCircleOutlined /> },
      { key: '5', label: '延迟 5 秒框选', icon: <ClockCircleOutlined /> },
    ],
    onClick: ({ key }) => startDelayedSnip(Number(key)),
  };

  const askAiWithScreenshot = async () => {
    if (!img || askAiBusy) return;
    setAskAiBusy(true);
    try {
      const res = await api('POST', '/api/ai/ask-image', {
        name: `截图-${new Date().toTimeString().slice(0, 8).replace(/:/g, '')}.png`,
        data_base64: img,
      });
      // 立刻消费并推送到全局 AI 对话，避免聚焦重复拉取
      api('GET', '/api/ai/pending-image?consume=1').catch(() => {});
      window.dispatchEvent(new CustomEvent('vigil-ai-ask-image', { detail: res }));
    } catch (e) {
      message.error(e.message || '发送截图给 AI 失败');
    } finally {
      setAskAiBusy(false);
    }
  };

  const snipActions = (size) => (
    <>
      <Space.Compact size={size}>
        <Button type="primary" icon={<AimOutlined />}
          disabled={busy || countdown > 0} loading={snipping} onClick={freeSnip}>
          自由框选
        </Button>
        <Dropdown menu={delayMenu} trigger={['click']} disabled={busy || snipping}>
          <Button type="primary" icon={<DownOutlined />} title="延迟截图（适合截菜单/气泡）" />
        </Dropdown>
      </Space.Compact>
      <Button size={size} icon={<CameraOutlined />} disabled={snipping || countdown > 0} loading={busy} onClick={capture}>
        截取全屏
      </Button>
      <Button size={size} icon={<ScissorOutlined />} disabled={snipping}
        onClick={() => fileRef.current?.click()}>
        选择图片
      </Button>
      <Tooltip title="将当前截图一键发给全局 AI 分析（自动提取 OCR 文本并支持视觉理解）">
        <Button size={size} icon={<RobotOutlined />} loading={askAiBusy}
          disabled={!img} onClick={askAiWithScreenshot}>
          问 AI
        </Button>
      </Tooltip>
      <Tooltip title="把当前截图钉在桌面最顶层（Ctrl+滚轮调透明度，右键菜单，双击关闭）">
        <Button size={size} icon={<PushpinOutlined />} loading={pinBusy}
          disabled={!img} onClick={pinToDesktop}>
          钉到桌面
        </Button>
      </Tooltip>
      {pinnedCount > 0 && (
        <Tooltip title="一键关闭本次钉到桌面的全部截图">
          <Button size={size} icon={<CloseCircleOutlined />} onClick={closePins}>
            关闭钉图
          </Button>
        </Tooltip>
      )}
    </>
  );

  return (
    <div className="page ocr-screen">
      <PageHead
        icon={<CameraOutlined />}
        title="截图 OCR"
        sub="框选标注 · Ctrl+V 粘贴识字 · 二维码识别 · 延迟截图 · 钉图透明对比"
        stats={probed ? (
          <Tag className="ocr-engine-tag" color={engines.length ? 'blue' : 'red'}>
            {engineLabel}
          </Tag>
        ) : (
          <Tag className="ocr-engine-tag" color="default">检测中…</Tag>
        )}
        acts={<Space wrap size={8}><AiModelControl scene="translate" />{snipActions('middle')}</Space>}
      />

      <input ref={fileRef} type="file" accept="image/*" hidden onChange={onFile} />

      {probed && !engines.includes('rapidocr') && engines.length > 0 && (
        <div className="ocr-install">
          <span>
            当前使用系统引擎 <Tag>{engines[0]}</Tag>
            建议安装本地模型引擎（约 60 MB，装完离线识别更准）
          </span>
          <Button size="small" type="primary" ghost loading={installing} onClick={installEngine}>
            {installing ? '安装中，约 1-2 分钟…' : '安装本地识别引擎'}
          </Button>
        </div>
      )}
      {probed && !engines.length && (
        <div className="ocr-install">
          <span>未检测到可用 OCR 引擎，建议安装本地模型引擎（约 60 MB，离线识别）</span>
          <Button size="small" type="primary" ghost loading={installing} onClick={installEngine}>
            {installing ? '安装中，约 1-2 分钟…' : '安装本地识别引擎'}
          </Button>
        </div>
      )}

      {countdown > 0 && (
        <div className="ocr-waiting ocr-countdown">
          <ClockCircleOutlined />
          <span><b>{countdown} 秒</b> 后开始框选，现在可以去打开右键菜单或悬停气泡…</span>
          <span className="spacer" />
          <Button size="small" onClick={cancelCountdown}>取消</Button>
        </div>
      )}

      {snipping && (
        <div className="ocr-waiting">
          <Spin size="small" />
          <span>框选中：Ctrl+Z/Y 撤销重做 · 方向键微调 1px · Shift 正方/正圆/45° · Ctrl+C 复制 · Esc 取消</span>
        </div>
      )}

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
                <p>点击「自由框选」截屏，或 Ctrl+V 粘贴 / 拖入图片</p>
                <span>支持多行文字标注、Shift 正方/正圆、钉图 Ctrl+滚轮调透明度与二维码自动识别</span>
              </div>
            )}
            {busy && <div className="ocr-loading"><Spin /> 识别中…</div>}
          </div>

          {qrTexts.length > 0 && (
            <div className="ocr-qr-bar">
              <QrcodeOutlined className="ocr-qr-ico" />
              <span className="ocr-qr-txt" title={qrTexts[0]}>检测到二维码：{qrTexts[0]}</span>
              <Space size={4}>
                <Button size="small" type="text" icon={<CopyOutlined />}
                  onClick={() => copyText(qrTexts[0], '已复制二维码内容')}>复制</Button>
                {isSafeHttpUrl(qrTexts[0]) && (
                  <Button size="small" type="link" icon={<LinkOutlined />}
                    onClick={() => window.open(qrTexts[0], '_blank', 'noopener,noreferrer')}>打开</Button>
                )}
              </Space>
            </div>
          )}

          {history.length > 1 && (
            <div className="ocr-history-strip">
              {history.map((item) => (
                <button
                  key={item.id}
                  type="button"
                  className={`ocr-hist-thumb${item.url === img ? ' on' : ''}`}
                  title={`${item.at} · 点击切换回此截图`}
                  onClick={() => restoreHistory(item)}
                >
                  <img src={item.url} alt="" />
                </button>
              ))}
            </div>
          )}

          <div className="ocr-preview-foot">
            <span>{meta ? `${meta.w} × ${meta.h} · ${meta.kb} KB` : '暂无截图（支持 Ctrl+V 粘贴）'}</span>
            <Space size={6}>
              {img && (
                <>
                  <Button size="small" type="text" icon={<CopyOutlined />} onClick={copyImage}>复制图片</Button>
                  <Button size="small" type="text" icon={<DownloadOutlined />} onClick={savePng}>另存 PNG</Button>
                </>
              )}
              {engine && <Tag color="blue">{engine}</Tag>}
            </Space>
          </div>
        </div>

        <div className="ocr-text card">
          <div className="ocr-text-head">
            <span><FileImageOutlined /> 识别结果</span>
            <Space size={4} wrap>
              <Button size="small" type="text" icon={<FileTextOutlined />}
                disabled={!img || busy || snipping || !!savedNoteUid} loading={noteBusy} onClick={saveTextAsNote}>截图存笔记</Button>
              {savedNoteUid && <Button size="small" type="link" onClick={() => go?.(`#/notes/${savedNoteUid}`)}>打开笔记</Button>}
              <Button size="small" disabled={!img || busy || snipping || noteBusy || !!savedInboxId}
                onClick={saveToInbox}>存入收件箱</Button>
              {savedInboxId && <Button size="small" type="link" onClick={() => go?.(`#/inbox/${savedInboxId}`)}>打开原件</Button>}
              <Button size="small" type="text" icon={<TranslationOutlined />}
                disabled={!text.trim() || transBusy || busy || snipping} loading={transBusy}
                onClick={translateText}>
                {transBusy ? '翻译中…' : '翻译'}
              </Button>
              <Button size="small" type="text" icon={<CopyOutlined />}
                disabled={!text} onClick={() => copyText(text)}>
                复制
              </Button>
              <Button size="small" type="text" icon={<ReloadOutlined />}
                disabled={!img || busy || snipping} onClick={recognizeAgain}>
                重新识别
              </Button>
            </Space>
          </div>
          <textarea
            className="ocr-textarea"
            value={text}
            readOnly={busy || snipping}
            onChange={(e) => { setText(e.target.value); invalidateTranslation(); setSavedNote(null); }}
            placeholder="识别出的文字会出现在这里，可编辑后复制"
            spellCheck={false}
          />
          {trans && (
            <div className="ocr-trans">
              <div className="ocr-trans-head">
                <span><TranslationOutlined /> 译文</span>
                <Button size="small" type="text" icon={<CopyOutlined />}
                  onClick={() => copyText(trans, '已复制译文')}>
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
    </div>
  );
}
