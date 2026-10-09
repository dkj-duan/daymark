/* 书架：小说项目卡片区 + 新建弹窗（题材/文风/篇幅预设）。 */
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { App as AntApp, Button, Modal, Input, Empty, Spin, AutoComplete, Tag } from 'antd';
import {
  PlusOutlined, BookOutlined, DeleteOutlined, SearchOutlined,
  FireOutlined, ReadOutlined,
} from '@ant-design/icons';
import { api } from '../api.js';
import { fmtTime } from '../util.js';
import {
  GENRE_PRESETS, STYLE_PRESETS, LENGTH_PRESETS,
  styleLabel, lengthLabel, genreColor,
} from '../novelPresets.js';

const emptyForm = () => ({
  title: '', author: '', genres: [], style: 'fanqie', length_type: 'medium',
});

const toggleGenre = (list, g) => (
  list.includes(g) ? list.filter((x) => x !== g) : [...list, g]
);

export default function NovelShelf({ go }) {
  const { message, modal } = AntApp.useApp();
  const [items, setItems] = useState(null);
  const [q, setQ] = useState('');
  const [genreFilter, setGenreFilter] = useState('');
  const [creating, setCreating] = useState(false);
  const [form, setForm] = useState(emptyForm());

  const load = useCallback(async () => {
    try {
      const d = await api('GET', '/api/novels');
      setItems(d.items || []);
    } catch (e) { message.error(e.message); }
  }, [message]);
  useEffect(() => { load(); }, [load]);

  const genres = useMemo(() => {
    const set = new Set(GENRE_PRESETS.map((g) => g.value));
    for (const n of items || []) {
      for (const g of String(n.genre || '').split(/[、,，]/)) {
        const t = g.trim();
        if (t) set.add(t);
      }
    }
    return [...set];
  }, [items]);

  const shown = useMemo(() => {
    const kw = q.trim().toLowerCase();
    return (items || []).filter((n) => {
      if (genreFilter) {
        const parts = String(n.genre || '').split(/[、,，]/).map((x) => x.trim());
        if (!parts.includes(genreFilter)) return false;
      }
      if (!kw) return true;
      return [n.title, n.author, n.genre].filter(Boolean)
        .some((s) => String(s).toLowerCase().includes(kw));
    });
  }, [items, q, genreFilter]);

  const totalWords = useMemo(
    () => (items || []).reduce((s, n) => s + (n.total_words || 0), 0),
    [items]);

  const create = async () => {
    if (!form.title.trim()) { message.warning('先给书起个名'); return; }
    setCreating(false);
    try {
      const d = await api('POST', '/api/novels', {
        title: form.title.trim(),
        author: form.author.trim(),
        genre: (form.genres || []).join('、'),
        style: form.style,
        length_type: form.length_type,
      });
      // 带着创建时的选择进生成向导，不让用户再点一遍
      go?.(`#/novel/${d.novel.uid}`);
    } catch (e) { message.error(e.message); }
  };

  const remove = (n) => {
    modal.confirm({
      title: `删除《${n.title}》？`,
      content: '章节与设定集将一并隐藏（数据保留在本机）。',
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
      <div className="fit-none ns-hero">
        <div className="ns-hero-l">
          <div className="ns-hero-ico"><BookOutlined /></div>
          <div>
            <div className="ns-hero-title">我的小说</div>
            <div className="ns-hero-sub">
              {items?.length > 0
                ? `${items.length} 部作品 · 共 ${(totalWords / 10000).toFixed(1)} 万字 · AI 对话式搭建大纲与设定`
                : '从一段简述开始：立意 → 总纲 → 设定 → 卷纲 → 细纲，逐段确认'}
            </div>
          </div>
        </div>
        <div className="ns-hero-r">
          <div className="ns-search">
            <SearchOutlined />
            <input placeholder="搜索书名 / 作者 / 题材" value={q}
                   onChange={(e) => setQ(e.target.value)} />
          </div>
          <Button type="primary" icon={<PlusOutlined />}
                  onClick={() => { setForm(emptyForm()); setCreating(true); }}>
            新建小说
          </Button>
        </div>
      </div>

      {items !== null && items.length > 0 && (
        <div className="fit-none ns-filters">
          <button className={`ns-chip${genreFilter === '' ? ' on' : ''}`}
                  onClick={() => setGenreFilter('')}>全部</button>
          {genres.map((g) => (
            <button key={g} className={`ns-chip${genreFilter === g ? ' on' : ''}`}
                    onClick={() => setGenreFilter(genreFilter === g ? '' : g)}>
              <i className="ns-chip-dot" style={{ background: genreColor(g) }} />
              {g}
            </button>
          ))}
        </div>
      )}

      {items === null ? (
        <div className="ns-loading"><Spin /></div>
      ) : shown.length === 0 ? (
        <Empty description={items.length === 0
          ? '还没有作品——新建一本，从设定和大纲开始'
          : '没有匹配的作品'} />
      ) : (
        <div className="ns-cards">
          {shown.map((n) => (
            <article key={n.uid} className="ns-card" onClick={() => go?.(`#/novel/${n.uid}`)}>
              <div className="ns-card-cover"
                   style={{ background: `linear-gradient(135deg, ${genreColor(n.genre)}22, ${genreColor(n.genre)}08)` }}>
                <span className="ns-card-genre"
                      style={{ color: genreColor(n.genre),
                               borderColor: `${genreColor(n.genre)}55` }}>
                  {n.genre || '未分类'}
                </span>
                {n.status === 'finished'
                  ? <span className="ns-card-state done"><ReadOutlined /> 已完结</span>
                  : <span className="ns-card-state"><FireOutlined /> 连载中</span>}
              </div>
              <div className="ns-card-title">{n.title || '（无题）'}</div>
              <div className="ns-card-meta">{n.author || '佚名'}</div>
              <div className="ns-card-tags">
                {styleLabel(n.style) && <Tag>{styleLabel(n.style)}</Tag>}
                {lengthLabel(n.length_type) && <Tag>{lengthLabel(n.length_type)}</Tag>}
              </div>
              <div className="ns-card-stats">
                <span><b>{n.chapter_count || 0}</b> 章</span>
                <span><b>{(n.total_words || 0).toLocaleString()}</b> 字</span>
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

      <Modal open={creating} title="新建小说" okText="创建" width={560}
             onCancel={() => setCreating(false)} onOk={create}>
        <div className="ns-form">
          <div className="ns-field">
            <label>书名</label>
            <Input placeholder="给这本书起个名字" maxLength={100}
                   value={form.title}
                   onChange={(e) => setForm({ ...form, title: e.target.value })}
                   onPressEnter={create} />
          </div>
          <div className="ns-field">
            <label>作者（可空）</label>
            <Input placeholder="你的笔名" maxLength={50} value={form.author}
                   onChange={(e) => setForm({ ...form, author: e.target.value })} />
          </div>
          <div className="ns-field">
            <label>题材类型（可多选）</label>
            <AutoComplete
              allowClear placeholder="选预设，或输入自定义题材后回车"
              value=""
              options={GENRE_PRESETS.map((g) => ({
                value: g.value,
                label: `${g.value}　${g.desc}`,
              }))}
              onSelect={(v) => {
                if (!v) return;
                setForm((o) => ({
                  ...o,
                  genres: o.genres.includes(v) ? o.genres : [...o.genres, v],
                }));
              }}
            />
            <div className="ns-presets">
              {GENRE_PRESETS.map((g) => {
                const on = (form.genres || []).includes(g.value);
                return (
                  <button key={g.value} type="button"
                          className={`ns-chip${on ? ' on' : ''}`}
                          onClick={() => setForm((o) => ({
                            ...o, genres: toggleGenre(o.genres || [], g.value),
                          }))}>
                    <i className="ns-chip-dot"
                       style={{ background: genreColor(g.value) }} />
                    {g.value}
                  </button>
                );
              })}
            </div>
            {(form.genres || []).length > 0 && (
              <div className="ns-presets">
                {(form.genres || []).map((g) => (
                  <Tag key={g} closable
                       onClose={() => setForm((o) => ({
                         ...o, genres: (o.genres || []).filter((x) => x !== g),
                       }))}>
                    {g}
                  </Tag>
                ))}
              </div>
            )}
          </div>
          <div className="ns-field">
            <label>写作风格</label>
            <div className="ns-presets">
              {STYLE_PRESETS.map((s) => (
                <button key={s.value} type="button"
                        className={`ns-preset${form.style === s.value ? ' on' : ''}`}
                        onClick={() => setForm({ ...form, style: s.value })}>
                  <b>{s.label}</b>
                  <span>{s.desc}</span>
                </button>
              ))}
            </div>
          </div>
          <div className="ns-field">
            <label>篇幅</label>
            <div className="ns-presets">
              {LENGTH_PRESETS.map((l) => (
                <button key={l.value} type="button"
                        className={`ns-preset${form.length_type === l.value ? ' on' : ''}`}
                        onClick={() => setForm({ ...form, length_type: l.value })}>
                  <b>{l.label}</b>
                  <span>{l.desc}</span>
                </button>
              ))}
            </div>
          </div>
          <p className="ns-form-hint">风格与篇幅会影响后续 AI 生成的节奏和结构；
            创建后可在「生成向导」里用一段简述直接搭出全书框架。</p>
        </div>
      </Modal>
    </div>
  );
}
