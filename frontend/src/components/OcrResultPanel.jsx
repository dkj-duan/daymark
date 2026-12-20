import React, { useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Input } from 'antd';
import { CopyOutlined, FileTextOutlined, ScanOutlined, TranslationOutlined } from '@ant-design/icons';

/* 识别结果窗（pywebview 无边框小窗加载，入口 ocr-panel.html，desktop_ocr_panel
   摆位）。识别文字经 window.pywebview.api.get_result() 取——不塞 URL，识别
   文字可能很长；「复制全部」走 js_api.copy_text → 后端剪贴板（WebView2 的
   clipboard API 权限不可控）；「关闭」/Esc 走 js_api.close()。
   按钮语义（AGENTS.md）：主操作「复制全部」primary 实心、轻操作「关闭」text
   幽灵按钮——与 Tk 兜底面板同款布局。pywebview 不可用时该入口根本不会被打开
   （ocr_tools 自动回退 Tk 面板）；浏览器直开仅供调试（URL ?text= 传文字）。 */

const bridge = () => window.pywebview?.api || null;

/* pywebview 的桥是「对象先出现、方法后挂上」的，而且方法在未就绪时返回的 Promise
   可能永不 settle。旧写法只试一次、失败就静默降级读 URL 参数，而生产路径压根不把
   文字塞进 URL → 第一次识字看到的是「未识别到文字」，第二次桥热了才正常
   （2026-10 真实反馈）。所以这里等桥真的能用，单次调用还配超时防挂死。 */
const BRIDGE_WAIT_MS = 4000;
const BRIDGE_RETRY_MS = 200;
const CALL_TIMEOUT_MS = 1500;

// 后端 get_result() 固定回 {text, err}，两个都是字符串——形状不对就是桥还没通
const isResult = (r) => !!r && typeof r === 'object'
  && typeof r.text === 'string' && typeof r.err === 'string';

const sleep = (ms) => new Promise((res) => { window.setTimeout(res, ms); });

function callWithTimeout(fn, ms) {
  return Promise.race([
    Promise.resolve().then(fn),
    new Promise((_, reject) => {
      window.setTimeout(() => reject(new Error('bridge-timeout')), ms);
    }),
  ]);
}

async function fetchResult() {
  const deadline = Date.now() + BRIDGE_WAIT_MS;
  let sawBridge = false;
  for (;;) {
    const a = bridge();
    if (a) {
      sawBridge = true;
      if (a.get_result) {
        try {
          const r = await callWithTimeout(() => a.get_result(), CALL_TIMEOUT_MS);
          if (isResult(r)) return { text: r.text, err: r.err, hasImage: !!r.has_image };
        } catch { /* 桥还没热：下一轮再试 */ }
      }
    }
    if (Date.now() >= deadline) break;
    await sleep(BRIDGE_RETRY_MS);
  }
  // 没有桥＝浏览器直开（仅供调试），按 URL 取字；有桥却没读到结果要如实报错，
  // 绝不能报成「未识别到文字」——那会把「没拿到结果」伪装成「图上本来没字」。
  if (!sawBridge) {
    return {
      text: new URLSearchParams(window.location.search).get('text') || '',
      err: '',
    };
  }
  return { text: '', err: '结果窗未取到识别文字，请重新点一次识字' };
}

