/* 对话式搭建向导（Codex 风）：立意 → 总纲 → 设定 → 卷纲 → 细纲。
   每阶段：AI 思考流 + 工具调用轨迹 + 成果卡（可编辑）→ 确认进下一阶段。
   底部指令输入可带要求重新起草当前阶段。 */
import React, { useEffect, useRef, useState } from 'react';
import { App as AntApp, Button } from 'antd';
import {
  CheckOutlined, EditOutlined, LoadingOutlined, PlusOutlined, ReloadOutlined,
  SendOutlined, StopOutlined, DeleteOutlined, RightOutlined,
} from '@ant-design/icons';
import { api } from '../api.js';
import { STYLE_PRESETS, LENGTH_PRESETS } from '../novelPresets.js';

const STAGE_NAMES = ['立意', '总纲', '设定', '卷纲', '细纲'];
const STAGE_DESCS = ['一句话创意', '结构总纲', '人物·世界观·伏笔', '分卷主线', '章节落位'];

function tryJson(text) {
  if (!text) return null;
  const t = String(text).trim();
  const fence = t.match(/```(?:json)?\s*([\s\S]*?)\s*```/);
  const cands = [];
  if (fence) cands.push(fence[1]);
  const start = t.indexOf('{');
  if (start >= 0) {
    let depth = 0; let inStr = false; let esc = false;
    for (let i = start; i < t.length; i += 1) {
      const ch = t[i];
      if (inStr) {
        if (esc) esc = false;
        else if (ch === '\\') esc = true;
        else if (ch === '"') inStr = false;
        continue;
      }
      if (ch === '"') inStr = true;
      else if (ch === '{') depth += 1;
      else if (ch === '}') {
        depth -= 1;
        if (depth === 0) { cands.push(t.slice(start, i + 1)); break; }
      }
    }
  } else if (t.startsWith('[')) cands.push(t);
  for (const c of cands) {
    try { return JSON.parse(c); } catch { /* next */ }
  }
  return null;
}

function deriveStage(novel, bible, chapters) {
  if (!novel.style) return 0;
  if (!novel.synopsis) return 1;
  if (!bible.length) return 2;
  if (!(novel.volumes || []).length) return 3;
  if (!chapters.length) return 4;
  return 5;
}

/* 工具调用：紧凑胶囊（悬停看参数），像聊天工具里的「已用工具」标签 */
export function ToolRows({ events }) {
  if (!events || !events.length) return null;
  return (
    <div className="nwc-tchips">
      {events.map((ev, i) => {
        const raw = `${ev.name}\n${ev.args_brief || ''}${ev.ok ? '' : `\n${ev.result_preview || ''}`}`;
        // 动作名被误当工具：给人话提示，不是模型栈
        const tip = /未知工具/.test(raw) && /actions/.test(raw)
          ? `${ev.name} 是动作不是工具——已自动纠正，改写进 actions 执行`
          : raw;
        return (
          <span key={`${ev.tool_call_id || ''}-${i}`}
                className={`nwc-tchip${ev.ok ? '' : ' err'}`}
                title={tip}>
            <i>{ev.write ? '✍' : '⚡'}</i>
            {ev.name}
            <em>{ev.cached ? '缓存 · ' : ''}{ev.ok ? '✓' : '✗'} {ev.ms}ms</em>
          </span>
        );
      })}
    </div>
  );
}

/* 思考过程：无框、左侧细线，流式时展开、结束自动收成一行 */
export function ThinkBlock({ text, live = false }) {
  const [open, setOpen] = useState(live);
  useEffect(() => { if (live) setOpen(true); }, [live]);
  if (!text) return null;
  return (
    <div className={`nwc-think${open ? ' open' : ''}`}>
      <button className="nwc-think-head" onClick={() => setOpen((o) => !o)}>
        <span className="nwc-think-dot" />
        {live ? '思考中' : '思考过程'}
        <span className="nwc-think-chev">{open ? '收起' : '展开'}</span>
      </button>
      {open && <div className="nwc-think-body">{text}</div>}
    </div>
  );
}

