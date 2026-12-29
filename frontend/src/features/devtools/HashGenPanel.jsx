import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { App as AntApp, Button, Input, InputNumber, Select, Slider, Switch, Tag } from 'antd';
import {
  BgColorsOutlined, CheckCircleOutlined, CloseCircleOutlined, CopyOutlined,
  InboxOutlined, KeyOutlined, ReloadOutlined, SafetyOutlined,
} from '@ant-design/icons';
import {
  computeHashes, contrastRatio, formatBytesCompact,
  generateSecretKey, generateUlid, generateUuidV4,
  hexToRgb, hslToRgb, rgbToHex, rgbToHsl,
} from './devUtils.js';

const SUB_TABS = [
  { key: 'hash', label: '哈希 / 文件校验 / HMAC', icon: <SafetyOutlined /> },
  { key: 'gen', label: 'UUID / ULID / 随机密钥', icon: <KeyOutlined /> },
  { key: 'color', label: 'HEX / RGB / HSL 色值', icon: <BgColorsOutlined /> },
];

const SWATCHES = [
  '#2563EB', '#0EA5E9', '#10B981', '#F59E0B', '#EF4444',
  '#8B5CF6', '#EC4899', '#14B8A6', '#1E293B', '#64748B',
];

function HashSubPanel() {
  const { message } = AntApp.useApp();
  const [sourceType, setSourceType] = useState('text');
  const [text, setText] = useState('daymark-local-first');
  const [fileInfo, setFileInfo] = useState(null);
  const [fileBytes, setFileBytes] = useState(null);
  const [hmacKey, setHmacKey] = useState('');
  const [upper, setUpper] = useState(false);
  const [verifyHash, setVerifyHash] = useState('');
  const [hashes, setHashes] = useState({});
  const [computing, setComputing] = useState(false);
  const [dragging, setDragging] = useState(false);
  const fileInputRef = useRef(null);

  useEffect(() => {
    let alive = true;
    const run = async () => {
      setComputing(true);
      try {
        const input = sourceType === 'file' ? (fileBytes || new Uint8Array(0)) : text;
        const res = await computeHashes(input, hmacKey);
        if (alive) setHashes(res);
      } finally {
        if (alive) setComputing(false);
      }
    };
    run();
    return () => { alive = false; };
  }, [sourceType, text, fileBytes, hmacKey]);

  const handleFile = useCallback((file) => {
    if (!file) return;
    if (file.size > 128 * 1024 * 1024) {
      message.warning('文件超过 128 MB，浏览器内存计算可能卡顿');
    }
    setFileInfo({ name: file.name, size: file.size });
    setSourceType('file');
    file.arrayBuffer().then((buf) => {
      setFileBytes(new Uint8Array(buf));
    }).catch((err) => {
      message.error(`读取文件失败：${err.message}`);
    });
  }, [message]);

  const verifyMatch = useMemo(() => {
    const target = verifyHash.trim().toLowerCase();
    if (!target) return null;
    const hit = Object.entries(hashes).find(([, val]) => val && val.toLowerCase() === target);
    return hit ? { ok: true, algo: hit[0] } : { ok: false };
  }, [verifyHash, hashes]);

  const copyVal = (label, val) => {
    const out = upper ? val.toUpperCase() : val;
    navigator.clipboard.writeText(out).then(
      () => message.success(`已复制 ${label}`),
      () => message.error('复制失败'),
    );
  };

  return (
    <div className="dt-split-hash">
      <section className="dt-pane">
        <div className="dt-pane-head">
          <div className="dt-mini-seg">
            <button
              type="button"
              className={sourceType === 'text' ? 'is-active' : ''}
              onClick={() => setSourceType('text')}
            >
              文本输入
            </button>
            <button
              type="button"
              className={sourceType === 'file' ? 'is-active' : ''}
              onClick={() => setSourceType('file')}
            >
              文件拖入校验
            </button>
          </div>
          <label className="dt-opt-switch">
            <Switch size="small" checked={upper} onChange={setUpper} />
            <span>大写十六进制</span>
          </label>
        </div>

        {sourceType === 'text' ? (
          <textarea
            className="dt-textarea dt-mono dt-textarea-md"
            value={text}
            onChange={(e) => setText(e.target.value)}
            placeholder="输入任意文本，右侧实时计算 MD5 / SHA-1 / SHA-256 / SHA-512…"
            spellCheck={false}
          />
        ) : (
          <div
            className={`dt-dropzone${dragging ? ' is-drag' : ''}`}
            onDragOver={(e) => { e.preventDefault(); setDragging(true); }}
            onDragLeave={() => setDragging(false)}
            onDrop={(e) => {
              e.preventDefault();
              setDragging(false);
              handleFile(e.dataTransfer?.files?.[0]);
            }}
            onClick={() => fileInputRef.current?.click()}
            role="button"
            tabIndex={0}
            onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') fileInputRef.current?.click(); }}
          >
            <input
              ref={fileInputRef}
              type="file"
              hidden
              onChange={(e) => handleFile(e.target.files?.[0])}
            />
            <InboxOutlined className="dt-drop-ico" />
            {fileInfo ? (
              <>
                <div className="dt-drop-title">{fileInfo.name}</div>
                <div className="dt-drop-sub">{formatBytesCompact(fileInfo.size)} · 点击或拖入替换文件</div>
              </>
            ) : (
              <>
                <div className="dt-drop-title">将文件拖到此处，或点击选择本地文件</div>
                <div className="dt-drop-sub">全程本机 WebCrypto 计算，不上传任何字节</div>
              </>
            )}
          </div>
        )}

        <div className="dt-field-block">
          <label className="dt-field-label">HMAC 密钥（可选，填写后同步输出 HMAC-SHA1 / 256 / 512）</label>
          <Input
            size="small"
            value={hmacKey}
            onChange={(e) => setHmacKey(e.target.value)}
            placeholder="留空仅算标准摘要；填入 Secret 后计算 HMAC 签名"
            allowClear
          />
        </div>

        <div className="dt-field-block">
          <label className="dt-field-label">摘要校验比对（粘贴官方 MD5 / SHA-256 自动核验）</label>
          <Input
            size="small"
            value={verifyHash}
            onChange={(e) => setVerifyHash(e.target.value)}
            placeholder="粘贴预期哈希值，不区分大小写…"
            allowClear
          />
          {verifyMatch && (
            <div className={`dt-verify-line ${verifyMatch.ok ? 'is-ok' : 'is-err'}`}>
              {verifyMatch.ok
                ? <><CheckCircleOutlined /> 校验通过 · 与 <strong>{verifyMatch.algo}</strong> 完全一致</>
                : <><CloseCircleOutlined /> 未匹配到当前任何摘要结果</>}
            </div>
          )}
        </div>
      </section>

      <section className="dt-pane">
        <div className="dt-pane-head">
          <div className="dt-pane-title">
            <span>实时哈希结果</span>
            {computing && <span className="dt-meta">计算中…</span>}
          </div>
          <span className="dt-meta">点击单行即可复制</span>
        </div>
        <div className="dt-hash-list">
          {Object.entries(hashes).map(([algo, val]) => {
            if (!val) return null;
            const shown = upper ? val.toUpperCase() : val;
            const isMatched = verifyMatch?.ok && verifyMatch.algo === algo;
            return (
              <div
                key={algo}
                className={`dt-hash-row${isMatched ? ' is-matched' : ''}`}
                onClick={() => copyVal(algo, val)}
                role="button"
                tabIndex={0}
                onKeyDown={(e) => { if (e.key === 'Enter') copyVal(algo, val); }}
              >
                <div className="dt-hash-head">
                  <span className="dt-hash-algo">{algo}</span>
                  <span className="dt-meta">{val.length * 4} bit · {val.length} hex</span>
                  <CopyOutlined className="dt-hash-copy" />
                </div>
                <code className="dt-hash-val">{shown}</code>
              </div>
            );
          })}
        </div>
      </section>
    </div>
  );
}

