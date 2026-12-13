import React, { useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Popconfirm, Space, Spin, Tag, Tooltip } from 'antd';
import {
  AimOutlined, CameraOutlined, CloseCircleOutlined, CopyOutlined, FileImageOutlined,
  FileTextOutlined, PushpinOutlined, ReloadOutlined, ScissorOutlined, TranslationOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import PageHead from '../components/PageHead.jsx';
import AiModelControl from '../components/AiModelControl.jsx';
import { ocrNotePayload } from '../features/notes/ocrNote.js';
import '../styles/screenshot.css';

/** 工具箱 · 截图 OCR：微信式框选 → 识别文字 → 复制；可把截图钉到桌面置顶。 */

/* 引擎状态模块级缓存：状态接口要现场 import 引擎（首次可达秒级），
   二次进入直接渲染上次终态、接口回来再校准——进场不闪「不可用」/安装条 */
let enginesCached = null;

export default function ScreenshotPage({ go }) {
  const { message } = AntApp.useApp();
  const [img, setImg] = useState('');           // data URL
  const [text, setText] = useState('');
  const [engine, setEngine] = useState('');
  const [meta, setMeta] = useState(null);       // { w, h, kb }
  const [busy, setBusy] = useState(false);      // 截全屏 / 选图识别中
  const [snipping, setSnipping] = useState(false);
  const [installing, setInstalling] = useState(false);
  const [pinBusy, setPinBusy] = useState(false);
  /* 本页钉出去的钉图数量：钉图窗是独立 Toplevel，页面不知道用户有没有双击关掉，
     所以只做「这次钉过」的提示与一键清空（关闭回执以接口返回的 closed 为准） */
  const [pinnedCount, setPinnedCount] = useState(0);
  const [ocrErr, setOcrErr] = useState('');
  const [trans, setTrans] = useState('');       // AI 译文（空 = 未翻译）
  const [transBusy, setTransBusy] = useState(false);
  const [noteBusy, setNoteBusy] = useState(false);
  const [savedNote, setSavedNote] = useState(null);
  const [savedInbox, setSavedInbox] = useState(null);
  const savedNoteUid = savedNote?.image === img && savedNote?.text === text ? savedNote.uid : '';
  const savedInboxId = savedInbox?.image === img && savedInbox?.text === text ? savedInbox.id : '';
  // null = 未知（首进且接口未回），[] = 确认无引擎
  const [engines, setEngines] = useState(enginesCached);
  const applyEngines = (list) => { enginesCached = list; setEngines(list); };
  const fileRef = useRef(null);

  const imageRequest = useRef(0);
  const translationRequest = useRef(0);
  const invalidateTranslation = () => {
    translationRequest.current += 1;
    setTransBusy(false);
    setTrans('');
  };
  useEffect(() => () => {
    imageRequest.current += 1;
    translationRequest.current += 1;
  }, []);

  const readSize = (dataUrl, request) => {
    setMeta(null);
    // window.Image：antd 的 Image 组件也叫 Image，直接 new 会撞成 "xx is not a constructor"
    const probe = new window.Image();
    probe.onload = () => request === imageRequest.current && setMeta({
      w: probe.naturalWidth, h: probe.naturalHeight,
      kb: Math.round((dataUrl.length - (dataUrl.indexOf(',') + 1)) * 0.75 / 1024),
    });
    probe.src = dataUrl;
  };

  const applyOcr = (r) => {
    setText(r.text || '');
    setSavedNote(null);
    invalidateTranslation();
    setEngine(r.engine || '');
    setOcrErr(r.ocr_error || '');
    if (r.format_warning) message.warning(r.format_warning);
    else if (r.text) message.success('已识别文字');
    else if (r.ocr_error) message.warning(r.ocr_error);
  };

  const freeSnip = async () => {
    if (busy || snipping) return;
    const request = ++imageRequest.current;
    setSnipping(true);
    try {
      const r = await api('POST', '/api/ocr/snip', {});
      if (request !== imageRequest.current) return;
      if (r.ok && r.image) {
        const url = `data:image/png;base64,${r.image}`;
        setImg(url);
        readSize(url, request);
        applyOcr(r);
      } else if (r.timeout) {
        message.warning('框选超时已退出，请重试');
      }
    } catch (e) {
      message.error(e.message || '无法启动截图');
    } finally {
      if (request === imageRequest.current) setSnipping(false);
    }
  };

  const capture = async () => {
    if (snipping) return;
    const request = ++imageRequest.current;
    setBusy(true);
    try {
      const r = await api('POST', '/api/ocr/capture', { ocr: true });
      if (request !== imageRequest.current) return;
      const url = `data:image/png;base64,${r.image}`;
      setImg(url);
      readSize(url, request);
      applyOcr(r);
    } catch (e) {
      if (request === imageRequest.current) message.error(e.message || '截图失败');
    } finally {
      if (request === imageRequest.current) setBusy(false);
    }
  };

  const recognizeFile = async (f) => {
    if (snipping) return;
    const request = ++imageRequest.current;
    setBusy(true);
    try {
      const bytes = new Uint8Array(await f.arrayBuffer());
      if (request !== imageRequest.current) return;
      // 大文件分段转 binary，避免 fromCharCode 展开爆栈
      let bin = '';
      for (let i = 0; i < bytes.length; i += 8192) {
        bin += String.fromCharCode(...bytes.subarray(i, i + 8192));
      }
      const b64 = btoa(bin);
      const mime = f.type?.startsWith('image/') ? f.type : 'image/png';
      const url = `data:${mime};base64,${b64}`;
      setImg(url);
      setText(''); invalidateTranslation(); setSavedNote(null); setOcrErr(''); setEngine('');
      readSize(url, request);
      const r = await api('POST', '/api/ocr/image', { image: b64 });
      if (request === imageRequest.current) applyOcr(r);
    } catch (err) {
      if (request === imageRequest.current) message.error(err.message || '识别失败');
    } finally {
      if (request === imageRequest.current) setBusy(false);
    }
  };

  const onFile = async (e) => {
    const f = e.target.files?.[0];
    e.target.value = '';
    if (f) await recognizeFile(f);
  };

  const recognizeAgain = async () => {
    if (!img || busy) return;
    if (snipping) return;
    const request = ++imageRequest.current;
    setBusy(true);
    try {
      const r = await api('POST', '/api/ocr/image', { image: img.split(',')[1] || '' });
      if (request === imageRequest.current) applyOcr(r);
    } catch (e) {
      if (request === imageRequest.current) message.error(e.message || '识别失败');
    } finally {
      if (request === imageRequest.current) setBusy(false);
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
      const r = await api('POST', '/api/ocr/pin', { image: img.split(',')[1] || '', title: '截图钉住' });
      setPinnedCount((n) => n + 1);
      message.success(r.clipboard
        ? '已钉到桌面并复制到剪贴板（拖拽边角或滚轮缩放，双击图可关闭，也可在这里一键关闭全部钉图）'
        : '已钉到桌面（剪贴板被占用，图片未复制；拖拽边角或滚轮缩放，双击图可关闭）');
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
      if (r.remaining) message.warning(`已关闭 ${r.closed} 张，还有 ${r.remaining} 张正在关闭，请稍后重试`);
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

  const probed = engines !== null;   // 接口已返回才下发结论
  const engineLabel = engines?.includes('rapidocr') ? '本地模型引擎'
    : engines?.[0] || '不可用';

  /* 主操作按钮组：只在顶栏出现一次（空态热区点击 = 自由框选，不再重复按钮） */
  const snipActions = (size) => (
    <>
      <Button type="primary" size={size} icon={<AimOutlined />}
        disabled={busy} loading={snipping} onClick={freeSnip}>
        自由框选
      </Button>
      <Button size={size} icon={<CameraOutlined />} disabled={snipping} loading={busy} onClick={capture}>
        截取全屏
      </Button>
      <Button size={size} icon={<ScissorOutlined />} disabled={snipping}
        onClick={() => fileRef.current?.click()}>
        选择图片
      </Button>
      <Tooltip title="把当前截图钉在桌面最顶层，拖拽边角或滚轮缩放，双击关闭">
        <Button size={size} icon={<PushpinOutlined />} loading={pinBusy}
          disabled={!img} onClick={pinToDesktop}>
          钉到桌面
        </Button>
      </Tooltip>
      {pinnedCount > 0 && (
        <Tooltip title="一键关闭本次钉到桌面的全部截图（双击单张也能关）">
          <Button size={size} icon={<CloseCircleOutlined />} onClick={closePins}>
            关闭钉图
          </Button>
        </Tooltip>
      )}
    </>
  );

  return (
    <div className="page ocr-screen">
      {/* 顶栏：标题 + 引擎状态 + 主操作 */}
      <PageHead
        icon={<CameraOutlined />}
        title="截图 OCR"
        sub="微信式框选截图 · 标注与取色 · 离线识别文字 · 可钉到桌面置顶"
        stats={probed ? (
          <Tag className="ocr-engine-tag" color={engines.length ? 'blue' : 'red'}>
            {engineLabel}
          </Tag>
        ) : (
          /* 首进未知态：中性占位，不先闪「不可用」再翻蓝 */
          <Tag className="ocr-engine-tag" color="default">检测中…</Tag>
        )}
        acts={<Space wrap size={8}><AiModelControl scene="translate" />{snipActions('middle')}</Space>}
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
                disabled={!text} onClick={copyText}>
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

    </div>
  );
}