export default function NovelChatGenesis({
  uid, novel, bible, chapters, genre,
  onDone, onSkip, backLabel = '跳过，手动搭建',
}) {
  const { message } = AntApp.useApp();
  const [stage, setStage] = useState(() => deriveStage(novel, bible, chapters));
  const [msgs, setMsgs] = useState(() => [{
    kind: 'ai',
    text: '我先出稿，你改到满意再点「确认」，我们按五个阶段把框架搭起来：'
      + '立意 → 总纲 → 设定 → 卷纲 → 细纲。下面随时可以提要求让我重写当前阶段。',
  }]);
  const [drafts, setDrafts] = useState({
    synopsis: null, bible: null, volumes: null, chapters: null,
  });
  const [busy, setBusy] = useState(null);
  const [liveThink, setLiveThink] = useState('');
  const [liveTools, setLiveTools] = useState([]);
  const [input, setInput] = useState('');
  const [edit, setEdit] = useState({});
  const [volProg, setVolProg] = useState('');
  const stopRef = useRef(false);
  const streamRef = useRef(null);

  const [premise, setPremise] = useState('');
  const [style, setStyle] = useState(novel.style || 'fanqie');
  const [lengthType, setLengthType] = useState(novel.length_type || 'medium');

  useEffect(() => {
    const el = streamRef.current;
    if (el) el.scrollTop = el.scrollHeight;
  }, [msgs, busy, stage, volProg, liveThink, liveTools]);

  const push = (m) => setMsgs((old) => [...old, m]);
  const confirmed = (s) => s < stage;

  /* ---------- 单步 AI job：流式拉取正文/思考/工具事件 ---------- */
  const runJob = async (action, prompt, label) => {
    stopRef.current = false;
    setLiveThink('');
    setLiveTools([]);
    setBusy({ stage, label });
    try {
      const r0 = await api('POST', '/api/novels/ai', {
        action, novel_uid: uid,
        prompt: String(prompt || '').slice(0, 2000),
      });
      let last = { text: '', reasoning: '', events: [] };
      for (;;) {
        if (stopRef.current) throw new Error('已停止');
        await new Promise((r) => { setTimeout(r, 400); });
        const r = await api('GET',
          `/api/ai/chat/result?job_id=${encodeURIComponent(r0.job_id)}`);
        last = { text: r.text || '', reasoning: r.reasoning || '',
                 events: r.events || [] };
        setLiveThink(last.reasoning);
        setLiveTools(last.events);
        if (r.done) {
          if (r.error) throw new Error(r.error);
          return last;
        }
      }
    } finally {
      setBusy(null);
      setLiveThink('');
      setLiveTools([]);
    }
  };

  const planVolume = async (volIdx) => {
    await api('POST', `/api/novels/${uid}/plan-volume`,
      { volume_idx: volIdx, count: 12 });
    for (;;) {
      if (stopRef.current) throw new Error('已停止');
      await new Promise((r) => { setTimeout(r, 900); });
      const st = await api('GET', `/api/novels/${uid}/gen-status`);
      if (st.done) {
        if (st.error) throw new Error(st.error);
        return;
      }
    }
  };

  /* ---------- 各阶段生成 ---------- */
  const startStage = async (s, prompt = '', forcedVols = null) => {
    try {
      if (s === 1) {
        push({ kind: 'ai', stage: 1, tag: '总纲',
          text: '起草【总纲】：结构骨架（按篇幅自适应，不硬套三幕）、主角弧光与结局走向。' });
        const out = await runJob('synopsis_draft', prompt, '起草总纲');
        setDrafts((d) => ({ ...d, synopsis: out.text }));
        push({ kind: 'ai', stage: 1, tag: '总纲', text: '总纲初稿好了，看看哪里要调？',
          think: out.reasoning, tools: out.events });
        push({ kind: 'card', stage: 1 });
      } else if (s === 2) {
        push({ kind: 'ai', stage: 2, tag: '设定',
          text: '总纲没问题，接着生成【设定集】：人物（含驱动力）、世界观与长线伏笔。' });
        const out = await runJob('bible_from_synopsis', prompt, '生成设定');
        const data = tryJson(out.text);
        if (!data || (!data.characters && !data.worlds)) {
          throw new Error('设定生成解析失败，点重新生成再试');
        }
        let fb = Array.isArray(data.foreshadows) ? data.foreshadows : [];
        if (!fb.length) {
          push({ kind: 'ai', stage: 2, tag: '伏笔',
            text: '设定里没有排伏笔，我再跑一趟【长线伏笔规划】…' });
          const fbOut = await runJob('foreshadow_plan', '', '规划伏笔');
          const fbData = tryJson(fbOut.text);
          fb = (fbData && fbData.foreshadows) || [];
          push({ kind: 'ai', stage: 2, tag: '伏笔', text: '伏笔账本排好了。',
            think: fbOut.reasoning, tools: fbOut.events });
        }
        setDrafts((d) => ({ ...d, bible: {
          characters: data.characters || [],
          worlds: data.worlds || [],
          foreshadows: fb,
        } }));
        push({ kind: 'ai', stage: 2, tag: '设定', text: '设定集初稿：都可以增删改，确认后写入。',
          think: out.reasoning, tools: out.events });
        push({ kind: 'card', stage: 2 });
      } else if (s === 3) {
        push({ kind: 'ai', stage: 3, tag: '卷纲',
          text: '生成【分卷大纲】：每卷主线、升级节奏与伏笔推进。' });
        const out = await runJob('book_plan', prompt, '生成卷纲');
        const data = tryJson(out.text);
        if (!data || !Array.isArray(data.volumes) || !data.volumes.length) {
          throw new Error('卷纲解析失败，点重新生成再试');
        }
        setDrafts((d) => ({ ...d, volumes: data.volumes }));
        push({ kind: 'ai', stage: 3, tag: '卷纲', text: '卷纲初稿：确认后进入细纲阶段。',
          think: out.reasoning, tools: out.events });
        push({ kind: 'card', stage: 3 });
      } else if (s === 4) {
        setStage(4);
        const vols = (forcedVols && forcedVols.length) ? forcedVols
          : (novel.volumes || []).length ? novel.volumes
            : [{ idx: 1, title: '第一卷' }];
        const existing = new Set((chapters || []).map((c) => c.volume_idx));
        setBusy({ stage: 4, label: '生成章节细纲' });
        try {
          for (const v of vols) {
            const vIdx = Number(v.idx) || 1;
            if (existing.has(vIdx)) continue;
            if (stopRef.current) throw new Error('已停止');
            setVolProg(`正在生成第 ${vIdx} 卷《${v.title || ''}》的章节细纲…`);
            await planVolume(vIdx);
          }
        } finally {
          setVolProg('');
          setBusy(null);
        }
        const d = await api('GET', `/api/novels/${uid}`);
        setDrafts((dr) => ({ ...dr, chapters: d.chapters || [] }));
        push({ kind: 'ai', stage: 4, tag: '细纲',
          text: `细纲已落位（${(d.chapters || []).length} 章）：章名与章纲可直接改；`
            + '人物/冲突/伏笔这些细项进工作台右侧「细纲」页签调。' });
        push({ kind: 'card', stage: 4 });
      }
    } catch (e) {
      push({ kind: 'error', text: `生成失败：${e.message || e}。可在输入框补充要求后重试。` });
    }
  };

  /* ---------- 确认与应用 ---------- */
  const confirmStage = async (s) => {
    try {
      if (s === 0) {
        if (!premise.trim()) { message.warning('先写下一段创意简述'); return; }
        setBusy({ stage: 0, label: '保存立意' });
        try {
          await api('PUT', `/api/novels/${uid}`, { style, length_type: lengthType });
        } finally { setBusy(null); }
        setStage(1);
        push({ kind: 'user', text: `立意：${premise.trim().slice(0, 300)}` });
        await startStage(1, premise.trim());
      } else if (s === 1) {
        const syn = (drafts.synopsis ?? novel.synopsis ?? '').trim();
        if (!syn) { message.warning('总纲还是空的'); return; }
        setBusy({ stage: 1, label: '写入总纲' });
        try { await api('PUT', `/api/novels/${uid}`, { synopsis: syn }); }
        finally { setBusy(null); }
        push({ kind: 'ok', text: '总纲已确认。' });
        setStage(2);
        await startStage(2, input.trim());
        setInput('');
      } else if (s === 2) {
        const b = drafts.bible;
        if (!b) { message.warning('还没有设定草稿'); return; }
        setBusy({ stage: 2, label: '写入设定集' });
        try {
          const mk = (payload) => api('POST', `/api/novels/${uid}/bible`, payload);
          for (const c of b.characters || []) {
            if (!c.name) continue;
            await mk({ category: 'character',
              name: String(c.name).slice(0, 100),
              content: String(c.desc || '').slice(0, 4000),
              extras: {
                role: String(c.role || '配角'),
                aliases: (c.aliases || []).map((x) => String(x).slice(0, 50)),
                goals: c.goals && typeof c.goals === 'object' ? c.goals : {},
                secrets: String(c.secrets || '').slice(0, 1000),
                weaknesses: String(c.weaknesses || '').slice(0, 1000),
                speech: String(c.speech || '').slice(0, 500),
              } });
          }
          for (const w of b.worlds || []) {
            if (!w.name) continue;
            await mk({ category: 'world',
              name: String(w.name).slice(0, 100),
              content: String(w.content || '').slice(0, 4000),
              extras: w.rules ? { rules: String(w.rules).slice(0, 1000) } : {} });
          }
          for (const f of b.foreshadows || []) {
            if (!f.name) continue;
            await mk({ category: 'foreshadow',
              name: String(f.name).slice(0, 100),
              content: String(f.content || '').slice(0, 2000),
              extras: {
                status: 'planned',
                strength: Math.max(1, Math.min(10, Number(f.strength) || 5)),
                suggest_pos: String(f.suggest_pos || '').slice(0, 200),
                plant_beat: String(f.plant_beat || '').slice(0, 500),
                pay_beat: String(f.pay_beat || '').slice(0, 500),
              } });
          }
        } finally { setBusy(null); }
        push({ kind: 'ok',
          text: `设定集已写入：人物 ${(b.characters || []).length} · `
            + `世界观 ${(b.worlds || []).length} · 伏笔 ${(b.foreshadows || []).length}` });
        setStage(3);
        await startStage(3, input.trim());
        setInput('');
      } else if (s === 3) {
        const vols = drafts.volumes;
        if (!vols || !vols.length) { message.warning('还没有卷纲草稿'); return; }
        setBusy({ stage: 3, label: '写入卷纲' });
        try {
          const d = await api('PUT', `/api/novels/${uid}`, { volumes: vols });
          setDrafts((dr) => ({ ...dr, volumes: d.novel.volumes || vols }));
        } finally { setBusy(null); }
        push({ kind: 'ok', text: '卷纲已确认。' });
        setStage(4);
        await startStage(4, '', drafts.volumes);
      } else if (s === 4) {
        push({ kind: 'ok', text: '搭建完成！进入工作台开始写正文。' });
        setStage(5);
        setTimeout(() => onDone && onDone(), 800);
      }
    } catch (e) {
      message.error(e.message || String(e));
      push({ kind: 'error', text: `操作失败：${e.message || e}` });
    }
  };

  const regenCurrent = async () => {
    if (busy) return;
    const s = stage;
    if (s < 1 || s > 3) {
      if (s === 4) {
        push({ kind: 'error', text: '细纲阶段不支持整段重写（会重复落位）；'
          + '章名/章纲可直接在卡片里改。' });
      }
      return;
    }
    const prompt = input.trim();
    setInput('');
    push({ kind: 'user', text: prompt || `重新生成${STAGE_NAMES[s]}` });
    await startStage(s, prompt);
  };

  const editChapter = async (ch, patch) => {
    try {
      await api('PUT', `/api/novels/chapters/${ch.id}`, patch);
      setDrafts((dr) => ({
        ...dr,
        chapters: (dr.chapters || [])
          .map((c) => (c.id === ch.id ? { ...c, ...patch } : c)),
      }));
    } catch (e) { message.error(e.message); }
  };

  /* ---------- 成果卡数据 ---------- */
  const synText = drafts.synopsis ?? (stage > 1 ? novel.synopsis : '');
  const volsDraft = drafts.volumes ?? (stage > 3 ? (novel.volumes || []) : null);
  const bibleDraft = drafts.bible ?? ((stage > 2 && bible.length) ? {
    characters: bible.filter((c) => c.category === 'character')
      .map((c) => ({ name: c.name, desc: c.content, ...(c.extras || {}) })),
    worlds: bible.filter((c) => c.category === 'world')
      .map((c) => ({ name: c.name, content: c.content,
        rules: (c.extras || {}).rules || '' })),
    foreshadows: bible.filter((c) => c.category === 'foreshadow')
      .map((c) => ({ name: c.name, content: c.content,
        strength: (c.extras || {}).strength || 5 })),
  } : null);
  const chaptersDraft = drafts.chapters ?? (stage >= 4 ? chapters : null);

  const styleLbl = (STYLE_PRESETS.find((x) => x.value === style) || {}).label;
  const lengthLbl = (LENGTH_PRESETS.find((x) => x.value === lengthType) || {}).label;

  /* ---------- 成果卡 ---------- */
  const headActions = (s, canRegen) => (
    <div className="nwc-card-ops">
      {stage === s && edit[s] && (
        <Button size="small" type="primary" icon={<CheckOutlined />}
                onClick={() => setEdit((e) => ({ ...e, [s]: false }))}>完成编辑</Button>
      )}
      {stage === s && !edit[s] && (
        <Button size="small" icon={<EditOutlined />}
                onClick={() => setEdit((e) => ({ ...e, [s]: true }))}>编辑</Button>
      )}
      {stage === s && canRegen && !busy && (
        <Button size="small" icon={<ReloadOutlined />} onClick={regenCurrent}>
          重新生成
        </Button>
      )}
      {stage === s && (
        <Button size="small" type="primary" icon={<RightOutlined />}
                loading={!!busy} onClick={() => confirmStage(s)}>
          {s === 4 ? '确认，进入工作台' : `确认，进入${STAGE_NAMES[s + 1]}`}
        </Button>
      )}
    </div>
  );

  const cardFor = (s) => {
    if (s === 1 && (synText || stage >= 1)) return renderSynopsis();
    if (s === 2 && bibleDraft) return renderBible();
    if (s === 3 && volsDraft) return renderVolumes();
    if (s === 4 && chaptersDraft) return renderChapters();
    return null;
  };

  function renderSynopsis() {
    const editing = edit[1];
    return (
      <div className="nwc-card" key="c1">
        <div className="nwc-card-head"><b>总纲</b>
          {confirmed(1) && <span className="nwc-tag">已确认</span>}</div>
        {editing ? (
          <textarea className="nwc-area" rows={14} value={synText || ''}
                    onChange={(e) => setDrafts((d) => ({ ...d, synopsis: e.target.value }))} />
        ) : (
          <div className="nwc-syn">{(synText || '（空）').split(/\n+/).map((p, i) => (
            <p key={i}>{p}</p>))}</div>
        )}
        {headActions(1, !!synText)}
      </div>
    );
  }

  function renderBible() {
    const b = bibleDraft;
    const editing = edit[2];
    const upd = (key, idx, patch) => setDrafts((d) => {
      const nb = { ...(d.bible ?? bibleDraft) };
      nb[key] = (nb[key] || []).map((it, i) => (i === idx ? { ...it, ...patch } : it));
      return { ...d, bible: nb };
    });
    const del = (key, idx) => setDrafts((d) => {
      const nb = { ...(d.bible ?? bibleDraft) };
      nb[key] = (nb[key] || []).filter((_, i) => i !== idx);
      return { ...d, bible: nb };
    });
    const add = (key) => setDrafts((d) => {
      const nb = { ...(d.bible ?? bibleDraft) };
      const blank = key === 'characters' ? { name: '', desc: '', role: '配角' }
        : key === 'worlds' ? { name: '', content: '', rules: '' }
          : { name: '', content: '', strength: 5 };
      nb[key] = [...(nb[key] || []), blank];
      return { ...d, bible: nb };
    });
    const sec = (title, key, rows) => (
      <div className="nwc-sec" key={key}>
        <div className="nwc-sec-head">{title}
          {editing && (
            <Button size="small" type="text" icon={<PlusOutlined />}
                    onClick={() => add(key)}>添加</Button>
          )}
        </div>
        {rows.map((it, i) => (
          <div className="nwc-item" key={i}>
            {editing ? (
              <>
                <div className="nwc-item-row">
                  <input className="nwc-in-sm" value={it.name || ''} placeholder="名称"
                         onChange={(e) => upd(key, i, { name: e.target.value })} />
                  {key === 'foreshadows' && (
                    <input className="nwc-in-xs" type="number" min={1} max={10}
                           value={it.strength || 5} title="强度 1-10"
                           onChange={(e) => upd(key, i, { strength: e.target.value })} />
                  )}
                  <Button size="small" type="text" danger icon={<DeleteOutlined />}
                          onClick={() => del(key, i)} />
                </div>
                <textarea className="nwc-area" rows={2}
                          placeholder={key === 'worlds' ? '设定内容' : '简介 / 设定内容'}
                          value={key === 'characters' ? (it.desc || '') : (it.content || '')}
                          onChange={(e) => upd(key, i, key === 'characters'
                            ? { desc: e.target.value } : { content: e.target.value })} />
                {key === 'worlds' && (
                  <textarea className="nwc-area nwc-area-rule" rows={1}
                            placeholder="硬规则（不可违反项，可空）"
                            value={it.rules || ''}
                            onChange={(e) => upd(key, i, { rules: e.target.value })} />
                )}
              </>
            ) : (
              <div className="nwc-item-view">
                <b>{it.name || '（未命名）'}
                  {key === 'foreshadows' && (
                    <span className="nwc-tag">强度 {it.strength || 5}</span>)}</b>
                <span>{key === 'characters' ? it.desc : it.content}</span>
              </div>
            )}
          </div>
        ))}
        {!rows.length && <div className="nwc-empty">（暂无）</div>}
      </div>
    );
    return (
      <div className="nwc-card" key="c2">
        <div className="nwc-card-head"><b>设定集</b>
          <span className="nwc-tag">
            人物 {b.characters?.length || 0} · 世界观 {b.worlds?.length || 0} ·
            伏笔 {b.foreshadows?.length || 0}
          </span>
          {confirmed(2) && <span className="nwc-tag">已确认</span>}</div>
        {sec('人物', 'characters', b.characters || [])}
        {sec('世界观', 'worlds', b.worlds || [])}
        {sec('长线伏笔', 'foreshadows', b.foreshadows || [])}
        {headActions(2, true)}
      </div>
    );
  }

  function renderVolumes() {
    const editing = edit[3];
    const vols = volsDraft || [];
    const upd = (i, patch) => setDrafts((d) => ({
      ...d,
      volumes: (d.volumes ?? volsDraft).map((v, j) => (j === i ? { ...v, ...patch } : v)),
    }));
    return (
      <div className="nwc-card" key="c3">
        <div className="nwc-card-head"><b>分卷大纲</b>
          <span className="nwc-tag">{vols.length} 卷</span>
          {confirmed(3) && <span className="nwc-tag">已确认</span>}</div>
        {vols.map((v, i) => (
          <div className="nwc-item" key={i}>
            <div className="nwc-item-row">
              <input className="nwc-in-sm" value={v.title || ''} placeholder="卷名"
                     onChange={(e) => upd(i, { title: e.target.value })} />
              <span className="nwc-tag">卷 {Number(v.idx) || i + 1}</span>
            </div>
            <textarea className="nwc-area" rows={editing ? 3 : 2}
                      disabled={!editing}
                      placeholder="本卷主线：起点、升级、卷末状态与伏笔推进"
                      value={v.summary || ''}
                      onChange={(e) => upd(i, { summary: e.target.value })} />
          </div>
        ))}
        {!vols.length && <div className="nwc-empty">（暂无卷纲）</div>}
        {headActions(3, !!vols.length)}
      </div>
    );
  }

  function renderChapters() {
    const list = chaptersDraft || [];
    const byVol = new Map();
    for (const ch of list) {
      const v = Number(ch.volume_idx) || 1;
      if (!byVol.has(v)) byVol.set(v, []);
      byVol.get(v).push(ch);
    }
    return (
      <div className="nwc-card" key="c4">
        <div className="nwc-card-head"><b>章节细纲</b>
          <span className="nwc-tag">{list.length} 章</span>
          {confirmed(4) && <span className="nwc-tag">已确认</span>}</div>
        {[...byVol.entries()].sort((a, b) => a[0] - b[0]).map(([v, rows]) => (
          <div className="nwc-sec" key={v}>
            <div className="nwc-sec-head">第 {v} 卷</div>
            {rows.map((ch) => (
              <div className="nwc-chrow" key={ch.id}>
                <input className="nwc-in-title" defaultValue={ch.title} maxLength={200}
                       onBlur={(e) => {
                         const t = e.target.value.trim();
                         if (t && t !== ch.title) editChapter(ch, { title: t });
                       }} />
                <input className="nwc-in-outline" defaultValue={ch.outline || ''}
                       maxLength={500} placeholder="章纲"
                       onBlur={(e) => {
                         if (e.target.value !== (ch.outline || '')) {
                           editChapter(ch, { outline: e.target.value });
                         }
                       }} />
              </div>
            ))}
          </div>
        ))}
        {headActions(4, false)}
      </div>
    );
  }

  const canCommand = stage >= 1 && stage <= 3 && !busy;
  const sendInput = () => {
    if (!input.trim() || stage !== 0) regenCurrent();
  };

  return (
    <div className="nwc">
      {/* 阶段步进器 */}
      <div className="nwc-rail">
        {STAGE_NAMES.map((name, i) => (
          <React.Fragment key={name}>
            {i > 0 && <span className={`nwc-line${stage > i ? ' done' : ''}`} />}
            <button type="button"
                    className={`nwc-step${stage === i ? ' now' : ''}${stage > i ? ' done' : ''}`}
                    disabled={busy || i < 1 || i >= stage}
                    onClick={() => { if (!busy && i >= 1 && i < stage) setStage(i); }}
                    title={stage > i && i >= 1 ? '回看并修改' : STAGE_DESCS[i]}>
              <span className="nwc-step-no">{stage > i ? '✓' : i + 1}</span>
              <span className="nwc-step-txt">
                <b>{name}</b>
                <i>{STAGE_DESCS[i]}</i>
              </span>
            </button>
          </React.Fragment>
        ))}
        <span className={`nwc-line${stage >= 5 ? ' done' : ''}`} />
        <span className={`nwc-step${stage >= 5 ? ' done' : ''}`}>
          <span className="nwc-step-no">{stage >= 5 ? '✓' : '★'}</span>
          <span className="nwc-step-txt"><b>完成</b><i>进入工作台</i></span>
        </span>
      </div>

      <div className="nwc-stream" ref={streamRef}>
        {/* 立意表单 */}
        {stage === 0 && (
          <div className="nwc-hero">
            <div className="nwc-hero-title">用一段话，开始一个故事</div>
            <div className="nwc-hero-sub">
              说清主角、核心冲突与你想要的味道，我按阶段把总纲、设定、卷纲、细纲搭起来。
            </div>
            <textarea className="nwc-area nwc-hero-area" rows={5} value={premise}
                      placeholder={`例：外卖员林昭在凌晨的写字楼下收到一张二十年前的寻人启事，`
                        + `牵出母亲失踪的真相——${genre ? `（题材：${genre}）` : '悬疑+现实'}`}
                      onChange={(e) => setPremise(e.target.value)} />
            <div className="nwc-form-row">
              <span className="nwc-form-label">风格</span>
              {STYLE_PRESETS.map((s) => (
                <button key={s.value}
                        className={`nwc-chip${style === s.value ? ' on' : ''}`}
                        onClick={() => setStyle(s.value)}>{s.label}</button>
              ))}
            </div>
            <div className="nwc-form-row">
              <span className="nwc-form-label">篇幅</span>
              {LENGTH_PRESETS.map((s) => (
                <button key={s.value}
                        className={`nwc-chip${lengthType === s.value ? ' on' : ''}`}
                        onClick={() => setLengthType(s.value)}>
                  {s.label} · {s.desc}
                </button>
              ))}
            </div>
            <div className="nwc-hero-go">
              <Button type="primary" size="large" icon={<SendOutlined />}
                      loading={!!busy}
                      onClick={() => confirmStage(0)}>
                开始搭建 · {styleLbl} · {lengthLbl}
              </Button>
            </div>
          </div>
        )}

        {/* 消息流 */}
        {msgs.map((m, i) => {
          if (m.kind === 'card') return (
            <React.Fragment key={i}>{cardFor(m.stage)}</React.Fragment>
          );
          if (m.kind === 'user') return (
            <div className="nwc-me" key={i}>{m.text}</div>
          );
          if (m.kind === 'ok') return (
            <div className="nwc-ok" key={i}><CheckOutlined /> {m.text}</div>
          );
          if (m.kind === 'error') return (
            <div className="nwc-err" key={i}>{m.text}</div>
          );
          return (
            <div className="nwc-turn" key={i}>
              <div className="nwc-turn-head">
                <span className="nwc-ava">✦</span>
                <b>{m.tag || 'AI'}</b>
              </div>
              {(m.tools && m.tools.length > 0) && <ToolRows events={m.tools} />}
              <ThinkBlock text={m.think} />
              <div className="nwc-turn-text">{m.text}</div>
            </div>
          );
        })}

        {/* 进行中：思考流 + 工具调用实时展示 */}
        {busy && (
          <div className="nwc-turn live">
            <div className="nwc-turn-head">
              <span className="nwc-ava spin"><LoadingOutlined /></span>
              <b>{volProg || busy.label || '生成中'}</b>
            </div>
            <ToolRows events={liveTools} />
            <ThinkBlock text={liveThink} live={!!liveThink} />
            {!liveThink && !liveTools.length && (
              <div className="nwc-turn-text dim">正在调用模型…</div>
            )}
          </div>
        )}

        {/* 当前阶段成果卡（消息里没带 card 时兜底，如刷新续程） */}
        {stage >= 1 && stage <= 4 && !busy
          && !msgs.some((m) => m.kind === 'card' && m.stage === stage)
          && cardFor(stage)}

        {/* 完成态 */}
        {stage >= 5 && (
          <div className="nwc-card nwc-done">
            <div className="nwc-card-head"><b>搭建完成</b>
              <span className="nwc-tag">总纲 · 设定 · 卷纲 · 细纲已就绪</span></div>
            <div className="nwc-empty">进工作台开始写正文；阶段轨上可回看任一阶段。</div>
            <div className="nwc-card-ops">
              <Button type="primary" size="large" icon={<RightOutlined />}
                      onClick={() => onDone && onDone()}>进入工作台</Button>
            </div>
          </div>
        )}
      </div>

      {/* 底部输入条（聊天工具式：居中胶囊 + 圆形发送钮） */}
      {stage < 5 && (
        <div className="nwc-inputbar">
          <div className="nwc-pill">
            <input className="nwc-in"
                   value={input}
                   disabled={!!busy}
                   placeholder={stage === 0
                     ? '写完上面的简述后点「开始搭建」'
                     : stage === 4
                       ? '细纲阶段：章名/章纲可直接点「编辑」改'
                       : '告诉 AI 你的想法，回车按新要求重新起草…'}
                   onChange={(e) => setInput(e.target.value)}
                   onKeyDown={(e) => {
                     if (e.key === 'Enter' && !e.shiftKey) {
                       e.preventDefault();
                         sendInput();
                     }
                   }} />
            {busy ? (
              <button type="button" className="nwc-send stop"
                      title="停止生成" onClick={() => { stopRef.current = true; }}>
                <StopOutlined />
              </button>
            ) : (
              <button type="button" className="nwc-send"
                      title="发送" disabled={!canCommand || !input.trim()}
                      onClick={sendInput}>
                <SendOutlined />
              </button>
            )}
          </div>
          {onSkip && (
            <button type="button" className="nwc-skip" onClick={onSkip}>
              {backLabel}
            </button>
          )}
        </div>
      )}
    </div>
  );
}