function GeneratorSubPanel() {
  const { message } = AntApp.useApp();
  const [kind, setKind] = useState('uuid');
  const [count, setCount] = useState(6);
  const [hyphens, setHyphens] = useState(true);
  const [upper, setUpper] = useState(false);
  const [keyLen, setKeyLen] = useState(32);
  const [keyFormat, setKeyFormat] = useState('base64url');
  const [seed, setSeed] = useState(0);

  const items = useMemo(() => {
    const n = Math.max(1, Math.min(50, Number(count) || 6));
    return Array.from({ length: n }, () => {
      if (kind === 'uuid') return generateUuidV4({ hyphens, upper });
      if (kind === 'ulid') {
        const u = generateUlid();
        return upper ? u.toUpperCase() : u.toLowerCase();
      }
      return generateSecretKey(keyLen, keyFormat);
    });
  }, [kind, count, hyphens, upper, keyLen, keyFormat, seed]);

  const copyAll = () => {
    navigator.clipboard.writeText(items.join('\n')).then(
      () => message.success(`已复制全部 ${items.length} 条`),
      () => message.error('复制失败'),
    );
  };

  return (
    <div className="dt-gen-wrap">
      <div className="dt-toolbar">
        <div className="dt-pills">
          {[
            { key: 'uuid', label: 'UUID v4' },
            { key: 'ulid', label: 'ULID（按时间有序）' },
            { key: 'secret', label: '随机密钥 / Token' },
          ].map((t) => (
            <button
              key={t.key}
              type="button"
              className={`dt-pill${kind === t.key ? ' is-active' : ''}`}
              onClick={() => setKind(t.key)}
            >
              {t.label}
            </button>
          ))}
        </div>

        <div className="dt-toolbar-r">
          <span className="dt-meta">数量</span>
          <InputNumber size="small" min={1} max={50} value={count} onChange={(v) => setCount(v || 1)} style={{ width: 64 }} />

          {kind === 'uuid' && (
            <label className="dt-opt-switch">
              <Switch size="small" checked={hyphens} onChange={setHyphens} />
              <span>含连字符</span>
            </label>
          )}
          {(kind === 'uuid' || kind === 'ulid') && (
            <label className="dt-opt-switch">
              <Switch size="small" checked={upper} onChange={setUpper} />
              <span>大写</span>
            </label>
          )}
          {kind === 'secret' && (
            <>
              <span className="dt-meta">长度</span>
              <InputNumber size="small" min={8} max={128} value={keyLen} onChange={(v) => setKeyLen(v || 32)} style={{ width: 68 }} />
              <Select
                size="small"
                value={keyFormat}
                onChange={setKeyFormat}
                style={{ width: 132 }}
                options={[
                  { value: 'base64url', label: 'Base64URL' },
                  { value: 'hex', label: 'Hex 十六进制' },
                  { value: 'alnum', label: '字母 + 数字' },
                  { value: 'strong', label: '高强度含符号' },
                ]}
              />
            </>
          )}
          <Button size="small" type="primary" icon={<ReloadOutlined />} onClick={() => setSeed((s) => s + 1)}>
            重新生成
          </Button>
          <Button size="small" icon={<CopyOutlined />} onClick={copyAll}>
            复制全部
          </Button>
        </div>
      </div>

      <section className="dt-pane">
        <div className="dt-pane-head">
          <div className="dt-pane-title"><span>生成结果（使用 Web Crypto CSPRNG）</span></div>
          <span className="dt-meta">点击任意条目立即复制</span>
        </div>
        <div className="dt-gen-list">
          {items.map((val, idx) => (
            <button
              key={`${idx}-${val}`}
              type="button"
              className="dt-gen-item"
              onClick={() => {
                navigator.clipboard.writeText(val);
                message.success('已复制');
              }}
            >
              <span className="dt-run-no">{String(idx + 1).padStart(2, '0')}</span>
              <code className="dt-gen-val">{val}</code>
              <CopyOutlined className="dt-hash-copy" />
            </button>
          ))}
        </div>
      </section>
    </div>
  );
}

