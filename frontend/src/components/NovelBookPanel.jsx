/* 作品总览：小说工作台唯一的「看 + 改」面板。
   左栏「作品总览」入口、AI 变更条、AI 通知卡、右栏对话，全部落到这里；
   旧的右侧设定抽屉（NovelSidePanel）已废除——看和改不该是两套界面。
   阅读优先：每个页签先给结论，要动手就地展开（失焦保存 / 就地弹窗）。 */
import React, { useEffect, useMemo, useState } from 'react';
import { App as AntApp, Button, Empty, Modal, Tag } from 'antd';
import SearchInput from './SearchInput.jsx';
import {
  CheckOutlined, CloseOutlined, PlusOutlined, RobotOutlined, SearchOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import {
  BibleCard, BibleEditForm, CardForm, CATEGORIES, ISSUE_TYPES, LazyInput,
  PrefsView, SynopsisView, VolumePlanView,
} from './NovelBookViews.jsx';
import SegTabs from './SegTabs.jsx';

const TABS = [
  ['health', '健康'], ['synopsis', '总纲'], ['bible', '人设'],
  ['plot', '剧情'], ['timeline', '时间线'], ['outline', '章纲'],
  ['card', '细纲'], ['archive', '存档'], ['prefs', '偏好'],
];
/* 设定集三块页签各自的卡片类目与默认类目 */
const TAB_CATS = {
  bible: ['character', 'world'],
  plot: ['plotline', 'foreshadow'],
  timeline: ['timeline'],
};
const TAB_HINT = {
  bible: 'AI 写作只认名册内的人物；世界观硬规则最高优先级注入。',
  plot: '剧情线看进度，伏笔看阶段（规划 → 已埋 → 强化 → 回收）。',
  timeline: '时间基准与死线：未兑现的死线会在健康度里预警。',
};

export default function NovelBookPanel({
  open, tab, uid, novel = {}, chapters = [], bible = [], chapter = null,
  currentNo = 0, health = null, aiRunning = false,
  issues = null, archiveData = null, planJob = null, suggestions = null,
  fillJob = null,
  onClose, onSwitchChapter, onRunAi, onNovelReload, onBibleReload,
  onApplyArchive, onFixIssue, onDismissIssue,
  onPlanVolume, onDismissSuggestion, onFillBible,
}) {
  const { message } = AntApp.useApp();
  const [view, setView] = useState(tab || 'health');
  const [cat, setCat] = useState('character');
  const [query, setQuery] = useState('');
  const [bibleModal, setBibleModal] = useState(null);   // {card, isNew}
  const [volModal, setVolModal] = useState(null);       // {idx}
  useEffect(() => { if (open && tab) setView(tab); }, [open, tab]);
  useEffect(() => { setCat(TAB_CATS[view]?.[0] || 'character'); setQuery(''); }, [view]);

  const characters = bible.filter((c) => c.category === 'character');
  const tlCards = useMemo(
    () => bible.filter((c) => c.category === 'timeline'), [bible]);
  const tlAnchors = useMemo(() => tlCards.flatMap((c) => (
    ((c.extras || {}).anchors || [])
      .filter((a) => a && a.name)
      .map((a) => ({ ...a, source: c.name || '' }))
  )), [tlCards]);
  const tlChapters = chapters.filter((c) => c.timeline);
  const stats = health?.stats || {};
  const risks = health?.risks || [];

  const cats = TAB_CATS[view] || null;
  /* 多个类目共用一个页签时，计数签就是列表的筛选器（和旧抽屉一致） */
  const shownCats = cats ? (cats.length > 1 ? [cat] : cats) : null;
  const listed = shownCats ? bible.filter((c) => shownCats.includes(c.category))
    .filter((c) => !query.trim()
      || (c.name || '').includes(query.trim())
      || (c.content || '').includes(query.trim())) : [];
  const countOf = (v) => bible.filter((c) => c.category === v).length;

  /* 设定字段完整度（与服务端 novels.bible_missing_fields 同一套判定）：
     缺性别/年龄的人物、缺目标/进度/节拍的剧情线、缺跨度/死线的时间线。 */
  const missing = useMemo(() => {
    const chars = bible.filter((c) => c.category === 'character'
      && (!(c.extras || {}).gender || !(c.extras || {}).age)).length;
    const plots = bible.filter((c) => c.category === 'plotline'
      && (!(c.extras || {}).goal || !(c.extras || {}).progress
          || !((c.extras || {}).beats || []).length)).length;
    const tls = bible.filter((c) => c.category === 'timeline'
      && (!(c.extras || {}).span
          || !((c.extras || {}).anchors || []).length)).length;
    return { chars, plots, tls, total: chars + plots + tls };
  }, [bible]);

  /* ---------- 设定卡写路径（新增/改名改内容/删除） ---------- */
  const patchCard = (id, patch) => {
    api('PUT', `/api/novels/bible/${id}`, patch)
      .then((d) => onBibleReload(bible.map((c) => (c.id === id ? d.card : c))))
      .catch((e) => message.error(e.message));
  };
  const delCard = (id) => {
    api('DELETE', `/api/novels/bible/${id}`)
      .then(() => { onBibleReload(bible.filter((c) => c.id !== id)); setBibleModal(null); })
      .catch((e) => message.error(e.message));
  };
  const saveNewCard = async (payload) => {
    try {
      const d = await api('POST', `/api/novels/${uid}/bible`,
        { category: payload._category || cat, name: payload.name || '新设定',
          content: payload.content || '', extras: payload.extras || {} });
      onBibleReload([...bible, d.card]);
      setBibleModal(null);
    } catch (e) { message.error(e.message); }
  };
  const adoptSuggestion = async (s) => {
    try {
      const d = await api('POST', `/api/novels/${uid}/bible`,
        { category: s.category, name: s.name, content: s.content });
      onBibleReload([...bible, d.card]);
      onDismissSuggestion?.(s);
    } catch (e) { message.error(e.message); }
  };

  /* 细纲表单所需：出场人物名册 / 未收伏笔 / 可强化伏笔 / 上一章时间 */
  const openForeshadows = bible.filter((c) => c.category === 'foreshadow'
    && !['paid'].includes((c.extras || {}).status));
  const reinforcible = bible.filter((c) => c.category === 'foreshadow'
    && ['planted', 'reinforced'].includes((c.extras || {}).status));
  const lastTimeline = [...chapters].reverse().find((c) => c.timeline && c.id !== chapter?.id)?.timeline;

  const renderCards = () => (listed.length ? listed.map((c) => (
    <BibleCard key={c.id} card={c}
               onOpen={(card2) => setBibleModal({ card: card2, isNew: false })} />
  )) : (
    <Empty image={Empty.PRESENTED_IMAGE_SIMPLE}
           description={query ? '没有匹配的设定' : view === 'bible' && cat === 'character'
             ? '还没有人物卡——AI 写作只认名册内的人物，先建主要角色' : '暂无卡片'} />
  ));

  return (
    <Modal open={open} width={880} footer={null} onCancel={onClose}
           title={`作品总览 · ${novel.title || '未命名'}`} destroyOnClose>
      <div className="nbp">
        <div className="nbp-tabs">
          <SegTabs
            items={TABS.map(([k, l]) => ({ value: k, label: l }))}
            value={view}
            onChange={setView}
            ariaLabel="总览页签"
            size="sm"
          />
          <span className="nbp-spacer" />
          {cats && (
            <Button size="small" type="text" icon={<PlusOutlined />}
                    onClick={() => setBibleModal({ isNew: true })}>新建设定</Button>
          )}
        </div>

        <div className="nbp-body switch-enter" key={view}>
          {/* 设定字段不完整 → 就地补齐（人物性别/年龄、剧情线节拍、时间线死线） */}
          {(view === 'bible' || view === 'plot' || view === 'timeline')
            && missing.total > 0 && (
            <div className="nbp-fillbar">
              <span className="nbp-fillbar-txt">
                字段不完整：
                {missing.chars > 0 ? `${missing.chars} 张人物卡缺性别/年龄；` : ''}
                {missing.plots > 0 ? `${missing.plots} 条剧情线缺目标/进度/节拍；` : ''}
                {missing.tls > 0 ? `${missing.tls} 条时间线缺跨度/死线；` : ''}
                补齐后页签与后续生成都会用上
              </span>
              <Button size="small" type="primary" icon={<ThunderboltOutlined />}
                      loading={fillJob?.running}
                      onClick={() => onFillBible?.()}>
                {fillJob?.running ? 'AI 补全中…' : 'AI 补全缺失字段'}
              </Button>
            </div>
          )}
          {/* ---------- 健康 ---------- */}
          {view === 'health' && (
            <div className="nbp-sec">
              <div className="nv-kpis">
                <div className="nv-kpi"><b>{stats.chapters ?? chapters.length}</b><span>章节</span></div>
                <div className="nv-kpi">
                  <b>{((stats.words
                    ?? chapters.reduce((n, c) => n + (c.word_count || 0), 0)) / 10000).toFixed(1)}</b>
                  <span>万字</span>
                </div>
                <div className="nv-kpi"><b>{stats.empty ?? '—'}</b><span>空章</span></div>
                <div className="nv-kpi"
                     title={stats.match_stale
                       ? `另有 ${stats.match_stale} 章正文改过、匹配度待重评`
                       : '正文对细纲的平均落实程度'}>
                  <b>{stats.match_avg != null ? `${stats.match_avg}%` : '—'}</b>
                  <span>匹配度{stats.match_stale ? ` · ${stats.match_stale} 章待重评` : ''}</span>
                </div>
                <div className="nv-kpi"><b>{stats.open_fb ?? '—'}</b><span>未收伏笔</span></div>
                <div className="nv-kpi"><b>{stats.issues ?? 0}</b><span>审查问题</span></div>
              </div>
              <h4>风险清单</h4>
              {risks.length ? (
                <ul className="nv-risks">
                  {risks.map((r, i) => (
                    <li key={i} className={r.level || ''}><i />{r.text}</li>
                  ))}
                </ul>
              ) : <p className="nbp-empty">暂无风险：伏笔有归宿、匹配度正常、正文都已归档</p>}
            </div>
          )}

          {/* ---------- 总纲 ---------- */}
          {view === 'synopsis' && (
            <div className="nbp-sec">
              <SynopsisView novel={novel} uid={uid} onNovelReload={onNovelReload} />
              {(novel.volumes || []).length > 0 && (
                <>
                  <h4>分卷</h4>
                  {(novel.volumes || []).map((v) => (
                    <div className="nbp-row" key={v.idx}>
                      <b>卷{v.idx} {v.title || ''}</b>
                      <span>{v.summary || '（无摘要）'}</span>
                    </div>
                  ))}
                </>
              )}
            </div>
          )}

          {/* ---------- 人设 / 剧情 / 时间线：同一套设定卡 ---------- */}
          {cats && (
            <div className="nbp-sec">
              <div className="nvb-tools">
                <SearchInput size="small" className="nvb-search"
                             placeholder="搜索设定…" value={query} maxLength={50}
                             onChange={(e) => setQuery(e.target.value)} />
              </div>
              {cats.length > 1 && (
                <div className="nvb-chips">
                  {CATEGORIES.filter((c) => cats.includes(c.value)).map((c) => (
                    <button key={c.value}
                            className={`nvb-chip${cat === c.value ? ' on' : ''}`}
                            onClick={() => setCat(c.value)}>
                      {c.label} {countOf(c.value)}
                    </button>
                  ))}
                </div>
              )}
              {suggestions && suggestions.length > 0 && (
                <div className="nvb-sugg">
                  <div className="nvb-sugg-head">AI 提炼建议（采纳后写入设定集）</div>
                  {suggestions.map((s, i) => (
                    <div key={i} className="nvb-sugg-item">
                      <div>
                        <b>{s.name}</b> <Tag>{s.category}</Tag>
                        <div className="nvb-sugg-content">{s.content}</div>
                      </div>
                      <span className="nvb-sugg-ops">
                        <button title="采纳" onClick={() => adoptSuggestion(s)}><CheckOutlined /></button>
                        <button title="忽略" onClick={() => onDismissSuggestion?.(s)}>
                          <CloseOutlined />
                        </button>
                      </span>
                    </div>
                  ))}
                </div>
              )}
              {view === 'timeline' && (
                <div className="nbp-tlsum">
                  <span>时间基准 {tlCards.length} 条 · 死线 {tlAnchors.length} 条（
                    未兑现 {tlAnchors.filter((a) => !a.done).length}）
                  </span>
                  <span>已有 {tlChapters.length} 章写回时间推进</span>
                </div>
              )}
              <p className="nvc-hint">{TAB_HINT[view]}</p>
              {view === 'timeline' && tlChapters.length > 0 && (
                <div className="nbp-tlchs">
                  {chapters.map((c, i) => (c.timeline ? (
                    <button key={c.id} type="button"
                            className={`nbp-chrow${c.id === chapter?.id ? ' on' : ''}`}
                            onClick={() => onSwitchChapter?.(c.id)}>
                      <b>第{i + 1}章 {c.title || '未命名'}</b>
                      <span>{c.timeline}</span>
                    </button>
                  ) : null))}
                </div>
              )}
              {renderCards()}
            </div>
          )}

          {/* ---------- 章纲：分卷结构 + 卷纲 + 各章预览 ---------- */}
          {view === 'outline' && (
            <VolumePlanView novel={novel} chapters={chapters} uid={uid} chapter={chapter}
                            onNovelReload={onNovelReload} onSwitchChapter={onSwitchChapter}
                            aiRunning={aiRunning} onRunAi={onRunAi}
                            planJob={planJob}
                            onPlanVolume={onPlanVolume}
                            onOpenVol={(idx) => setVolModal({ idx })} />
          )}

          {/* ---------- 细纲：就地编辑（防抖自动保存） ---------- */}
          {view === 'card' && (
            <div className="nbp-sec">
              {chapter ? (
                <>
                  <h4>第{currentNo}章 {chapter.title || '未命名'}</h4>
                  <CardForm key={`cf-${chapter.id}`}
                            chapter={chapter} characters={characters}
                            openForeshadows={openForeshadows} reinforcible={reinforcible}
                            lastTimeline={lastTimeline}
                            onRunAi={onRunAi} aiRunning={aiRunning} />
                </>
              ) : <p className="nbp-empty">先在左侧选一章</p>}
            </div>
          )}

          {/* ---------- 作者偏好 + 工作备忘（会注入每次生成） ---------- */}
          {view === 'prefs' && (
            <PrefsView uid={uid} novel={novel} onNovelReload={onNovelReload} />
          )}

          {/* ---------- 存档：审查问题 + 存档写回 ---------- */}
          {view === 'archive' && (
            <div className="nbp-sec">
              {issues && (
                <div className="nva-issues">
                  <div className="nva-sec-head">
                    一致性审查{issues.length ? `（${issues.length} 个问题）` : '：通过'}
                  </div>
                  {issues.length === 0 && (
                    <p className="nvc-hint">
                      未发现名册外人物、时间断裂、硬规则冲突、伏笔错位或细纲未落实项。
                    </p>)}
                  {issues.map((it, i) => (
                    <div key={i} className="nva-issue">
                      <Tag color="orange">{ISSUE_TYPES[it.type] || it.type}</Tag>
                      <div className="nva-issue-main">
                        <div>{it.detail}</div>
                        {it.quote && <div className="nva-quote">“{it.quote}”</div>}
                        <div className="nva-issue-ops">
                          <button disabled={aiRunning} onClick={() => onFixIssue?.(it)}>
                            <RobotOutlined /> AI 修复
                          </button>
                          <button onClick={() => onDismissIssue?.(it)}>忽略</button>
                        </div>
                      </div>
                    </div>
                  ))}
                </div>
              )}
              {archiveData ? (
                <div className="nva-diff">
                  <div className="nva-sec-head">
                    本章存档{chapter ? ` · 第${currentNo}章` : ''}（确认后写回设定集）
                  </div>
                  <div className="nva-sec"><b>事件摘要</b><p>{archiveData.summary}</p></div>
                  {archiveData.timeline && (
                    <div className="nva-sec"><b>时间推进</b><p>{archiveData.timeline}</p></div>)}
                  {(archiveData.character_updates || []).length > 0 && (
                    <div className="nva-sec"><b>人物状态变化</b>
                      {archiveData.character_updates.map((u) => (
                        <p key={u.name}>· {u.name}：{u.state}</p>))}
                    </div>)}
                  {(archiveData.new_characters || []).length > 0 && (
                    <div className="nva-sec"><b>新人物登记</b>
                      {archiveData.new_characters.map((u) => (
                        <p key={u.name}>· {u.name}：{u.desc}</p>))}
                    </div>)}
                  {(archiveData.foreshadow_planted || []).length > 0 && (
                    <div className="nva-sec"><b>埋下伏笔（第{currentNo}章）</b>
                      {archiveData.foreshadow_planted.map((u) => (
                        <p key={u.name}>
                          · {u.name}{u.strength ? `（强度 ${u.strength}/10）` : ''}：{u.content}
                        </p>))}
                    </div>)}
                  {(archiveData.foreshadow_reinforced || []).length > 0 && (
                    <div className="nva-sec"><b>强化伏笔</b>
                      {archiveData.foreshadow_reinforced.map((u) => (
                        <p key={u.name || u}>· {u.name || u}</p>))}
                    </div>)}
                  {(archiveData.foreshadow_paid || []).length > 0 && (
                    <div className="nva-sec"><b>回收伏笔（第{currentNo}章）</b>
                      {archiveData.foreshadow_paid.map((u) => (
                        <p key={u.name}>· {u.name}</p>))}
                    </div>)}
                  <Button type="primary" size="small" icon={<CheckOutlined />}
                          onClick={onApplyArchive}>确认写回设定集</Button>
                </div>
              ) : chapter && (chapter.summary || chapter.timeline || (chapter.facts || []).length) ? (
                <div className="nva-diff">
                  <div className="nva-sec-head">
                    本章存档 · 第{currentNo}章 {chapter.title || ''}（已写回设定集）
                  </div>
                  {chapter.summary && (
                    <div className="nva-sec"><b>事件摘要</b><p>{chapter.summary}</p></div>)}
                  {chapter.timeline && (
                    <div className="nva-sec"><b>时间推进</b><p>{chapter.timeline}</p></div>)}
                  {(chapter.facts || []).length > 0 && (
                    <div className="nva-sec"><b>必记事实</b>
                      <p>{chapter.facts.join('；')}</p></div>)}
                  <p className="nvc-hint">
                    人物状态与伏笔账本已并入「人设 / 剧情」页签；想重新提取就再点一次顶栏「存档」。
                  </p>
                </div>
              ) : (
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE}
                       description="写完一章后点章头「存档」，AI 会提取本章的状态变化、伏笔与摘要，供你确认写回" />
              )}
            </div>
          )}
        </div>
      </div>

      {/* 设定卡弹窗（查看 / 编辑 / 新增） */}
      <Modal open={!!bibleModal} footer={null} width={640}
             title={bibleModal?.isNew ? '新增设定' : (bibleModal?.card?.name || '设定卡')}
             onCancel={() => setBibleModal(null)}>
        {bibleModal && (bibleModal.isNew ? (
          <div className="nvb-edit nvb-edit-modal">
            <LazyInput size="small" value="" placeholder="名称（保存后可继续补全）"
                       onSave={(v) => saveNewCard({ name: v, content: '' })} />
            <LazyInput area size="small" rows={6} placeholder="基础设定……"
                       onSave={(v) => saveNewCard({ name: '', content: v })} />
            <div className="nvc-hint">先保存名称或内容即可创建；随后在卡上继续补全人物/伏笔等字段。</div>
          </div>
        ) : (
          <BibleEditForm key={bibleModal.card.id} card={bibleModal.card}
                         onSave={(patch) => patchCard(bibleModal.card.id, patch)}
                         onDelete={() => delCard(bibleModal.card.id)} />
        ))}
      </Modal>

      {/* 卷纲弹窗 */}
      <Modal open={!!volModal} footer={null} width={640} title="编辑卷纲"
             onCancel={() => setVolModal(null)}>
        {volModal && (
          <div className="nvo-vol-edit nvo-vol-edit-modal">
            <LazyInput size="small"
                       value={(novel.volumes || []).find((v) => v.idx === volModal.idx)?.title
                         || `第${volModal.idx}卷`}
                       onSave={(t) => api('PUT', `/api/novels/${uid}`, {
                         volumes: (novel.volumes || []).map(
                           (v) => (v.idx === volModal.idx ? { ...v, title: t } : v)),
                       }).then((d) => onNovelReload(d.novel))} />
            <LazyInput area size="small" rows={10}
                       value={(novel.volumes || []).find((v) => v.idx === volModal.idx)?.summary || ''}
                       placeholder="本卷摘要（可 AI 汇总）"
                       onSave={(sm) => api('PUT', `/api/novels/${uid}`, {
                         volumes: (novel.volumes || []).map(
                           (v) => (v.idx === volModal.idx ? { ...v, summary: sm } : v)),
                       }).then((d) => onNovelReload(d.novel))} />
          </div>
        )}
      </Modal>
    </Modal>
  );
}