export default function OcrResultPanel() {
  const { message } = AntApp.useApp();
  const [value, setValue] = useState('');
  const [edited, setEdited] = useState(false);  // 手动改过就不再标「自动断句」
  const [dim, setDim] = useState(false);   // 空态/失败态占位文字（次级文字色）
  const [trans, setTrans] = useState('');  // 译文（空 = 未翻译/已收起）
  const translationId = useRef(0);
  const [transBusy, setTransBusy] = useState(false);
  const [hasImage, setHasImage] = useState(false);
  const [noteBusy, setNoteBusy] = useState(false);
  const [noteSaved, setNoteSaved] = useState(false);
  const [inboxSaved, setInboxSaved] = useState(false);

  const close = () => {
    const a = bridge();
    if (a?.close) a.close();
    else window.close();
  };

  const copyAll = async () => {
    const a = bridge();
    const text = (value || '').trim();
    try {
      if (a?.copy_text) await a.copy_text(text);
      else await navigator.clipboard.writeText(text);
      message.success('识别文字已复制');
    } catch {
      message.error('复制失败，可在文本区 Ctrl+A / Ctrl+C 手动复制');
    }
  };

  const copyTrans = async () => {
    const a = bridge();
    try {
      if (a?.copy_text) await a.copy_text(trans);
      else await navigator.clipboard.writeText(trans);
      message.success('译文已复制');
    } catch {
      message.error('复制失败，请手动选中译文');
    }
  };

  const saveNote = async () => {
    const a = bridge();
    if (!hasImage || noteBusy || noteSaved) return;
    if (!a?.save_note) { message.error('笔记保存功能尚未就绪，请稍后重试'); return; }
    setNoteBusy(true);
    try {
      const result = await a.save_note(dim ? '' : value);
      if (!result?.ok) throw new Error(result?.error || '保存失败');
      setNoteSaved(true);
      message.success('截图和文字已存入笔记');
    } catch (e) { message.error(`保存笔记失败：${e.message || e}`); }
    finally { setNoteBusy(false); }
  };

  const saveInbox = async () => {
    if (!hasImage || noteBusy || inboxSaved) return;
    const a = bridge();
    if (!a?.save_inbox) { message.error('收件箱保存功能尚未就绪'); return; }
    setNoteBusy(true);
    try {
      const reply = await a.save_inbox(dim ? '' : value);
      if (!reply?.ok) throw new Error(reply?.error || '保存失败');
      setInboxSaved(true);
      message.success('截图和文字已存入收件箱');
    } catch (error) { message.error(error.message); }
    finally { setNoteBusy(false); }
  };

  const doTranslate = async () => {
    const src = (value || '').trim();
    if (!src || transBusy) return;
    const id = ++translationId.current;
    setTransBusy(true);
    try {
      const a = bridge();
      if (a?.translate) {
        // 翻译走后端注入的 AI（js_api）：本窗是独立无边框小窗，访问密码的
        // 会话 token 不在它手里，fetch /api 会被密码闸拦下
        const r = await a.translate(src);
        if (r?.err) throw new Error(r.err);
        if (translationId.current === id) setTrans(r?.translation || '');
      } else {
        const resp = await fetch('/api/ocr/translate', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ text: src }),
        });
        const d = await resp.json().catch(() => ({}));
        if (!resp.ok || !d.translation) throw new Error(d.error || d.message || '翻译失败');
        if (translationId.current === id) setTrans(d.translation);
      }
    } catch (e) {
      if (translationId.current === id) message.error(String(e?.message || e).replace(/^Error:\s*/, '') || '翻译失败');
    } finally {
      setTransBusy(false);
    }
  };

  // 取识别结果：fetchResult 自己会等桥就绪（含超时重试），这里不再靠
  // pywebviewready 补一次——事件早于/晚于挂载都能被轮询兜住
  useEffect(() => {
    let alive = true;
    const load = async () => {
      const r = await fetchResult();
      if (!alive) return;
      setValue(r.text || (r.err ? `[识别失败] ${r.err}` : '未识别到文字'));
      setDim(!r.text);
      setHasImage(!!r.hasImage);
      if (r.text && r.err) message.warning(r.err);
    };
    load();
    return () => { alive = false; };
  }, []);

  useEffect(() => {
    const onKey = e => {
      if (e.defaultPrevented || e.isComposing || e.keyCode === 229 || e.repeat) return;
      if (e.key === 'Escape') {
        if (trans) setTrans('');
        else close();
      } else if (e.ctrlKey && e.key === 'Enter' && !dim && value.trim()) {
        e.preventDefault();
        copyAll();
      }
    };
    document.addEventListener('keydown', onKey);
    return () => document.removeEventListener('keydown', onKey);
  });

  const charCount = (value || '').replace(/\s+/g, '').length;

  return (
    <div className="ocrp">
      <div className="ocrp-head">
        <span className="ocrp-ico"><ScanOutlined /></span>
        <span className="ocrp-title">识别文字</span>
        {!dim && !edited && value.trim() ? (
          <span className="ocrp-badge" title="OCR 换行已自动合并并按句断行">
            自动断句
          </span>
        ) : null}
        <span className="ocrp-spacer" />
        <Button size="small" icon={<TranslationOutlined />} loading={transBusy}
          disabled={!value.trim() || dim} onClick={doTranslate}>
          {transBusy ? '翻译中…' : '翻译'}
        </Button>
        <Button type="primary" title="复制全部 · Ctrl+Enter" onClick={copyAll}
          disabled={dim || !value.trim()}>复制全部</Button>
        <Button type="text" size="small" onClick={close}>关闭</Button>
      </div>
      <div className="ocrp-sep" />
      <div className={`ocrp-body${trans ? ' split' : ''}`}>
        <Input.TextArea
          className={`ocrp-ta${dim ? ' dim' : ''}`}
          variant="borderless"
          value={value}
          readOnly={noteBusy}
          aria-label="识别文字"
          onChange={e => {
            translationId.current++;
            setTrans('');
            setValue(e.target.value);
            setEdited(true);
            setDim(false);
            setNoteSaved(false);
            setInboxSaved(false);
          }}
          autoFocus
        />
        {trans && (
          <div className="ocrp-trans">
            <div className="ocrp-trans-head">
              <TranslationOutlined />
              <span>译文</span>
              <span className="ocrp-spacer" />
              <Button type="text" size="small" icon={<CopyOutlined />}
                onClick={copyTrans}>
                复制译文
              </Button>
              <Button type="text" size="small" onClick={() => setTrans('')}>收起</Button>
            </div>
            <div className="ocrp-trans-body">{trans}</div>
          </div>
        )}
      </div>
      <div className="ocrp-sep" />
      <div className="ocrp-foot">
        <span>Ctrl+Enter 复制全部</span>
        <span className="ocrp-foot-spacer" />
        {!dim && charCount ? <span>{charCount} 字</span> : null}
        <Button size="small" disabled={!hasImage || noteBusy || inboxSaved} onClick={saveInbox}>
          {inboxSaved ? '已存收件箱' : '存收件箱'}
        </Button>
        <Button size="small" icon={<FileTextOutlined />} loading={noteBusy}
          disabled={!hasImage || noteSaved} onClick={saveNote}>
          {noteSaved ? '已存笔记' : '截图存笔记'}
        </Button>
      </div>
    </div>
  );
}
