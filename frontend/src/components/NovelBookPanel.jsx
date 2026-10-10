/* 作品总览面板：总纲/人设/剧情/章纲/细纲/存档 的统一阅读视图（新版）。
   点左栏「作品总览」入口打开——先看内容，要深改再点「去编辑」进旧抽屉。 */
import React, { useEffect, useState } from 'react';
import { Modal, Tag } from 'antd';

const TABS = [
  ['health', '健康'], ['synopsis', '总纲'], ['bible', '人设'],
  ['plot', '剧情'], ['timeline', '时间线'], ['outline', '章纲'],
  ['card', '细纲'], ['archive', '存档'],
];
const EDIT_TAB = {
  health: 'overview', synopsis: 'outline', bible: 'bible', plot: 'bible',
  timeline: 'bible', outline: 'outline', card: 'card', archive: 'archive',
};
const FB_STAGE = {
  candidate: { text: '候选', color: 'purple' },
  planned: { text: '规划中', color: 'default' },
  planted: { text: '已埋设', color: 'gold' },
  reinforced: { text: '已强化', color: 'blue' },
  paid: { text: '已回收', color: 'green' },
};

export default function NovelBookPanel({
  open, tab, novel = {}, chapters = [], bible = [], chapter = null,
  currentNo = 0, health = null, onClose, onEdit, onSwitchChapter,
}) {
  const [view, setView] = useState(tab || 'health');
  useEffect(() => { if (open && tab) setView(tab); }, [open, tab]);

  const chars = bible.filter((c) => c.category === 'character');
  const worlds = bible.filter((c) => c.category === 'world');
  const plots = bible.filter((c) => c.category === 'plotline');
  const fos = bible.filter((c) => c.category === 'foreshadow');
  const tls = bible.filter((c) => c.category === 'timeline');
  const card = chapter?.card || {};
  /* 时间死线是扁平表（timeline 卡 extras.anchors），按卡归拢好渲染 */
  const tlCards = tls.map((c) => ({
    card: c,
    anchors: ((c.extras || {}).anchors || []).filter((a) => a && a.name),
  }));
  const tlCount = tlCards.reduce((n, t) => n + t.anchors.length, 0);
  const tlChapters = chapters.filter((c) => c.timeline);

  return (
    <Modal open={open} width={760} footer={null} onCancel={onClose}
           title={`作品总览 · ${novel.title || '未命名'}`} destroyOnClose>
      <div className="nbp">
        <div className="nbp-tabs">
          {TABS.map(([k, l]) => (
            <button key={k} type="button" className={view === k ? 'on' : ''}
                    onClick={() => setView(k)}>{l}</button>
          ))}
          <span className="nbp-spacer" />
          <button type="button" className="nbp-edit"
                  onClick={() => onEdit?.(EDIT_TAB[view] || 'overview')}>
            去编辑 ›
          </button>
        </div>

        <div className="nbp-body">
          {view === 'health' && (
            <div className="nbp-sec">
              <div className="nbp-stats">
                <span><b>{health?.stats?.chapters ?? chapters.length}</b>章</span>
                <span><b>{((health?.stats?.words
                  ?? chapters.reduce((n, c) => n + (c.word_count || 0), 0))
                  || 0).toLocaleString()}</b>字</span>
                <span><b>{health?.stats?.match_avg ?? '—'}</b>细纲匹配</span>
                <span><b>{health?.stats?.issues ?? 0}</b>待处理问题</span>
              </div>
              <h4>风险清单</h4>
              {(health?.risks || []).length ? (
                <ul className="nbp-risks">
                  {(health.risks).map((r, i) => (
                    <li key={i} className={r.level || ''}>{r.text}</li>
                  ))}
                </ul>
              ) : <p className="nbp-empty">暂无风险，一切正常</p>}
            </div>
          )}

          {view === 'synopsis' && (
            <div className="nbp-sec">
              <h4>总纲</h4>
              <div className="nbp-text">
                {novel.synopsis || '还没有总纲——在对话里说「生成大纲」。'}
              </div>
              {(novel.volumes || []).length > 0 && (
                <>
                  <h4>分卷</h4>
                  {(novel.volumes || []).map((v) => (
                    <div className="nbp-row" key={v.idx}>
                      <b>卷{v.idx} {v.title || ''}</b>
                      <span>{v.summary || ''}</span>
                    </div>
                  ))}
                </>
              )}
            </div>
          )}

          {view === 'bible' && (
            <div className="nbp-sec">
              <h4>人物（{chars.length}）</h4>
              {chars.length ? chars.map((c) => (
                <div className="nbp-row" key={c.id}>
                  <b>{c.name}
                    {(c.extras || {}).role && <Tag>{c.extras.role}</Tag>}
                    {(c.extras || {}).aliases?.length > 0 && (
                      <em>别名：{c.extras.aliases.join('、')}</em>)}
                  </b>
                  <span>{c.content || ''}</span>
                  {(c.extras || {}).state && (
                    <i>当前状态：{c.extras.state}</i>)}
                </div>
              )) : <p className="nbp-empty">还没有人物卡</p>}
              <h4>世界观（{worlds.length}）</h4>
              {worlds.length ? worlds.map((c) => (
                <div className="nbp-row" key={c.id}>
                  <b>{c.name}</b>
                  <span>{c.content || ''}</span>
                  {(c.extras || {}).rules && (
                    <i>硬规则：{c.extras.rules}</i>)}
                </div>
              )) : <p className="nbp-empty">还没有世界观设定</p>}
            </div>
          )}

          {view === 'plot' && (
            <div className="nbp-sec">
              <h4>剧情线（{plots.length}）</h4>
              {plots.length ? plots.map((c) => (
                <div className="nbp-row" key={c.id}>
                  <b>{c.name}</b>
                  <span>{c.content || ''}</span>
                  <i>进度：{(c.extras || {}).progress || '未记录'}</i>
                </div>
              )) : <p className="nbp-empty">还没有剧情线——说「补全剧情线」</p>}
              <h4>伏笔账本（{fos.length}）</h4>
              {fos.length ? fos.map((c) => {
                const ex = c.extras || {};
                const st = FB_STAGE[ex.status] || FB_STAGE.planned;
                return (
                  <div className="nbp-row" key={c.id}>
                    <b>【{ex.fb || 'FB?'}】{c.name}
                      <Tag color={st.color}>{st.text}</Tag>
                      <em>强度 {ex.strength ?? 5}/10</em>
                    </b>
                    <span>{c.content || ''}</span>
                    {(ex.planted_ch || ex.candidate_ch) && (
                      <i>埋于第{ex.planted_ch || ex.candidate_ch}章</i>)}
                  </div>
                );
              }) : <p className="nbp-empty">伏笔账本为空</p>}
            </div>
          )}

          {view === 'timeline' && (
            <div className="nbp-sec">
              <h4>时间基准与死线（{tlCount} 条死线）</h4>
              {tlCards.length ? tlCards.map(({ card: c, anchors }) => (
                <div className="nbp-row" key={c.id}>
                  <b>{c.name}
                    {anchors.length > 0 && <em>{anchors.length} 条死线</em>}
                  </b>
                  <span>{c.content || '（无描述）'}</span>
                  {anchors.map((a, i) => (
                    <i key={i} className={`nbp-anchor${a.done ? ' done' : ''}`}>
                      {a.done ? '已兑现' : '未兑现'} · {a.name}
                      {a.deadline ? `｜期限：${a.deadline}` : ''}
                      {a.by_chapter ? `｜第 ${a.by_chapter} 章前必须兑现` : ''}
                    </i>
                  ))}
                </div>
              )) : (
                <p className="nbp-empty">
                  还没有时间线——在对话里说「补全设定集」，人物/世界观/剧情线/时间基准一次生成
                </p>
              )}
              <h4>章节时间推进（{tlChapters.length} 章有记录）</h4>
              {tlChapters.length ? chapters.map((c, i) => (c.timeline ? (
                <button key={c.id} type="button"
                        className={`nbp-chrow${c.id === chapter?.id ? ' on' : ''}`}
                        onClick={() => onSwitchChapter?.(c.id)}>
                  <b>第{i + 1}章 {c.title || '未命名'}</b>
                  <span>{c.timeline}</span>
                </button>
              ) : null)) : (
                <p className="nbp-empty">还没有章节时间记录——存档时会写回本章时间推进</p>
              )}
            </div>
          )}

          {view === 'outline' && (
            <div className="nbp-sec">
              <h4>章纲（{chapters.length} 章）</h4>
              {chapters.map((c, i) => (
                <button key={c.id} type="button"
                        className={`nbp-chrow${c.id === chapter?.id ? ' on' : ''}`}
                        onClick={() => onSwitchChapter?.(c.id)}>
                  <b>第{i + 1}章 {c.title || '未命名'}</b>
                  <span>{c.outline || '（无章纲）'}</span>
                </button>
              ))}
            </div>
          )}

          {view === 'card' && (
            <div className="nbp-sec">
              <h4>细纲 · {chapter
                ? `第${currentNo}章 ${chapter.title || ''}` : '未选择章节'}</h4>
              {chapter ? (
                <div className="nbp-row">
                  <b>章纲</b>
                  <span>{card.outline || chapter.outline || '（未填）'}</span>
                  <b>冲突 / 转折</b>
                  <span>{card.conflict || '（未填）'}
                    {card.turn ? `（转折：${card.turn}）` : ''}</span>
                  <b>出场人物</b>
                  <span>{(card.characters || []).join('、') || '（未填）'}</span>
                  <b>场景 / 时间地点</b>
                  <span>{[card.scene, card.time_place].filter(Boolean)
                    .join(' · ') || '（未填）'}</span>
                  <b>悬念 / 字数</b>
                  <span>{card.suspense ?? '—'}/10 · 目标 {card.target_words || '—'} 字</span>
                  {(card.beats || []).length > 0 && (
                    <>
                      <b>逐拍施工表</b>
                      <span>{card.beats.map((b, i) => (
                        `拍${i + 1}：${b.desc || ''}${b.words ? `（约${b.words}字）` : ''}`
                      )).join('\n')}</span>
                    </>
                  )}
                </div>
              ) : <p className="nbp-empty">先在左侧选一章</p>}
            </div>
          )}

          {view === 'archive' && (
            <div className="nbp-sec">
              <h4>存档 · {chapter
                ? `第${currentNo}章 ${chapter.title || ''}` : '未选择章节'}</h4>
              {chapter?.summary
                ? <div className="nbp-text">{chapter.summary}</div>
                : <p className="nbp-empty">本章还没有存档摘要</p>}
              {chapter?.timeline && (
                <div className="nbp-row"><b>时间推进</b>
                  <span>{chapter.timeline}</span></div>)}
              {(chapter?.facts || []).length > 0 && (
                <div className="nbp-row"><b>必记事实</b>
                  <span>{chapter.facts.join('；')}</span></div>)}
              <div className="nbp-row">
                <b>审查结论</b>
                <span>{chapter?.issues == null
                  ? '本章未审查'
                  : chapter.issues.length
                    ? `${chapter.issues.length} 个问题待处理`
                    : '审查通过'}</span>
              </div>
            </div>
          )}
        </div>
      </div>
    </Modal>
  );
}
