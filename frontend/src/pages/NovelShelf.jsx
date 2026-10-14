/* 书架：小说项目卡片区 + 新建弹窗（题材/文风/篇幅预设）。
   书名可留空——AI 生成总纲时会自动拟名并落库（后端 auto_title）。 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  App as AntApp, Button, Modal, Input, Empty, Spin, AutoComplete, Tag, Select, Tooltip,
} from 'antd';
import {
  PlusOutlined, BookOutlined, DeleteOutlined, SearchOutlined,
  FireOutlined, ReadOutlined, EditOutlined, ClockCircleOutlined,
  FontSizeOutlined, SortAscendingOutlined, BgColorsOutlined, PictureOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import { fmtTime } from '../lib/util.js';
import { useSkeleton } from '../lib/ui.jsx';
import PageHead from '../components/PageHead.jsx';
import SearchInput from '../components/SearchInput.jsx';
import StyleLibrary from '../components/StyleLibrary.jsx';
import {
  coverUrl, uploadCover, removeCover, COVER_ACCEPT,
} from '../features/novel/novelCover.js';
import {
  GENRE_PRESETS, STYLE_PRESETS, LENGTH_PRESETS,
  styleLabel, lengthLabel, genreColor, lengthTarget,
} from '../features/novel/novelPresets.js';

const emptyForm = () => ({
  title: '', author: '', genres: [], style: 'fanqie', length_type: 'medium',
  style_ref: '',
});

const toggleGenre = (list, g) => (
  list.includes(g) ? list.filter((x) => x !== g) : [...list, g]
);

const SORTS = [
  { value: 'updated', label: '最近更新' },
  { value: 'words', label: '字数最多' },
  { value: 'chapters', label: '章节最多' },
  { value: 'title', label: '书名' },
];

const wan = (n) => {
  const v = Number(n) || 0;
  if (v >= 10000) return `${(v / 10000).toFixed(v >= 100000 ? 0 : 1)} 万`;
  return String(v);
};

export default function NovelShelf({ go }) {
  const { message, modal } = AntApp.useApp();
  const [items, setItems] = useState(null);
  const [q, setQ] = useState('');
  const [genreFilter, setGenreFilter] = useState('');
  const [sort, setSort] = useState('updated');
  const [creating, setCreating] = useState(false);
  const [form, setForm] = useState(emptyForm());
  const [renaming, setRenaming] = useState(null);   // {uid, title}
  const [saving, setSaving] = useState(false);
  const [styles, setStyles] = useState([]);         // 参考风格库
  const [styleLib, setStyleLib] = useState(false);
  /* 封面：一个隐藏 input 服务所有卡片（点哪张就把 uid 记在 coverTarget） */
  const coverInputRef = useRef(null);
  const [coverTarget, setCoverTarget] = useState('');

  const pickCover = (uid) => {
    setCoverTarget(uid);
    coverInputRef.current?.click();
  };

  const onCoverPicked = async (e) => {
    const file = (e.target.files || [])[0];
    e.target.value = '';
    if (!file || !coverTarget) { setCoverTarget(''); return; }
    try {
      await uploadCover(coverTarget, file);
      message.success('封面已更新');
      await load();
    } catch (err) { message.error(err.message); }
    setCoverTarget('');
  };

  const dropCover = async (n) => {
    try {
      await removeCover(n.uid);
      message.success('已移除封面');
      await load();
    } catch (e) { message.error(e.message); }
  };

  const load = useCallback(async () => {
    try {
      const d = await api('GET', '/api/novels');
      setItems(d.items || []);
    } catch (e) { message.error(e.message); }
  }, [message]);

  const loadStyles = useCallback(async () => {
    try {
      const d = await api('GET', '/api/novel-styles');
      setStyles(d.items || []);
    } catch (e) { /* 风格库读不到不该挡住书架 */ }
  }, []);

  useEffect(() => { load(); loadStyles(); }, [load, loadStyles]);

  const styleName = useCallback((uid) => (
    (styles.find((s) => s.uid === uid) || {}).name || ''
  ), [styles]);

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

  /* 转圈防闪：书架列表本地读，快过 200ms 就干脆不显示转圈（一点不闪）；
     真慢到要显示时至少停 260ms，避免刚出来就消失。 */
  const showSpin = useSkeleton(items === null, { delay: 200, minShow: 260 });

  const shown = useMemo(() => {
    const kw = q.trim().toLowerCase();
    const list = (items || []).filter((n) => {
      if (genreFilter) {
        const parts = String(n.genre || '').split(/[、,，]/).map((x) => x.trim());
        if (!parts.includes(genreFilter)) return false;
      }
      if (!kw) return true;
      return [n.title, n.author, n.genre].filter(Boolean)
        .some((s) => String(s).toLowerCase().includes(kw));
    });
    const by = {
      updated: (a, b) => (b.updated_at || 0) - (a.updated_at || 0),
      words: (a, b) => (b.total_words || 0) - (a.total_words || 0),
      chapters: (a, b) => (b.chapter_count || 0) - (a.chapter_count || 0),
      title: (a, b) => String(a.title || '').localeCompare(String(b.title || ''), 'zh'),
    };
    return list.slice().sort(by[sort] || by.updated);
  }, [items, q, genreFilter, sort]);

  const stats = useMemo(() => {
    const rows = items || [];
    return {
      count: rows.length,
      words: rows.reduce((s, n) => s + (n.total_words || 0), 0),
      serial: rows.filter((n) => n.status !== 'finished').length,
      unnamed: rows.filter((n) => !String(n.title || '').trim()).length,
    };
  }, [items]);

  const create = async () => {
    setSaving(true);
    try {
      const d = await api('POST', '/api/novels', {
        title: form.title.trim(),          // 可留空：进工作台后由 AI 拟名
        author: form.author.trim(),
        genre: (form.genres || []).join('、'),
        style: form.style,
        style_ref: form.style_ref || '',
        length_type: form.length_type,
      });
      setCreating(false);
      // 带着创建时的选择进生成向导，不让用户再点一遍
      go?.(`#/novel/${d.novel.uid}`);
    } catch (e) { message.error(e.message); }
    finally { setSaving(false); }
  };

  const rename = async () => {
    const t = String(renaming?.title || '').trim();
    if (!t) { message.warning('书名不能为空'); return; }
    setSaving(true);
    try {
      await api('PUT', `/api/novels/${renaming.uid}`, { title: t });
      setRenaming(null);
      await load();
    } catch (e) { message.error(e.message); }
    finally { setSaving(false); }
  };

  const remove = (n) => {
    modal.confirm({
      title: `删除《${n.title || '未命名'}》？`,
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
      <PageHead
        className="fit-none"
        icon={<BookOutlined />}
        title="我的小说"
        sub={stats.count > 0
          ? `${stats.count} 部作品 · 共 ${wan(stats.words)}字 · ${stats.serial} 部连载中`
          : '从一段简述开始：立意 → 总纲 → 设定 → 卷纲 → 细纲，逐段确认'}
        tools={(
          <>
            <SearchInput
              style={{ width: 210, maxWidth: '100%' }}
              placeholder="搜索书名 / 作者 / 题材"
              aria-label="搜索作品"
              value={q}
              onChange={(e) => setQ(e.target.value)}
            />
            <Select size="small" value={sort} options={SORTS}
                    suffixIcon={<SortAscendingOutlined />}
                    style={{ width: 118 }}
                    aria-label="排序"
                    onChange={setSort} />
          </>
        )}
        acts={(
          <Button type="primary" icon={<PlusOutlined />}
                  onClick={() => { setForm(emptyForm()); setCreating(true); }}>
            新建小说
          </Button>
        )}
      />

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

      {items === null && showSpin ? (
        <div className="ns-loading"><Spin /></div>
      ) : items === null ? null : shown.length === 0 ? (
        <div className="ns-empty">
          <Empty description={items.length === 0
            ? '书架还空着——新建一本，把脑中的一句话交给 AI 搭出全书'
            : '没有匹配的作品'} />
          {items.length === 0 && (
            <Button type="primary" icon={<PlusOutlined />}
                    onClick={() => { setForm(emptyForm()); setCreating(true); }}>
              新建小说
            </Button>
          )}
        </div>
      ) : (
        <div className="ns-cards">
          {shown.map((n, i) => {
            const tone = genreColor(n.genre);
            const target = lengthTarget(n.length_type);
            const pct = target ? Math.min(100, ((n.total_words || 0) / target) * 100) : 0;
            const unnamed = !String(n.title || '').trim();
            return (
              <article key={n.uid} className="ns-card" style={{ '--i': i, '--tone': tone }}
                       onClick={() => go?.(`#/novel/${n.uid}`)}>
                <div className="ns-card-top">
                  <div className="ns-card-cover">
                    {coverUrl(n) ? (
                      <img src={coverUrl(n)} alt="" loading="lazy" />
                    ) : (
                      <span className="ns-card-initial">
                        {(n.title || '未').slice(0, 2)}
                      </span>
                    )}
                    <div className="ns-cover-ops">
                      <span className="ns-cover-btn" role="button" tabIndex={-1}
                            onClick={(e) => { e.stopPropagation(); pickCover(n.uid); }}>
                        <PictureOutlined /> {coverUrl(n) ? '换封面' : '加封面'}
                      </span>
                      {coverUrl(n) && (
                        <span className="ns-cover-btn danger" role="button" tabIndex={-1}
                              onClick={(e) => { e.stopPropagation(); dropCover(n); }}>
                          移除
                        </span>
                      )}
                    </div>
                  </div>
                  <div className="ns-card-info">
                    <div className={`ns-card-title${unnamed ? ' unnamed' : ''}`}>
                      {n.title || '待 AI 拟名'}
                    </div>
                    <div className="ns-card-meta">
                      {n.author || '佚名'} · {n.genre || '未分类'}
                    </div>
                    <div className="ns-card-tags">
                      {n.status === 'finished'
                        ? <Tag color="green"><ReadOutlined /> 已完结</Tag>
                        : <Tag color="blue"><FireOutlined /> 连载中</Tag>}
                      {styleLabel(n.style) && <Tag>{styleLabel(n.style)}</Tag>}
                      {lengthLabel(n.length_type) && <Tag>{lengthLabel(n.length_type)}</Tag>}
                      {styleName(n.style_ref) && (
                        <Tag color="purple" icon={<BgColorsOutlined />}>
                          {styleName(n.style_ref)}
                        </Tag>
                      )}
                    </div>
                  </div>
                  <span className="ns-card-acts">
                    <Tooltip title="重命名">
                      <Button size="small" type="text" icon={<EditOutlined />}
                              onClick={(e) => {
                                e.stopPropagation();
                                setRenaming({ uid: n.uid, title: n.title || '' });
                              }} />
                    </Tooltip>
                    <Tooltip title="删除">
                      <Button size="small" type="text" danger icon={<DeleteOutlined />}
                              onClick={(e) => { e.stopPropagation(); remove(n); }} />
                    </Tooltip>
                  </span>
                </div>

                <div className="ns-card-prog">
                  <div className="ns-bar">
                    <i style={{ width: `${pct}%` }} />
                  </div>
                  <div className="ns-card-stats">
                    <span><b>{n.chapter_count || 0}</b> 章</span>
                    <span><b>{wan(n.total_words)}</b> 字</span>
                    <span className="ns-goal">
                      {target ? `目标 ${wan(target)}字 · ${Math.round(pct)}%` : ''}
                    </span>
                  </div>
                </div>

                <div className="ns-card-foot">
                  <span className="ns-card-time">
                    <ClockCircleOutlined /> {fmtTime(n.updated_at)}
                  </span>
                  <span className="ns-card-open">继续写 ›</span>
                </div>
              </article>
            );
          })}
        </div>
      )}

      {/* 新建：书名可留空，AI 生成总纲时自动拟名 */}
      <Modal open={creating} title="新建小说" okText="创建" width={560}
             confirmLoading={saving}
             onCancel={() => setCreating(false)} onOk={create}>
        <div className="ns-form">
          <div className="ns-field">
            <label>书名（可留空）</label>
            <Input placeholder="自己不取也行——AI 生成总纲时会按简述拟一个，并在书架自动填上"
                   maxLength={100}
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
                setForm((f) => ({ ...f, genres: toggleGenre(f.genres || [], v) }));
              }}
            />
            {(form.genres || []).length > 0 && (
              <div className="ns-picked">
                {(form.genres || []).map((g) => (
                  <Tag key={g} closable color="blue"
                       onClose={() => setForm((f) => ({
                         ...f, genres: toggleGenre(f.genres || [], g),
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
          <div className="ns-field">
            <label>
              参考风格（可选）
              <span className="ns-hint">上传范文提炼的写法；选中后对这本书的每次生成都生效</span>
            </label>
            <div className="ns-row">
              <Select allowClear style={{ flex: 1 }} placeholder="不用参考风格"
                      value={form.style_ref || undefined}
                      options={styles.map((s) => ({
                        value: s.uid, label: s.name || '未命名',
                      }))}
                      onChange={(v) => setForm({ ...form, style_ref: v || '' })} />
              <Button icon={<BgColorsOutlined />} onClick={() => setStyleLib(true)}>
                风格库
              </Button>
            </div>
          </div>
          <p className="ns-form-hint">
            <FontSizeOutlined /> 风格与篇幅会影响后续 AI 生成的节奏与结构；书名留空时，
            进工作台用一段简述生成总纲，AI 会顺手把书名填好（也可以随时重命名）。
          </p>
        </div>
      </Modal>

      {/* 重命名 */}
      <Modal open={!!renaming} title="重命名" okText="保存" width={420}
             confirmLoading={saving}
             onCancel={() => setRenaming(null)} onOk={rename}>
        <Input value={renaming?.title || ''} maxLength={100} autoFocus
               placeholder="书名"
               onChange={(e) => setRenaming((r) => ({ ...r, title: e.target.value }))}
               onPressEnter={rename} />
      </Modal>

      <StyleLibrary open={styleLib} onClose={() => setStyleLib(false)}
                    onSaved={setStyles} />

      {/* 封面选择：所有卡片共用（选中的书 uid 在 coverTarget） */}
      <input ref={coverInputRef} type="file" hidden accept={COVER_ACCEPT}
             onChange={onCoverPicked} />
    </div>
  );
}
