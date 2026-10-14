/* 搭建执行进度（左栏）：点步骤弹出可视化卡片，不在列表下堆表单。
   步骤状态由书库数据推导；会话智能体执行动作后 onChanged 刷新。 */
import React, { useEffect, useState } from 'react';
import { App as AntApp, Button, Empty, Modal, Tag } from 'antd';
import { CheckOutlined, RightOutlined, ArrowRightOutlined } from '@ant-design/icons';
import { api } from '../lib/api.js';

const STEPS = [
  { key: 1, name: '总纲', desc: '结构骨架与结局', icon: '纲' },
  { key: 2, name: '设定', desc: '人物 · 世界观 · 伏笔', icon: '设' },
  { key: 3, name: '卷纲', desc: '分卷主线', icon: '卷' },
  { key: 4, name: '细纲', desc: '章节落位', icon: '细' },
];

const CAT_LABEL = {
  character: '人物', world: '世界观', foreshadow: '伏笔',
  plotline: '剧情线', timeline: '时间线',
};

/* 设定完整度：没剧情线/没时间线、或人物缺性别年龄、剧情线缺节拍、时间线缺死线
   都算「设定没做完」——页签空着多半就是这些字段没落库 */
function bibleGaps(bible) {
  const noPlot = !bible.some((c) => c.category === 'plotline');
  const noTl = !bible.some((c) => c.category === 'timeline');
  const chars = bible.filter((c) => c.category === 'character'
    && (!(c.extras || {}).gender || !(c.extras || {}).age)).length;
  const plots = bible.filter((c) => c.category === 'plotline'
    && (!(c.extras || {}).goal || !(c.extras || {}).progress
        || !((c.extras || {}).beats || []).length)).length;
  const tls = bible.filter((c) => c.category === 'timeline'
    && (!(c.extras || {}).span
        || !((c.extras || {}).anchors || []).length)).length;
  return {
    noPlot, noTl, chars, plots, tls,
    total: chars + plots + tls + (noPlot ? 1 : 0) + (noTl ? 1 : 0),
  };
}

function stepState(key, novel, bible, chapters) {
  if (key === 1) return novel.synopsis ? 'done' : 'todo';
  if (key === 2) {
    if (!bible.length) return 'todo';
    return bibleGaps(bible).total ? 'doing' : 'done';
  }
  if (key === 3) return (novel.volumes || []).length ? 'done' : 'todo';
  return chapters.length ? 'done' : 'todo';
}

function stepMeta(key, novel, bible, chapters) {
  if (key === 1) {
    const n = (novel.synopsis || '').length;
    return n ? `总纲 ${n} 字` : '待生成';
  }
  if (key === 2) {
    if (!bible.length) return '待生成';
    const g = bibleGaps(bible);
    if (!g.total) return `设定卡 ${bible.length} · 字段齐`;
    const bits = [];
    if (g.noPlot) bits.push('缺剧情线');
    if (g.noTl) bits.push('缺时间线');
    if (g.chars) bits.push(`${g.chars} 人缺性别/年龄`);
    if (g.plots) bits.push(`${g.plots} 线缺节拍`);
    if (g.tls) bits.push(`${g.tls} 线缺死线`);
    return `设定卡 ${bible.length} · ${bits.join('、')}`;
  }
  if (key === 3) {
    const v = (novel.volumes || []).length;
    return v ? `${v} 卷` : '待生成';
  }
  return chapters.length ? `${chapters.length} 章` : '待生成';
}

/* ---------- 弹窗内容：各步骤的可视化卡片 ---------- */

