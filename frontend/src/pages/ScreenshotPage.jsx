import React, { useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Space, Spin, Tooltip } from 'antd';
import {
  AimOutlined, CameraOutlined, CopyOutlined, PushpinOutlined, ReloadOutlined, ScissorOutlined,
} from '@ant-design/icons';
import { api } from '../api.js';
import '../styles/screenshot.css';

/** 工具箱 · 截图 OCR：截屏/选图 → 识别文字 → 复制；可把截图钉到桌面置顶 */
export default function ScreenshotPage() {
  const { message } = AntApp.useApp();
  const [img, setImg] = useState('');           // data URL
  const [text, setText] = useState('');
  const [engine, setEngine] = useState('');
  const [busy, setBusy] = useState(false);
  const [pinBusy, setPinBusy] = useState(false);
  const [ocrErr, setOcrErr] = useState('');
  const fileRef = useRef(null);

  const freeSnip = async () => {
    try {
      await api('POST', '/api/ocr/snip', {});
      message.info('请在屏幕上拖拽框选；松手后可选择钉到桌面');
    } catch (e) {
      message.error(e.message || '无法启动截图');
    }
  };

  const capture = async () => {
    setBusy(true);
    setOcrErr('');
    try {
      const r = await api('POST', '/api/ocr/capture', { ocr: true });
      setImg(`data:image/png;base64,${r.image}`);
      setText(r.text || '');
      setEngine(r.engine || '');
      if (r.ocr_error) setOcrErr(r.ocr_error);
      if (r.text) message.success('已识别文字');
      else if (r.ocr_error) message.warning(r.ocr_error);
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
    setOcrErr('');
    try {
      const buf = await f.arrayBuffer();
      const b64 = btoa(String.fromCharCode(...new Uint8Array(buf)));
      const r = await api('POST', '/api/ocr/image', { image: b64 });
      setImg(`data:image/png;base64,${b64}`);
      setText(r.text || '');
      setEngine(r.engine || '');
      if (r.text) message.success('已识别文字');
    } catch (err) {
      message.error(err.message || '识别失败');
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
      const b64 = img.split(',')[1] || '';
      await api('POST', '/api/ocr/pin', { image: b64, title: '截图钉住' });
      message.success('已钉到桌面（双击图可关闭）');
    } catch (e) {
      message.error(e.message || '钉图失败');
    } finally {
      setPinBusy(false);
    }
  };

  useEffect(() => {
    api('GET', '/api/ocr/status').then((d) => {
      if (!d.available) message.warning('未检测到 OCR 引擎，可安装 winocr 或 Tesseract');
    }).catch(() => {});
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, []);

  return (
    <div className="page ocr-screen">
      <div className="ocr-top">
        <div>
          <h3 className="ocr-title">截图 OCR</h3>
          <div className="ocr-sub">
            截屏或选图识别文字 · 可钉到桌面置顶
            {engine ? ` · 引擎 ${engine}` : ''}
          </div>
        </div>
        <Space wrap>
          <Button type="primary" icon={<AimOutlined />} onClick={freeSnip}>
            自由截图（框选）
          </Button>
          <Button icon={<CameraOutlined />} loading={busy} onClick={capture}>
            截取全屏
          </Button>
          <Button icon={<ScissorOutlined />} onClick={() => fileRef.current?.click()}>
            选择图片
          </Button>
          <Tooltip title="把当前截图钉在桌面最顶层，双击关闭">
            <Button icon={<PushpinOutlined />} loading={pinBusy} disabled={!img} onClick={pinToDesktop}>
              钉到桌面
            </Button>
          </Tooltip>
          <Button icon={<CopyOutlined />} disabled={!text} onClick={copyText}>
            复制文字
          </Button>
          <input ref={fileRef} type="file" accept="image/*" hidden onChange={onFile} />
        </Space>
      </div>

      <div className="ocr-body">
        <div className="ocr-preview card">
          {img ? (
            <img src={img} alt="截图预览" />
          ) : (
            <div className="ocr-empty">
              <CameraOutlined />
              <p>点击「截取屏幕」或「选择图片」</p>
            </div>
          )}
          {busy && <div className="ocr-loading"><Spin /> 识别中…</div>}
        </div>
        <div className="ocr-text card">
          <div className="ocr-text-head">
            <span>识别结果</span>
            <Button size="small" type="text" icon={<ReloadOutlined />}
              disabled={!img || busy}
              onClick={() => {
                if (!img) return;
                const b64 = img.split(',')[1] || '';
                setBusy(true);
                api('POST', '/api/ocr/image', { image: b64 })
                  .then((r) => { setText(r.text || ''); setEngine(r.engine || ''); })
                  .catch((e) => message.error(e.message))
                  .finally(() => setBusy(false));
              }}>
              重新识别
            </Button>
          </div>
          <textarea
            className="ocr-textarea"
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="识别出的文字会出现在这里，可编辑后复制"
            spellCheck={false}
          />
          {ocrErr && <div className="ocr-err">{ocrErr}</div>}
        </div>
      </div>
    </div>
  );
}
