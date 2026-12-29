import React, { useCallback, useState } from 'react';
import { App as AntApp, Button, Switch, Tooltip } from 'antd';
import {
  ClearOutlined, CopyOutlined, FileTextOutlined, SwapOutlined,
} from '@ant-design/icons';
import {
  decodeBase64, decodeHtml, decodeUnicode, decodeUrl,
  encodeBase64, encodeHtml, encodeUnicode, encodeUrl,
  utf8ByteLength,
} from './devUtils.js';

const MODES = [
  { key: 'base64', label: 'Base64', sample: '日迹 Daymark · 本地优先开发工具台' },
  { key: 'url', label: 'URL', sample: 'https://daymark.local/search?q=部署 Nginx & SSL&page=1' },
  { key: 'unicode', label: 'Unicode', sample: '日迹 Daymark 2026 🚀' },
  { key: 'html', label: 'HTML 实体', sample: '<div class="tag">A & B > "OK"</div>' },
];

export default function CodecPanel() {
  const { message } = AntApp.useApp();
  const [mode, setMode] = useState('base64');
  const [plain, setPlain] = useState('');
  const [encoded, setEncoded] = useState('');
  const [direction, setDirection] = useState('encode');
  const [error, setError] = useState('');
  const [urlSafeB64, setUrlSafeB64] = useState(false);
  const [fullUri, setFullUri] = useState(false);
  const [asciiOnly, setAsciiOnly] = useState(true);

  const runEncode = useCallback((text, m, opts) => {
    try {
      let out = '';
      if (m === 'base64') out = encodeBase64(text, opts.urlSafeB64);
      else if (m === 'url') out = encodeUrl(text, opts.fullUri);
      else if (m === 'unicode') out = encodeUnicode(text, opts.asciiOnly);
      else out = encodeHtml(text);
      setEncoded(out);
      setError('');
    } catch (e) {
      setError(`编码失败：${e.message}`);
    }
  }, []);

  const runDecode = useCallback((text, m, opts) => {
    try {
      let out = '';
      if (m === 'base64') out = decodeBase64(text);
      else if (m === 'url') out = decodeUrl(text, opts.fullUri);
      else if (m === 'unicode') out = decodeUnicode(text);
      else out = decodeHtml(text);
      setPlain(out);
      setError('');
    } catch (e) {
      setError(`解码失败：${e.message}`);
    }
  }, []);

  const currentOpts = { urlSafeB64, fullUri, asciiOnly };

  const handleModeChange = (nextMode) => {
    setMode(nextMode);
    setError('');
    if (direction === 'encode') runEncode(plain, nextMode, currentOpts);
    else runDecode(encoded, nextMode, currentOpts);
  };

  const handlePlainChange = (val) => {
    setPlain(val);
    setDirection('encode');
    runEncode(val, mode, currentOpts);
  };

  const handleEncodedChange = (val) => {
    setEncoded(val);
    setDirection('decode');
    runDecode(val, mode, currentOpts);
  };

  const handleSwap = () => {
    const nextPlain = encoded;
    setPlain(nextPlain);
    setDirection('encode');
    runEncode(nextPlain, mode, currentOpts);
  };

  const handleSample = () => {
    const item = MODES.find((m) => m.key === mode) || MODES[0];
    setPlain(item.sample);
    setDirection('encode');
    runEncode(item.sample, mode, currentOpts);
  };

  const copyText = (val, label) => {
    if (!val) return;
    navigator.clipboard.writeText(val).then(
      () => message.success(`已复制${label}`),
      () => message.error('复制失败'),
    );
  };

  return (
    <div className="dt-panel">
      <div className="dt-toolbar">
        <div className="dt-pills" role="tablist" aria-label="编解码格式">
          {MODES.map((m) => (
            <button
              key={m.key}
              type="button"
              role="tab"
              aria-selected={mode === m.key}
              className={`dt-pill${mode === m.key ? ' is-active' : ''}`}
              onClick={() => handleModeChange(m.key)}
            >
              {m.label}
            </button>
          ))}
        </div>

        <div className="dt-toolbar-r">
          {mode === 'base64' && (
            <label className="dt-opt-switch">
              <Switch
                size="small"
                checked={urlSafeB64}
                onChange={(v) => {
                  setUrlSafeB64(v);
                  if (direction === 'encode') runEncode(plain, mode, { ...currentOpts, urlSafeB64: v });
                }}
              />
              <span>URL 安全（Base64URL）</span>
            </label>
          )}
          {mode === 'url' && (
            <label className="dt-opt-switch">
              <Switch
                size="small"
                checked={fullUri}
                onChange={(v) => {
                  setFullUri(v);
                  const o = { ...currentOpts, fullUri: v };
                  if (direction === 'encode') runEncode(plain, mode, o);
                  else runDecode(encoded, mode, o);
                }}
              />
              <span>保留完整链接结构（encodeURI）</span>
            </label>
          )}
          {mode === 'unicode' && (
            <label className="dt-opt-switch">
              <Switch
                size="small"
                checked={asciiOnly}
                onChange={(v) => {
                  setAsciiOnly(v);
                  if (direction === 'encode') runEncode(plain, mode, { ...currentOpts, asciiOnly: v });
                }}
              />
              <span>仅转义非 ASCII</span>
            </label>
          )}
          <Button size="small" icon={<FileTextOutlined />} onClick={handleSample}>填入示例</Button>
          <Button
            size="small"
            icon={<ClearOutlined />}
            onClick={() => { setPlain(''); setEncoded(''); setError(''); }}
          >
            清空
          </Button>
        </div>
      </div>

      {error && <div className="dt-alert is-err">{error}</div>}

      <div className="dt-split-2">
        <section className="dt-pane">
          <div className="dt-pane-head">
            <div className="dt-pane-title">
              <span>原文 / 明文</span>
              {direction === 'encode' && plain && <em className="dt-dir-tag">→ 实时编码</em>}
            </div>
            <div className="dt-pane-acts">
              <span className="dt-meta">{plain.length} 字符 · {utf8ByteLength(plain)} B</span>
              <Tooltip title="复制原文">
                <Button size="small" type="text" icon={<CopyOutlined />} disabled={!plain} onClick={() => copyText(plain, '原文')} />
              </Tooltip>
            </div>
          </div>
          <textarea
            className="dt-textarea"
            value={plain}
            onChange={(e) => handlePlainChange(e.target.value)}
            placeholder="在此输入明文，右侧将实时编码…"
            spellCheck={false}
          />
        </section>

        <div className="dt-split-mid">
          <Tooltip title="把右侧编码结果移到左侧继续编码">
            <Button size="small" shape="circle" icon={<SwapOutlined />} onClick={handleSwap} />
          </Tooltip>
        </div>

        <section className="dt-pane">
          <div className="dt-pane-head">
            <div className="dt-pane-title">
              <span>{MODES.find((m) => m.key === mode)?.label} 编码结果</span>
              {direction === 'decode' && encoded && <em className="dt-dir-tag">← 实时解码</em>}
            </div>
            <div className="dt-pane-acts">
              <span className="dt-meta">{encoded.length} 字符</span>
              <Tooltip title="复制编码结果">
                <Button size="small" type="text" icon={<CopyOutlined />} disabled={!encoded} onClick={() => copyText(encoded, '编码结果')} />
              </Tooltip>
            </div>
          </div>
          <textarea
            className="dt-textarea dt-mono"
            value={encoded}
            onChange={(e) => handleEncodedChange(e.target.value)}
            placeholder="或直接在此粘贴编码文本，左侧将自动实时解码…"
            spellCheck={false}
          />
        </section>
      </div>
    </div>
  );
}
