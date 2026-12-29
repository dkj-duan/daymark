import React, { useEffect, useMemo, useState } from 'react';
import { App as AntApp, Button, Tag } from 'antd';
import {
  CheckCircleOutlined, ClearOutlined, ClockCircleOutlined, CopyOutlined,
  ExclamationCircleOutlined, FileTextOutlined, SafetyCertificateOutlined,
} from '@ant-design/icons';
import {
  buildSampleJwt, formatDurationZh, formatLocalDateTime,
  JWT_CLAIM_LABELS, parseJwtToken,
} from './devUtils.js';

function isLikelyTimestamp(key, val) {
  if (typeof val !== 'number' || !Number.isFinite(val)) return false;
  if (['exp', 'iat', 'nbf', 'auth_time'].includes(key)) return true;
  return val > 1_000_000_000 && val < 4_000_000_000;
}

export default function JwtPanel() {
  const { message } = AntApp.useApp();
  const [raw, setRaw] = useState('');
  const [payloadView, setPayloadView] = useState('table');
  const [nowSec, setNowSec] = useState(() => Math.floor(Date.now() / 1000));

  useEffect(() => {
    const t = window.setInterval(() => setNowSec(Math.floor(Date.now() / 1000)), 1000);
    return () => window.clearInterval(t);
  }, []);

  const parsed = useMemo(() => parseJwtToken(raw), [raw]);

  const statusInfo = useMemo(() => {
    if (!parsed || parsed.empty || parsed.error) return null;
    const { exp, nbf } = parsed.payload || {};
    if (typeof nbf === 'number' && nowSec < nbf) {
      return {
        tone: 'warn',
        icon: <ClockCircleOutlined />,
        text: `尚未生效 · ${formatDurationZh(nbf - nowSec)}后生效`,
      };
    }
    if (typeof exp === 'number') {
      const diff = exp - nowSec;
      if (diff <= 0) {
        return {
          tone: 'err',
          icon: <ExclamationCircleOutlined />,
          text: `已过期 · 超时 ${formatDurationZh(-diff)}`,
        };
      }
      return {
        tone: 'ok',
        icon: <CheckCircleOutlined />,
        text: `有效期内 · 剩余 ${formatDurationZh(diff)}`,
      };
    }
    return {
      tone: 'muted',
      icon: <ClockCircleOutlined />,
      text: '未设置过期时间 (无 exp 字段)',
    };
  }, [parsed, nowSec]);

  const copyJson = (obj, label) => {
    navigator.clipboard.writeText(JSON.stringify(obj, null, 2)).then(
      () => message.success(`已复制 ${label}`),
      () => message.error('复制失败'),
    );
  };

  return (
    <div className="dt-panel">
      <div className="dt-toolbar">
        <div className="dt-jwt-privacy">
          <SafetyCertificateOutlined />
          <span>纯本机离线解析：Token 与载荷不会离开本机，不发起任何网络请求</span>
        </div>
        <div className="dt-toolbar-r">
          <Button size="small" icon={<FileTextOutlined />} onClick={() => setRaw(buildSampleJwt())}>
            载入示例 JWT
          </Button>
          <Button size="small" icon={<ClearOutlined />} onClick={() => setRaw('')}>
            清空
          </Button>
        </div>
      </div>

      <section className="dt-pane dt-pane-compact">
        <div className="dt-pane-head">
          <div className="dt-pane-title">
            <span>JWT Token（支持自动去除 Bearer 前缀）</span>
          </div>
          {parsed?.parts && (
            <div className="dt-jwt-legend">
              <span className="is-h">Header</span>
              <span>.</span>
              <span className="is-p">Payload</span>
              <span>.</span>
              <span className="is-s">Signature ({parsed.signatureBytes} B)</span>
            </div>
          )}
        </div>
        <textarea
          className="dt-textarea dt-mono dt-textarea-sm"
          value={raw}
          onChange={(e) => setRaw(e.target.value)}
          placeholder="在此粘贴 eyJhbGciOi... 或 Bearer eyJhbGciOi..."
          spellCheck={false}
        />
        {parsed?.parts && (
          <div className="dt-jwt-colored" aria-label="JWT 三段着色预览">
            <span className="is-h">{parsed.parts.header}</span>
            <span className="is-dot">.</span>
            <span className="is-p">{parsed.parts.payload}</span>
            <span className="is-dot">.</span>
            <span className="is-s">{parsed.parts.signature || '(无签名)'}</span>
          </div>
        )}
      </section>

      {parsed?.error && <div className="dt-alert is-err">{parsed.error}</div>}

      {parsed && !parsed.empty && !parsed.error && (
        <>
          <div className="dt-jwt-summary">
            <div className={`dt-status-pill is-${statusInfo?.tone || 'muted'}`}>
              {statusInfo?.icon}
              <span>{statusInfo?.text}</span>
            </div>
            <div className="dt-jwt-meta-row">
              <Tag color="blue">算法 {parsed.header?.alg || '未知'}</Tag>
              {parsed.header?.typ && <Tag>{parsed.header.typ}</Tag>}
              {typeof parsed.payload?.iat === 'number' && (
                <span className="dt-meta">签发：{formatLocalDateTime(parsed.payload.iat)}</span>
              )}
              {typeof parsed.payload?.exp === 'number' && (
                <span className="dt-meta">过期：{formatLocalDateTime(parsed.payload.exp)}</span>
              )}
            </div>
          </div>

          <div className="dt-split-jwt">
            <section className="dt-pane">
              <div className="dt-pane-head">
                <div className="dt-pane-title">
                  <span className="dt-dot is-h" />
                  <span>Header 标头</span>
                </div>
                <Button size="small" type="text" icon={<CopyOutlined />} onClick={() => copyJson(parsed.header, 'Header')}>
                  复制
                </Button>
              </div>
              <pre className="dt-code-block">{JSON.stringify(parsed.header, null, 2)}</pre>
            </section>

            <section className="dt-pane">
              <div className="dt-pane-head">
                <div className="dt-pane-title">
                  <span className="dt-dot is-p" />
                  <span>Payload 载荷</span>
                </div>
                <div className="dt-pane-acts">
                  <div className="dt-mini-seg">
                    <button
                      type="button"
                      className={payloadView === 'table' ? 'is-active' : ''}
                      onClick={() => setPayloadView('table')}
                    >
                      字段解读
                    </button>
                    <button
                      type="button"
                      className={payloadView === 'json' ? 'is-active' : ''}
                      onClick={() => setPayloadView('json')}
                    >
                      原始 JSON
                    </button>
                  </div>
                  <Button size="small" type="text" icon={<CopyOutlined />} onClick={() => copyJson(parsed.payload, 'Payload')}>
                    复制
                  </Button>
                </div>
              </div>

              {payloadView === 'json' ? (
                <pre className="dt-code-block">{JSON.stringify(parsed.payload, null, 2)}</pre>
              ) : (
                <div className="dt-kv-table">
                  {Object.entries(parsed.payload || {}).map(([k, v]) => {
                    const ts = isLikelyTimestamp(k, v);
                    const displayVal = typeof v === 'object' ? JSON.stringify(v) : String(v);
                    return (
                      <div key={k} className="dt-kv-row">
                        <div className="dt-kv-k">
                          <code>{k}</code>
                          {JWT_CLAIM_LABELS[k] && <span className="dt-kv-hint">{JWT_CLAIM_LABELS[k]}</span>}
                        </div>
                        <div className="dt-kv-v">
                          <span className="dt-mono">{displayVal}</span>
                          {ts && (
                            <span className="dt-ts-badge">{formatLocalDateTime(v)}</span>
                          )}
                        </div>
                      </div>
                    );
                  })}
                </div>
              )}
            </section>
          </div>
        </>
      )}
    </div>
  );
}
