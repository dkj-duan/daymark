/* 搭建执行进度（左栏）：点步骤弹出可视化卡片，不在列表下堆表单。
   步骤状态由书库数据推导；会话智能体执行动作后 onChanged 刷新。 */
import React, { useEffect, useState } from 'react';
import { App as AntApp, Button, Empty, Modal, Tag } from 'antd';
import { CheckOutlined, RightOutlined } from '@ant-design/icons';
import { api } from '../api.js';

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

function stepState(key, novel, bible, chapters) {
  if (key === 1) return novel.synopsis ? 'done' : 'todo';
  if (key === 2) return bible.length ? 'done' : 'todo';
  if (key === 3) return (novel.volumes || []).length ? 'done' : 'todo';
  return chapters.length ? 'done' : 'todo';
}

function stepMeta(key, novel, bible, chapters) {
  if (key === 1) {
    const n = (novel.synopsis || '').length;
    return n ? `总纲 ${n} 字` : '待生成';
  }
  if (key === 2) return bible.length ? `设定卡 ${bible.length}` : '待生成';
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
  const groups = ['character', 'world', 'foreshadow'];
  const save = async (card, patch) => {
    try {
      await api('PUT', `/api/novels/bible/${card.id}`, patch);
      onChanged && onChanged();
    } catch (e) { message.error(e.message); }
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
                                         onChanged }) {
  const [open, setOpen] = useState(null);   // 弹窗中的步骤 key

  const step = STEPS.find((s) => s.key === open);
  return (
    <>
      <div className="gp">
        <div className="gp-title">执行进度</div>
        <div className="gp-list">
          {STEPS.map((s) => {
            const state = stepState(s.key, novel, bible, chapters);
            return (
              <button type="button" key={s.key}
                      className={`gp-step${state === 'done' ? ' done' : ''}`}
                      onClick={() => setOpen(s.key)}>
                <span className={`gp-dot ${state}`}>
                  {state === 'done' ? <CheckOutlined /> : s.key}
                </span>
                <span className="gp-step-txt">
                  <b>{s.name}</b>
                  <i>{s.desc}</i>
                </span>
                <span className="gp-step-act">
                  <span className="gp-todo">
                    {stepMeta(s.key, novel, bible, chapters)}
                  </span>
                  <RightOutlined />
                </span>
              </button>
            );
          })}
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
