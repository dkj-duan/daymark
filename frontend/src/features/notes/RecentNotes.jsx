/** 最近打开记录是本机视图，不修改笔记的更新时间或同步版本。 */
import React, { useState } from 'react';
import { Button, Empty, Popover, Spin } from 'antd';
import { HistoryOutlined } from '@ant-design/icons';
import { api } from '../../lib/api.js';

export default function RecentNotes({ onOpen, size = "small" }) {
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState([]);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const load = async () => {
    setBusy(true); setError('');
    try { setItems((await api('GET', '/api/notes/recent')).items || []); }
    catch (e) { setError(e.message || '读取失败'); }
    finally { setBusy(false); }
  };
  return (
    <Popover trigger="click" open={open} placement="bottomLeft"
      onOpenChange={(value) => { setOpen(value); if (value) load(); }}
      content={<div className="note-recent-menu">
        {busy && <Spin size="small" />}
        {error && <div role="alert">{error} <Button size="small" onClick={load}>重试</Button></div>}
        {!busy && !error && !items.length && <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="还没有最近访问" />}
        {!busy && !error && items.map((item) => <button type="button" key={item.uid}
          className="note-recent-item" onClick={() => { setOpen(false); onOpen(item.uid); }}>
          <span>{item.title || '无标题'}</span><small>{item.folder || '未分组'}</small>
        </button>)}
      </div>}>
      <Button size={size} icon={<HistoryOutlined />}>最近访问</Button>
    </Popover>
  );
}
