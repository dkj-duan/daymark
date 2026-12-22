import React, { useMemo, useState } from 'react';
import { Modal, Segmented, Tag } from 'antd';
import { diffTextLines, fmtDuration, tryPrettyJson } from './utils.js';

function formatHeaders(headers) {
  return (headers || []).map(([k, v]) => `${k}: ${v}`).sort().join('\n');
}

function formatBody(part) {
  const txt = part?.body_text || '';
  const j = tryPrettyJson(txt);
  return j.ok ? j.formatted : txt;
}

export default function DiffModal({ open, onClose, flowA, flowB }) {
  const [section, setSection] = useState('res_body');

  const rows = useMemo(() => {
    if (!flowA || !flowB) return [];
    let left = '';
    let right = '';
    if (section === 'req_headers') {
      left = formatHeaders(flowA.request?.headers);
      right = formatHeaders(flowB.request?.headers);
    } else if (section === 'req_body') {
      left = formatBody(flowA.request);
      right = formatBody(flowB.request);
    } else if (section === 'res_headers') {
      left = formatHeaders(flowA.response?.headers);
      right = formatHeaders(flowB.response?.headers);
    } else {
      left = formatBody(flowA.response);
      right = formatBody(flowB.response);
    }
    return diffTextLines(left, right);
  }, [flowA, flowB, section]);

  const diffCount = rows.filter((r) => !r.same).length;

  return (
    <Modal
      open={open}
      onCancel={onClose}
      title="请求与响应差异对比（Diff）"
      width={980}
      footer={null}
    >
      {!flowA || !flowB ? null : (
        <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
          <div style={{ display: 'grid', gridTemplateColumns: '1fr 1fr', gap: 10, fontSize: 12 }}>
            <div style={{ padding: '6px 10px', borderRadius: 6, background: 'var(--surface-2)', border: '1px solid var(--border)' }}>
              <Tag color="blue">A #{flowA.seq}</Tag>
              <strong>{flowA.method}</strong> {flowA.status_code} · {fmtDuration(flowA.duration_ms)}
              <div style={{ fontFamily: 'monospace', color: 'var(--text3)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                {flowA.url}
              </div>
            </div>
            <div style={{ padding: '6px 10px', borderRadius: 6, background: 'var(--surface-2)', border: '1px solid var(--border)' }}>
              <Tag color="purple">B #{flowB.seq}</Tag>
              <strong>{flowB.method}</strong> {flowB.status_code} · {fmtDuration(flowB.duration_ms)}
              <div style={{ fontFamily: 'monospace', color: 'var(--text3)', overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>
                {flowB.url}
              </div>
            </div>
          </div>

          <div style={{ display: 'flex', alignItems: 'center', justifyContent: 'space-between' }}>
            <Segmented
              size="small"
              value={section}
              onChange={setSection}
              options={[
                { value: 'res_body', label: '响应 Body' },
                { value: 'res_headers', label: '响应 Headers' },
                { value: 'req_body', label: '请求 Body' },
                { value: 'req_headers', label: '请求 Headers' },
              ]}
            />
            <span style={{ fontSize: 12, color: diffCount ? '#d97706' : '#059669' }}>
              {diffCount ? `共 ${diffCount} 行存在差异` : '当前区域完全一致'}
            </span>
          </div>

          <div className="px-diff-grid">
            {rows.map((r) => (
              <div key={r.line} className={`px-diff-row ${r.same ? '' : 'diff'}`}>
                <div className="px-diff-ln">{r.line}</div>
                <div className="px-diff-cell left">{r.left ?? ''}</div>
                <div className="px-diff-cell">{r.right ?? ''}</div>
              </div>
            ))}
          </div>
        </div>
      )}
    </Modal>
  );
}
