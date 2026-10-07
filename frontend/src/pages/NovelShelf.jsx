/* 书架：所有小说项目（卡片区）。 */
import React, { useCallback, useEffect, useState } from 'react';
import { App as AntApp, Button, Modal, Input, Empty, Spin } from 'antd';
import { PlusOutlined, BookOutlined, DeleteOutlined } from '@ant-design/icons';
import { api } from '../api.js';
import { fmtTime } from '../util.js';

export default function NovelShelf({ go }) {
  const { message, modal } = AntApp.useApp();
  const [items, setItems] = useState(null);
  const [creating, setCreating] = useState(false);
  const [form, setForm] = useState({ title: '', author: '', genre: '' });

  const load = useCallback(async () => {
    try {
      const d = await api('GET', '/api/novels');
      setItems(d.items || []);
    } catch (e) { message.error(e.message); }
  }, [message]);
  useEffect(() => { load(); }, [load]);

  const create = async () => {
    if (!form.title.trim()) { message.warning('先给书起个名'); return; }
    setCreating(false);
    try {
      const d = await api('POST', '/api/novels', form);
      go?.(`#/novel/${d.novel.uid}`);
    } catch (e) { message.error(e.message); }
  };

  const remove = (n) => {
    modal.confirm({
      title: `删除《${n.title}》？`,
      content: '章节与设定集将一并隐藏（数据保留在本机）。',  // v1 数据保留，不做恢复入口
      okText: '删除', okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await api('DELETE', `/api/novels/${n.uid}`);
        } catch (e) { message.error(e.message); }
        finally {
          // 成败都以服务端为准刷一遍：否则删除失败时会残留一张点不动的旧卡片
          load();
        }
      },
    });
  };

  return (
    <div className="page-screen novel-shelf">
      <div className="fit-none ns-head">
        <span className="card-title">
          <span className="ico ico-purple"><BookOutlined /></span>
          我的小说
        </span>
        <Button type="primary" size="small" icon={<PlusOutlined />}
                onClick={() => { setForm({ title: '', author: '', genre: '' }); setCreating(true); }}>
          新建小说
        </Button>
      </div>
      {items === null ? (
        <div className="ns-loading"><Spin /></div>
      ) : items.length === 0 ? (
        <Empty description="还没有作品——新建一本，从设定和大纲开始" />
      ) : (
        <div className="ns-cards">
          {items.map((n) => (
            <article key={n.uid} className="ns-card" onClick={() => go?.(`#/novel/${n.uid}`)}>
              <div className="ns-card-title">{n.title || '（无题）'}</div>
              <div className="ns-card-meta">
                {[n.genre, n.author].filter(Boolean).join(' · ') || '未设定题材'}
              </div>
              <div className="ns-card-stats">
                <span>{n.chapter_count || 0} 章</span>
                <span>{(n.total_words || 0).toLocaleString()} 字</span>
                <span>{n.status === 'finished' ? '已完结' : '连载中'}</span>
              </div>
              <div className="ns-card-foot">
                <span>{fmtTime(n.updated_at)}</span>
                <button type="button" className="ns-del" aria-label="删除"
                        onClick={(e) => { e.stopPropagation(); remove(n); }}>
                  <DeleteOutlined />
                </button>
              </div>
            </article>
          ))}
        </div>
      )}
      <Modal open={creating} title="新建小说" okText="创建"
             onCancel={() => setCreating(false)} onOk={create}>
        <div className="ns-form">
          <Input placeholder="书名" maxLength={100} value={form.title}
                 onChange={(e) => setForm({ ...form, title: e.target.value })} />
          <Input placeholder="作者（可空）" maxLength={50} value={form.author}
                 onChange={(e) => setForm({ ...form, author: e.target.value })} />
          <Input placeholder="题材（如：现实主义 / 玄幻 / 悬疑）" maxLength={50}
                 value={form.genre}
                 onChange={(e) => setForm({ ...form, genre: e.target.value })} />
          <p className="ns-form-hint">建议先填「设定集」（人物/世界观），再让 AI 起草总纲——
            设定越全，AI 写得越稳。</p>
        </div>
      </Modal>
    </div>
  );
}