function ColorSubPanel() {
  const { message } = AntApp.useApp();
  const [rgb, setRgb] = useState({ r: 37, g: 99, b: 235 });
  const [alpha, setAlpha] = useState(1);
  const [hexInput, setHexInput] = useState('#2563EB');

  const hex = useMemo(() => rgbToHex(rgb.r, rgb.g, rgb.b), [rgb]);
  const hsl = useMemo(() => rgbToHsl(rgb.r, rgb.g, rgb.b), [rgb]);

  const applyHex = (val) => {
    setHexInput(val);
    const parsed = hexToRgb(val);
    if (parsed) {
      setRgb({ r: parsed.r, g: parsed.g, b: parsed.b });
      if (parsed.a !== 1) setAlpha(parsed.a);
    }
  };

  const applyRgb = (patch) => {
    const next = { ...rgb, ...patch };
    setRgb(next);
    setHexInput(rgbToHex(next.r, next.g, next.b));
  };

  const applyHsl = (patch) => {
    const nextHsl = { ...hsl, ...patch };
    const nextRgb = hslToRgb(nextHsl.h, nextHsl.s, nextHsl.l);
    setRgb(nextRgb);
    setHexInput(rgbToHex(nextRgb.r, nextRgb.g, nextRgb.b));
  };

  const hexAlpha = alpha < 1
    ? `${hex}${Math.round(alpha * 255).toString(16).padStart(2, '0').toUpperCase()}`
    : hex;
  const rgbCss = alpha < 1
    ? `rgba(${rgb.r}, ${rgb.g}, ${rgb.b}, ${alpha})`
    : `rgb(${rgb.r}, ${rgb.g}, ${rgb.b})`;
  const hslCss = alpha < 1
    ? `hsla(${hsl.h}, ${hsl.s}%, ${hsl.l}%, ${alpha})`
    : `hsl(${hsl.h}, ${hsl.s}%, ${hsl.l}%)`;

  const ratioOnWhite = contrastRatio(rgb, { r: 255, g: 255, b: 255 });
  const ratioOnDark = contrastRatio(rgb, { r: 20, g: 24, b: 31 });

  const copyCss = (val) => {
    navigator.clipboard.writeText(val).then(
      () => message.success(`已复制 ${val}`),
      () => message.error('复制失败'),
    );
  };

  return (
    <div className="dt-split-color">
      <section className="dt-pane">
        <div className="dt-pane-head">
          <div className="dt-pane-title"><span>取色与调色</span></div>
          <span className="dt-meta">任改一项实时同步</span>
        </div>

        <div className="dt-color-top">
          <label className="dt-color-swatch-picker" style={{ background: rgbCss }}>
            <input
              type="color"
              value={hex}
              onChange={(e) => applyHex(e.target.value)}
              aria-label="选择颜色"
            />
          </label>
          <div className="dt-color-inputs">
            <div className="dt-color-row">
              <span className="dt-color-tag">HEX</span>
              <Input
                size="small"
                className="dt-mono"
                value={hexInput}
                onChange={(e) => applyHex(e.target.value)}
              />
            </div>
            <div className="dt-color-row">
              <span className="dt-color-tag">RGB</span>
              <InputNumber size="small" min={0} max={255} value={rgb.r} onChange={(v) => applyRgb({ r: v ?? 0 })} />
              <InputNumber size="small" min={0} max={255} value={rgb.g} onChange={(v) => applyRgb({ g: v ?? 0 })} />
              <InputNumber size="small" min={0} max={255} value={rgb.b} onChange={(v) => applyRgb({ b: v ?? 0 })} />
            </div>
            <div className="dt-color-row">
              <span className="dt-color-tag">HSL</span>
              <InputNumber size="small" min={0} max={360} value={hsl.h} onChange={(v) => applyHsl({ h: v ?? 0 })} suffix="°" />
              <InputNumber size="small" min={0} max={100} value={hsl.s} onChange={(v) => applyHsl({ s: v ?? 0 })} suffix="%" />
              <InputNumber size="small" min={0} max={100} value={hsl.l} onChange={(v) => applyHsl({ l: v ?? 0 })} suffix="%" />
            </div>
            <div className="dt-color-row">
              <span className="dt-color-tag">Alpha</span>
              <Slider
                min={0}
                max={1}
                step={0.01}
                value={alpha}
                onChange={setAlpha}
                style={{ flex: 1, margin: '0 6px' }}
              />
              <span className="dt-meta dt-mono">{Math.round(alpha * 100)}%</span>
            </div>
          </div>
        </div>

        <div className="dt-swatch-bar">
          {SWATCHES.map((c) => (
            <button
              key={c}
              type="button"
              className={`dt-swatch-dot${hex === c ? ' is-active' : ''}`}
              style={{ background: c }}
              title={c}
              onClick={() => applyHex(c)}
            />
          ))}
        </div>
      </section>

      <section className="dt-pane">
        <div className="dt-pane-head">
          <div className="dt-pane-title"><span>CSS 色值与 WCAG 对比度</span></div>
        </div>

        <div className="dt-hash-list">
          {[
            { label: 'HEX', val: hexAlpha },
            { label: 'RGB / RGBA', val: rgbCss },
            { label: 'HSL / HSLA', val: hslCss },
            { label: 'CSS 变量写法', val: `--accent: ${hexAlpha};` },
          ].map((item) => (
            <div
              key={item.label}
              className="dt-hash-row"
              onClick={() => copyCss(item.val)}
              role="button"
              tabIndex={0}
              onKeyDown={(e) => { if (e.key === 'Enter') copyCss(item.val); }}
            >
              <div className="dt-hash-head">
                <span className="dt-hash-algo">{item.label}</span>
                <CopyOutlined className="dt-hash-copy" />
              </div>
              <code className="dt-hash-val">{item.val}</code>
            </div>
          ))}
        </div>

        <div className="dt-contrast-grid">
          <div className="dt-contrast-box is-light">
            <span style={{ color: rgbCss, fontWeight: 700, fontSize: 15 }}>浅色背景文字预览 Aa</span>
            <div className="dt-contrast-meta">
              <span>对比度 {ratioOnWhite}:1</span>
              <Tag color={ratioOnWhite >= 4.5 ? 'green' : ratioOnWhite >= 3 ? 'gold' : 'red'}>
                {ratioOnWhite >= 7 ? 'AAA' : ratioOnWhite >= 4.5 ? 'AA' : ratioOnWhite >= 3 ? 'AA 大字' : '偏低'}
              </Tag>
            </div>
          </div>
          <div className="dt-contrast-box is-dark">
            <span style={{ color: rgbCss, fontWeight: 700, fontSize: 15 }}>深色背景文字预览 Aa</span>
            <div className="dt-contrast-meta">
              <span>对比度 {ratioOnDark}:1</span>
              <Tag color={ratioOnDark >= 4.5 ? 'green' : ratioOnDark >= 3 ? 'gold' : 'red'}>
                {ratioOnDark >= 7 ? 'AAA' : ratioOnDark >= 4.5 ? 'AA' : ratioOnDark >= 3 ? 'AA 大字' : '偏低'}
              </Tag>
            </div>
          </div>
        </div>
      </section>
    </div>
  );
}

export default function HashGenPanel() {
  const [sub, setSub] = useState('hash');
  return (
    <div className="dt-panel">
      <div className="dt-subtabs" role="tablist" aria-label="哈希与生成器分组">
        {SUB_TABS.map((t) => (
          <button
            key={t.key}
            type="button"
            role="tab"
            aria-selected={sub === t.key}
            className={`dt-subtab${sub === t.key ? ' is-active' : ''}`}
            onClick={() => setSub(t.key)}
          >
            {t.icon}
            <span>{t.label}</span>
          </button>
        ))}
      </div>
      {sub === 'hash' && <HashSubPanel />}
      {sub === 'gen' && <GeneratorSubPanel />}
      {sub === 'color' && <ColorSubPanel />}
    </div>
  );
}