function SynopsisCard({ novel, uid, onChanged, onClose }) {
  const { message } = AntApp.useApp();
  const [syn, setSyn] = useState(novel.synopsis || '');
  const [busy, setBusy] = useState(false);
  useEffect(() => { setSyn(novel.synopsis || ''); }, [novel.synopsis]);
  const save = async () => {
    setBusy(true);
    try {
      await api('PUT', `/api/novels/${uid}`, { synopsis: syn });
      message.success('总纲已保存');
      onChanged && onChanged();
    } catch (e) { message.error(e.message); }
    finally { setBusy(false); }
  };
  return (
    <div className="gpv">
      <div className="gpv-card">
        <div className="gpv-card-head">
          <span className="gpv-ico">纲</span>
          <div>
            <b>总纲</b>
            <i>全书结构骨架与结局</i>
          </div>
          <Tag color={syn ? 'green' : 'default'}>{syn ? `${syn.length} 字` : '空'}</Tag>
        </div>
        <textarea className="gpv-area" rows={14} value={syn}
                  placeholder="还没写总纲。可在右侧会话里说「起草总纲」。"
                  onChange={(e) => setSyn(e.target.value)} />
        <div className="gpv-ops">
          <Button onClick={onClose}>关闭</Button>
          <Button type="primary" loading={busy} onClick={save}>保存总纲</Button>
        </div>
      </div>
    </div>
  );
}

