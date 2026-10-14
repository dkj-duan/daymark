/* 导出 TXT：选章节 → 纯文本。桌面端走选目录 + 后端写文件（WebView2 <a download> 落不了盘）。 */
import React, { useMemo, useState } from 'react';
import { Modal, Button, Checkbox, Radio, Tag } from 'antd';
import { DownloadOutlined, FolderOpenOutlined } from '@ant-design/icons';
import { api } from '../lib/api.js';

const hasPicker = () => typeof window !== 'undefined' && !!window.pywebview?.api?.pick_folder;

export default function NovelExportModal({ open, novel, chapters = [], onClose,
                                          onExported }) {
  const [scope, setScope] = useState('all');   // all | hasBody | range
  const [from, setFrom] = useState(1);
  const [to, setTo] = useState(0);
  const [picked, setPicked] = useState(null);  // null=按 scope，[]=手动全不选
  const [busy, setBusy] = useState(false);
  const total = chapters.length;

  const ids = useMemo(() => {
    if (picked) return picked;
    if (scope === 'hasBody') {
      // 列表是轻量行（不带 body）：用字数判「已有正文」
      return chapters.filter((c) => (c.word_count || 0) > 0).map((c) => c.id);
    }
    if (scope === 'range') {
      const f = Math.max(1, Math.min(from, total || 1));
      const t = Math.max(f, Math.min(to || total, total));
      return chapters.slice(f - 1, t).map((c) => c.id);
    }
    return chapters.map((c) => c.id);
  }, [chapters, scope, from, to, total, picked]);

  const toggle = (id) => {
    const cur = new Set(ids);
    if (cur.has(id)) cur.delete(id); else cur.add(id);
    setPicked([...cur]);
    setScope('manual');
  };

  const doExport = async () => {
    if (!ids.length) return;
    setBusy(true);
    try {
      if (hasPicker()) {
        const dir = await window.pywebview.api.pick_folder();
        if (!dir) return;
        const r = await api('POST', `/api/novels/${novel.uid}/export/save`,
          { target_dir: dir, chapter_ids: ids });
        onExported?.(`已导出到 ${r.path}`);
        onClose?.();
        return;
      }
      const d = await api('POST', `/api/novels/${novel.uid}/export`,
        { chapter_ids: ids });
      const blob = new Blob([d.content], {
        type: d.content_type || 'text/plain;charset=utf-8' });
      const url = URL.createObjectURL(blob);
      const a = document.createElement('a');
      a.href = url;
      a.download = d.filename || 'novel.txt';
      document.body.appendChild(a);
      a.click();
      a.remove();
      URL.revokeObjectURL(url);
      onExported?.(`已导出 ${d.filename}`);
      onClose?.();
    } catch (e) {
      onExported?.(null, e.message);
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal open={open} width={560} footer={null} onCancel={onClose}
           title="导出 TXT">
      <div className="nbat">
        <div className="nbat-hero">
          <div className="nbat-hero-ico"><DownloadOutlined /></div>
          <div>
            <div className="nbat-hero-title">
              《{novel?.title || '未命名'}》 · 纯文本导出
            </div>
            <div className="nbat-hero-sub">
              每章标题独立成段，正文去掉 Markdown 标记；桌面端选择文件夹直接落盘
            </div>
          </div>
        </div>

        <div className="nbat-row">
          <span className="nbat-label">导出范围</span>
          <Radio.Group value={scope === 'manual' ? undefined : scope}
                       onChange={(e) => { setScope(e.target.value); setPicked(null); }}>
            <Radio value="all">全部章节</Radio>
            <Radio value="hasBody">仅已有正文</Radio>
            <Radio value="range">指定范围</Radio>
          </Radio.Group>
        </div>

        {scope === 'range' && (
          <div className="nbat-row">
            <span className="nbat-label" />
            <div className="nbat-range">
              <input className="nbat-num" type="number" min={1} max={total}
                     value={from}
                     onChange={(e) => setFrom(Number(e.target.value) || 1)} />
              <span className="nbat-dash">至</span>
              <input className="nbat-num" type="number" min={1} max={total}
                     value={to || total}
                     onChange={(e) => setTo(Number(e.target.value) || total)} />
              <span className="nbat-count">
                {chapters.filter((c) => ids.includes(c.id)).length} 章
              </span>
            </div>
          </div>
        )}

        <div className="nbat-chs">
          {chapters.map((c, i) => {
            const on = ids.includes(c.id);
            return (
              <label key={c.id} className={`nbat-ch check${on ? ' on' : ''}`}>
                <Checkbox checked={on} onChange={() => toggle(c.id)} />
                <span className="nbat-ch-no">{i + 1}</span>
                <span className="nbat-ch-title">{c.title || `第${i + 1}章`}</span>
                {(c.word_count || 0) > 0
                  ? <Tag color="green">{(c.word_count || 0).toLocaleString()} 字</Tag>
                  : <Tag>空</Tag>}
              </label>
            );
          })}
        </div>

        <div className="nbat-opts">
          已选 <b>{ids.length}</b> / {total} 章
          {hasPicker() && <Tag color="blue">桌面导出</Tag>}
        </div>

        <div className="nbat-actions">
          <Button onClick={onClose}>取消</Button>
          <Button type="primary" loading={busy} disabled={!ids.length}
                  icon={hasPicker() ? <FolderOpenOutlined /> : <DownloadOutlined />}
                  onClick={doExport}>
            {hasPicker() ? '选择文件夹并导出' : '下载 TXT'}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
