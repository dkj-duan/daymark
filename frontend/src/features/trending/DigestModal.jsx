import React, { useEffect, useState } from 'react';
import { Button, Checkbox, Input, Modal, Segmented, Space, message } from 'antd';
import { CopyOutlined, DownloadOutlined, FileTextOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../../lib/api.js';

export default function DigestModal({
  open,
  boardItems,
  favItems,
  scopeLabel,
  date,
  onClose,
}) {
  const [source, setSource] = useState('board');
  const [title, setTitle] = useState('');
  const [includeAi, setIncludeAi] = useState(true);
  const [md, setMd] = useState('');
  const [busy, setBusy] = useState(false);

  const pickedItems = source === 'favs'
    ? (favItems || []).map((f) => ({ ...f, full_name: f.repo }))
    : source === 'new'
      ? (boardItems || []).filter((x) => x.new_entry)
      : (boardItems || []);

  useEffect(() => {
    if (!open) return;
    setTitle(source === 'favs'
      ? `GitHub 收藏精选 · ${dayjs().format('YYYY-MM-DD')}`
      : `GitHub ${scopeLabel || '热榜'}简报 · ${date || dayjs().format('YYYY-MM-DD')}`);
  }, [open, source, scopeLabel, date]);

  useEffect(() => {
    if (!open) return;
    if (!pickedItems.length) {
      setMd('当前来源暂无项目可生成简报。');
      return;
    }
    let alive = true;
    setBusy(true);
    api('POST', '/api/trending/export-digest', {
      title,
      items: pickedItems,
      include_ai: includeAi,
      save_note: false,
    })
      .then((res) => { if (alive) setMd(res.markdown || ''); })
      .catch((e) => { if (alive) setMd(`生成失败：${e.message}`); })
      .finally(() => { if (alive) setBusy(false); });
    return () => { alive = false; };
  }, [open, source, includeAi, title, boardItems, favItems]);

  const copyMd = async () => {
    try {
      await navigator.clipboard.writeText(md);
      message.success('已复制 Markdown 简报');
    } catch {
      message.error('复制失败');
    }
  };

  const downloadMd = () => {
    const blob = new Blob([md], { type: 'text/markdown;charset=utf-8' });
    const url = URL.createObjectURL(blob);
    const a = document.createElement('a');
    a.href = url;
    a.download = `${(title || 'github-digest').replace(/[\\/:*?"<>|]/g, '-')}.md`;
    a.click();
    URL.revokeObjectURL(url);
  };

  const saveToNote = async () => {
    if (!pickedItems.length) return;
    setBusy(true);
    try {
      const res = await api('POST', '/api/trending/export-digest', {
        title,
        items: pickedItems,
        include_ai: includeAi,
        save_note: true,
      });
      message.success(res.note_uid ? '已保存至「笔记 · GitHub 分组」' : '已保存为笔记');
      onClose?.();
    } catch (e) {
      message.error(e.message || '保存笔记失败');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal
      open={open}
      onCancel={onClose}
      width={720}
      title="导出 GitHub 热榜简报"
      footer={(
        <Space>
          <Button icon={<CopyOutlined />} onClick={copyMd} disabled={!pickedItems.length}>复制</Button>
          <Button icon={<DownloadOutlined />} onClick={downloadMd} disabled={!pickedItems.length}>下载 .md</Button>
          <Button type="primary" icon={<FileTextOutlined />} loading={busy} disabled={!pickedItems.length} onClick={saveToNote}>
            存入日迹笔记
          </Button>
        </Space>
      )}
    >
      <div className="tr-digest-controls">
        <Segmented
          value={source}
          onChange={setSource}
          options={[
            { value: 'board', label: `当前榜单 (${boardItems?.length || 0})` },
            { value: 'new', label: `仅新进榜 (${(boardItems || []).filter((x) => x.new_entry).length})` },
            { value: 'favs', label: `我的收藏 (${favItems?.length || 0})` },
          ]}
        />
        <Checkbox checked={includeAi} onChange={(e) => setIncludeAi(e.target.checked)}>
          包含 AI 解读摘要
        </Checkbox>
      </div>
      <Input
        style={{ marginBottom: 10 }}
        addonBefore="简报标题"
        value={title}
        onChange={(e) => setTitle(e.target.value)}
      />
      <Input.TextArea
        value={md}
        onChange={(e) => setMd(e.target.value)}
        rows={14}
        style={{ fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace', fontSize: 12 }}
      />
    </Modal>
  );
}
