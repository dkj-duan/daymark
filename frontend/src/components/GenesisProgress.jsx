/* 搭建执行进度（左栏）：AI 执行到哪一步 + 每步产物可直接修改。
   步骤状态由书库数据推导；会话智能体执行动作后 onChanged 刷新。 */
import React, { useEffect, useState } from 'react';
import { App as AntApp, Button } from 'antd';
import {
  CheckOutlined, DownOutlined, EditOutlined, RightOutlined,
} from '@ant-design/icons';
import { api } from '../api.js';

const STEPS = [
  { key: 1, name: '总纲', desc: '结构骨架与结局' },
  { key: 2, name: '设定', desc: '人物 · 世界观 · 伏笔' },
  { key: 3, name: '卷纲', desc: '分卷主线' },
  { key: 4, name: '细纲', desc: '章节落位' },
];

function stepState(key, novel, bible, chapters) {
  if (key === 1) return novel.synopsis ? 'done' : 'todo';
  if (key === 2) return bible.length ? 'done' : 'todo';
  if (key === 3) return (novel.volumes || []).length ? 'done' : 'todo';
  return chapters.length ? 'done' : 'todo';
}

export default function GenesisProgress({ uid, novel, bible, chapters,
                                         onChanged }) {
  const { message } = AntApp.useApp();
  const [open, setOpen] = useState(null);   // 展开编辑的步骤
  const [syn, setSyn] = useState('');
  const [vols, setVols] = useState([]);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    setSyn(novel.synopsis || '');
    setVols(novel.volumes || []);
  }, [novel.synopsis, novel.volumes]);

  const saveSyn = async () => {
    setBusy(true);
    try {
      await api('PUT', `/api/novels/${uid}`, { synopsis: syn });
      message.success('总纲已保存');
      onChanged && onChanged();
    } catch (e) { message.error(e.message); }
    finally { setBusy(false); }
  };

  const saveVols = async () => {
    setBusy(true);
    try {
      await api('PUT', `/api/novels/${uid}`, { volumes: vols });
      message.success('卷纲已保存');
      onChanged && onChanged();
    } catch (e) { message.error(e.message); }
    finally { setBusy(false); }
  };

  const saveBibleCard = async (card, patch) => {
    try {
      await api('PUT', `/api/novels/bible/${card.id}`, patch);
      onChanged && onChanged();
    } catch (e) { message.error(e.message); }
  };

  const saveChapter = async (ch, patch) => {
    try {
      await api('PUT', `/api/novels/chapters/${ch.id}`, patch);
      onChanged && onChanged();
    } catch (e) { message.error(e.message); }
  };

  const bibleGroups = [
    { key: 'character', label: '人物' },
    { key: 'world', label: '世界观' },
    { key: 'foreshadow', label: '伏笔' },
  ];

  return (
    <div className="gp">
      <div className="gp-title">执行进度</div>
      <div className="gp-list">
        {STEPS.map((s) => {
          const state = stepState(s.key, novel, bible, chapters);
          const expanded = open === s.key;
          return (
            <div className={`gp-step${expanded ? ' open' : ''}`} key={s.key}>
              <button type="button" className="gp-step-head"
                      onClick={() => setOpen(expanded ? null : s.key)}>
                <span className={`gp-dot ${state}`}>
                  {state === 'done' ? <CheckOutlined /> : s.key}
                </span>
                <span className="gp-step-txt">
                  <b>{s.name}</b>
                  <i>{s.desc}</i>
                </span>
                <span className="gp-step-act">
                  {state === 'done' ? (expanded ? <DownOutlined /> : <RightOutlined />)
                    : <span className="gp-todo">待生成</span>}
                </span>
              </button>

              {expanded && s.key === 1 && (
                <div className="gp-body">
                  <textarea className="nwc-area" rows={12} value={syn}
                            onChange={(e) => setSyn(e.target.value)} />
                  <div className="gp-ops">
                    <Button size="small" type="primary" loading={busy}
                            onClick={saveSyn}>保存总纲</Button>
                  </div>
                </div>
              )}

              {expanded && s.key === 2 && (
                <div className="gp-body">
                  {!bible.length && <div className="gp-empty">还没有设定，先在右侧会话里说「生成设定」</div>}
                  {bibleGroups.map((g) => {
                    const rows = bible.filter((c) => c.category === g.key);
                    if (!rows.length) return null;
                    return (
                      <div className="gp-sec" key={g.key}>
                        <div className="gp-sec-head">{g.label}</div>
                        {rows.map((c) => (
                          <details className="gp-bcard" key={c.id}>
                            <summary>{c.name || '（未命名）'}</summary>
                            <textarea className="nwc-area" rows={3}
                                      defaultValue={c.content || ''}
                                      placeholder="设定内容"
                                      onBlur={(e) => {
                                        if (e.target.value !== (c.content || '')) {
                                          saveBibleCard(c, { content: e.target.value });
                                        }
                                      }} />
                            {g.key === 'world' && (
                              <textarea className="nwc-area" rows={2}
                                        defaultValue={(c.extras || {}).rules || ''}
                                        placeholder="硬规则（失焦保存）"
                                        onBlur={(e) => {
                                          const v = e.target.value;
                                          if (v !== ((c.extras || {}).rules || '')) {
                                            saveBibleCard(c, {
                                              extras: { ...(c.extras || {}), rules: v },
                                            });
                                          }
                                        }} />
                            )}
                          </details>
                        ))}
                      </div>
                    );
                  })}
                </div>
              )}

              {expanded && s.key === 3 && (
                <div className="gp-body">
                  {!vols.length && <div className="gp-empty">还没有卷纲</div>}
                  {vols.map((v, i) => (
                    <div className="gp-vol" key={i}>
                      <input className="nwc-in-sm" value={v.title || ''}
                             placeholder="卷名"
                             onChange={(e) => setVols((old) => old.map(
                               (x, j) => (j === i ? { ...x, title: e.target.value } : x)))} />
                      <textarea className="nwc-area" rows={2}
                                value={v.summary || ''}
                                placeholder="本卷主线（失焦保存全部卷）"
                                onChange={(e) => setVols((old) => old.map(
                                  (x, j) => (j === i ? { ...x, summary: e.target.value } : x)))} />
                    </div>
                  ))}
                  {vols.length > 0 && (
                    <div className="gp-ops">
                      <Button size="small" type="primary" loading={busy}
                              onClick={saveVols}>保存卷纲</Button>
                    </div>
                  )}
                </div>
              )}

              {expanded && s.key === 4 && (
                <div className="gp-body">
                  {!chapters.length && <div className="gp-empty">还没有章节</div>}
                  {chapters.map((ch) => (
                    <div className="gp-chrow" key={ch.id}>
                      <input className="nwc-in-title" defaultValue={ch.title}
                             maxLength={200} placeholder="章名"
                             onBlur={(e) => {
                               const t = e.target.value.trim();
                               if (t && t !== ch.title) saveChapter(ch, { title: t });
                             }} />
                      <input className="nwc-in-outline" defaultValue={ch.outline || ''}
                             maxLength={500} placeholder="章纲"
                             onBlur={(e) => {
                               if (e.target.value !== (ch.outline || '')) {
                                 saveChapter(ch, { outline: e.target.value });
                               }
                             }} />
                    </div>
                  ))}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </div>
  );
}