function BibleCards({ bible, onChanged }) {
  const { message } = AntApp.useApp();
  /* 五类都要画：只渲染人物/世界观/伏笔时，剧情线与时间线明明有数据也看不见 */
  const groups = ['character', 'world', 'plotline', 'foreshadow', 'timeline'];
  const save = async (card, patch) => {
    try {
      await api('PUT', `/api/novels/bible/${card.id}`, patch);
      onChanged && onChanged();
    } catch (e) { message.error(e.message); }
  };
  const saveExtra = (card, key, value) => {
    const v = String(value || '').trim();
    if (v === String((card.extras || {})[key] || '')) return;
    save(card, { extras: { ...(card.extras || {}), [key]: v } });
  };
  return (
    <div className="gpv">
      {groups.map((g) => {
        const rows = bible.filter((c) => c.category === g);
        return (
          <div className="gpv-group" key={g}>
            <div className="gpv-group-head">
              <b>{CAT_LABEL[g] || g}</b>
              <span>{rows.length}</span>
            </div>
            {!rows.length ? (
              <div className="gpv-empty">暂无{CAT_LABEL[g]}，可在会话里说「生成设定」</div>
            ) : (
              <div className="gpv-grid">
                {rows.map((c) => (
                  <div className="gpv-item" key={c.id}>
                    <div className="gpv-item-title">{c.name || '（未命名）'}</div>
                    <textarea className="gpv-area sm" rows={4}
                              defaultValue={c.content || ''}
                              placeholder="设定内容（失焦保存）"
                              onBlur={(e) => {
                                if (e.target.value !== (c.content || '')) {
                                  save(c, { content: e.target.value });
                                }
                              }} />
                    {g === 'world' && (
                      <input className="gpv-input"
                             defaultValue={(c.extras || {}).rules || ''}
                             placeholder="硬规则（失焦保存）"
                             onBlur={(e) => {
                               const v = e.target.value;
                               if (v !== ((c.extras || {}).rules || '')) {
                                 save(c, { extras: { ...(c.extras || {}), rules: v } });
                               }
                             }} />
                    )}
                    {g === 'character' && (
                      <div className="gpv-row">
                        <input className="gpv-input sm" placeholder="性别"
                               defaultValue={(c.extras || {}).gender || ''}
                               onBlur={(e) => saveExtra(c, 'gender', e.target.value)} />
                        <input className="gpv-input sm" placeholder="年龄"
                               defaultValue={(c.extras || {}).age || ''}
                               onBlur={(e) => saveExtra(c, 'age', e.target.value)} />
                      </div>
                    )}
                    {g === 'plotline' && (
                      <>
                        <input className="gpv-input" placeholder="这条线的终点目标（失焦保存）"
                               defaultValue={(c.extras || {}).goal || ''}
                               onBlur={(e) => saveExtra(c, 'goal', e.target.value)} />
                        <textarea className="gpv-area xs" rows={2}
                                  placeholder="起点状态 / 当前进度（失焦保存）"
                                  defaultValue={(c.extras || {}).progress || ''}
                                  onBlur={(e) => saveExtra(c, 'progress', e.target.value)} />
                        {((c.extras || {}).beats || []).length ? (
                          <div className="gpv-beats">
                            {((c.extras || {}).beats || []).slice(0, 4).map((b, i) => (
                              <span key={i}>
                                {b.at ? `${b.at} · ` : ''}{b.event}
                              </span>
                            ))}
                          </div>
                        ) : (
                          <div className="gpv-empty sm">还没有关键节拍——在作品总览用「AI 补全缺失字段」可补</div>
                        )}
                      </>
                    )}
                    {g === 'timeline' && (
                      <>
                        <input className="gpv-input" placeholder="起点、全书跨度与计时规则（失焦保存）"
                               defaultValue={(c.extras || {}).span || ''}
                               onBlur={(e) => saveExtra(c, 'span', e.target.value)} />
                        {((c.extras || {}).anchors || []).length ? (
                          <div className="gpv-beats">
                            {((c.extras || {}).anchors || []).slice(0, 5).map((a, i) => (
                              <span key={i}>
                                死线：{a.name}
                                {a.deadline ? `（${a.deadline}）` : ''}
                                {a.by_chapter ? ` 第${a.by_chapter}章前` : ''}
                                {a.done ? ' · 已兑现' : ''}
                              </span>
                            ))}
                          </div>
                        ) : (
                          <div className="gpv-empty sm">还没有死线锚点——在作品总览用「AI 补全缺失字段」可补</div>
                        )}
                      </>
                    )}
                  </div>
                ))}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

function VolumeCards({ novel, uid, onChanged, onClose }) {
  const { message } = AntApp.useApp();
  const [vols, setVols] = useState(novel.volumes || []);
  const [busy, setBusy] = useState(false);
  useEffect(() => { setVols(novel.volumes || []); }, [novel.volumes]);
  const save = async () => {
    setBusy(true);
    try {
      await api('PUT', `/api/novels/${uid}`, { volumes: vols });
      message.success('卷纲已保存');
      onChanged && onChanged();
    } catch (e) { message.error(e.message); }
    finally { setBusy(false); }
  };
  return (
    <div className="gpv">
      {!vols.length ? (
        <Empty description="还没有卷纲，可在会话里说「生成卷纲」" />
      ) : (
        <div className="gpv-grid">
          {vols.map((v, i) => (
            <div className="gpv-item" key={i}>
              <div className="gpv-item-title">
                <span className="gpv-idx">{i + 1}</span>
                <input className="gpv-input title"
                       value={v.title || ''}
                       placeholder="卷名"
                       onChange={(e) => setVols((old) => old.map(
                         (x, j) => (j === i ? { ...x, title: e.target.value } : x)))} />
              </div>
              <textarea className="gpv-area sm" rows={5}
                        value={v.summary || ''}
                        placeholder="本卷主线"
                        onChange={(e) => setVols((old) => old.map(
                          (x, j) => (j === i ? { ...x, summary: e.target.value } : x)))} />
            </div>
          ))}
        </div>
      )}
      <div className="gpv-ops">
        <Button onClick={onClose}>关闭</Button>
        <Button type="primary" loading={busy} disabled={!vols.length}
                onClick={save}>保存卷纲</Button>
      </div>
    </div>
  );
}

function ChapterCards({ chapters, onChanged }) {
  const { message } = AntApp.useApp();
  const save = async (ch, patch) => {
    try {
      await api('PUT', `/api/novels/chapters/${ch.id}`, patch);
      onChanged && onChanged();
    } catch (e) { message.error(e.message); }
  };
  return (
    <div className="gpv">
      {!chapters.length ? (
        <Empty description="还没有章节，可在会话里说「写第一章」" />
      ) : (
        <div className="gpv-grid">
          {chapters.map((ch, i) => (
            <div className="gpv-item" key={ch.id}>
              <div className="gpv-item-title">
                <span className="gpv-idx">{i + 1}</span>
                <input className="gpv-input title"
                       defaultValue={ch.title || ''}
                       maxLength={200} placeholder="章名"
                       onBlur={(e) => {
                         const t = e.target.value.trim();
                         if (t && t !== ch.title) save(ch, { title: t });
                       }} />
                <Tag>{ch.word_count || 0} 字</Tag>
              </div>
              <textarea className="gpv-area sm" rows={3}
                        defaultValue={ch.outline || ''}
                        maxLength={500} placeholder="章纲（失焦保存）"
                        onBlur={(e) => {
                          if (e.target.value !== (ch.outline || '')) {
                            save(ch, { outline: e.target.value });
                          }
                        }} />
            </div>
          ))}
        </div>
      )}
    </div>
  );
}

export default function GenesisProgress({ uid, novel, bible, chapters,
                                         onChanged, onGoWorkspace }) {
  const [open, setOpen] = useState(null);   // 弹窗中的步骤 key

  const step = STEPS.find((s) => s.key === open);
  const doneCount = STEPS.filter(
    (s) => stepState(s.key, novel, bible, chapters) === 'done').length;
  const pct = Math.round((doneCount / STEPS.length) * 100);
  return (
    <>
      <div className="gp">
        <div className="gp-head">
          <div className="gp-title">执行进度</div>
          <span className="gp-count">{doneCount}/{STEPS.length} 完成</span>
        </div>
        <div className="gp-bar" title={`已完成 ${doneCount}/${STEPS.length} 步`}>
          <i style={{ width: `${pct}%` }} />
        </div>
        <div className="gp-list">
          {STEPS.map((s) => {
            const state = stepState(s.key, novel, bible, chapters);
            const meta = stepMeta(s.key, novel, bible, chapters);
            const warn = state === 'doing' || /缺/.test(meta);
            return (
              <button type="button" key={s.key}
                      className={`gp-step ${state}`}
                      onClick={() => setOpen(s.key)}>
                <span className={`gp-dot ${state}`}>
                  {state === 'done' ? <CheckOutlined /> : s.key}
                </span>
                <span className="gp-step-txt">
                  <b>{s.name}</b>
                  <i>{s.desc}</i>
                </span>
                <span className="gp-step-act">
                  <span className={`gp-todo${warn ? ' warn' : ''}${state === 'done' ? ' ok' : ''}`}>
                    {meta}
                  </span>
                  <RightOutlined />
                </span>
              </button>
            );
          })}
        </div>
        {/* 骨架搭完必须给明确的下一步：没有这个按钮，用户会卡在向导页
            不知道去哪（4/4 完成却找不到入口，体验上等于流程没结束）。 */}
        <div className="gp-cta">
          <span className="gp-cta-hint">
            {doneCount === STEPS.length
              ? '骨架齐了：开始写正文吧——右栏直接说「写第 1 章」也行'
              : '也可以先去写作台，剩的步骤右栏对话里随时能补'}
          </span>
          <Button type={doneCount === STEPS.length ? 'primary' : 'default'}
                  size="small" icon={<ArrowRightOutlined />}
                  onClick={() => onGoWorkspace?.()}>
            进入写作台
          </Button>
        </div>
      </div>

      <Modal
        open={!!step}
        title={step ? `${step.name} · ${step.desc}` : ''}
        width={step?.key === 1 ? 720 : 880}
        footer={null}
        onCancel={() => setOpen(null)}
        destroyOnClose
      >
        {step?.key === 1 && (
          <SynopsisCard novel={novel} uid={uid} onChanged={onChanged}
                        onClose={() => setOpen(null)} />
        )}
        {step?.key === 2 && <BibleCards bible={bible} onChanged={onChanged} />}
        {step?.key === 3 && (
          <VolumeCards novel={novel} uid={uid} onChanged={onChanged}
                       onClose={() => setOpen(null)} />
        )}
        {step?.key === 4 && (
          <ChapterCards chapters={chapters} onChanged={onChanged} />
        )}
      </Modal>
    </>
  );
}
