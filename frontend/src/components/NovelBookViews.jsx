/* 作品总览面板的「每一块怎么画、怎么存」。
   原先这些都长在右侧抽屉 NovelSidePanel 里；抽屉外壳废掉后收进这里，
   由 NovelBookPanel 负责页签装配。契约不变：LazyInput 失焦保存。 */
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Empty, Input, Popconfirm, Tag } from 'antd';
import {
  ApartmentOutlined, CheckOutlined, DeleteOutlined, FieldTimeOutlined,
  GlobalOutlined, HourglassOutlined, RobotOutlined, UserOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';

export const CATEGORIES = [
  { value: 'character', label: '人物', icon: <UserOutlined /> },
  { value: 'world', label: '世界观', icon: <GlobalOutlined /> },
  { value: 'plotline', label: '剧情线', icon: <ApartmentOutlined /> },
  { value: 'foreshadow', label: '伏笔', icon: <HourglassOutlined /> },
  { value: 'timeline', label: '时间线', icon: <FieldTimeOutlined /> },
];
const CAT_ICON = Object.fromEntries(CATEGORIES.map((c) => [c.value, c.icon]));
export const ROLES = ['主角', '配角', '反派', '龙套'];
export const ISSUE_TYPES = {
  unknown_character: '名册外人物', timeline: '时间断裂',
  rule: '违反硬规则', foreshadow: '伏笔对不上',
  missed_plant: '细纲埋点未落实', missed_pay: '细纲回收未落实',
  card_mismatch: '细纲冲突/转折未落地', text: '语病/不通顺', other: '其他',
};
export const FB_STAGE = {
  candidate: { text: '候选', color: 'purple' },
  planned: { text: '规划中', color: 'default' },
  planted: { text: '已埋设', color: 'gold' },
  reinforced: { text: '已强化', color: 'blue' },
  paid: { text: '已回收', color: 'green' },
};

/* 细纲匹配度只读服务端落库值（card.match_score，随审查结论一起算好）——
   前端不再自己算，前后端各一份迟早漂移。 */
export function matchScoreOf(chapter) {
  const s = chapter?.card?.match_score;
  return typeof s === 'number' ? s : null;
}

/** 是不是「改动前那一版」的分：正文改过 → 旧分留着但标了 stale，等重新评审刷新 */
export function matchStaleOf(chapter) {
  return !!chapter?.card?.match_score_stale;
}

export function MatchBadge({ score, stale, aiScore }) {
  if (score == null) return null;
  const tone = score >= 90 ? 'good' : score >= 70 ? 'mid' : 'low';
  const gap = (typeof aiScore === 'number' && Math.abs(aiScore - score) >= 10)
    ? `　模型自评 ${aiScore}%` : '';
  const title = (stale
    ? `正文改过，${score}% 是改动前那一版的落实程度——点「审查」可刷新`
    : '正文对细纲的落实程度（生成后自动终审计算）') + gap;
  return (
    <span className={`nvc-match ${tone}${stale ? ' stale' : ''}`} title={title}>
      匹配度 {score}%{stale ? ' · 待重评' : ''}
    </span>
  );
}

/* plant/pay 项兼容「字符串名」与「{name, beat}」 */
export const fbName = (it) => (typeof it === 'string' ? it : (it?.name || ''));
export const fbNames = (arr) => (arr || []).map(fbName).filter(Boolean);
const _fbBeat = (it) => (typeof it === 'string' ? '' : (it?.beat || ''));

/* 本地草稿输入框：value 仅作初值/外部刷新，输入过程零父级渲染，失焦才回调 */
export function LazyInput({ area, value, onSave, ...props }) {
  const [v, setV] = useState(value ?? '');
  useEffect(() => { setV(value ?? ''); }, [value]);
  return area ? (
    <Input.TextArea {...props} value={v}
                    onChange={(e) => setV(e.target.value)}
                    onBlur={() => { if (v !== (value ?? '')) onSave(v); }} />
  ) : (
    <Input {...props} value={v}
           onChange={(e) => setV(e.target.value)}
           onBlur={() => { if (v !== (value ?? '')) onSave(v); }} />
  );
}

/* 总纲：完整阅读 + 编辑（起草交给右栏对话框：gen_synopsis/set_synopsis 工具） */
export function SynopsisView({ novel, uid, onNovelReload }) {
  const { message } = AntApp.useApp();
  const [editing, setEditing] = useState(false);
  const [syn, setSyn] = useState(novel.synopsis || '');
  const [pov, setPov] = useState(novel.pov || '');
  useEffect(() => { setSyn(novel.synopsis || ''); setEditing(false); }, [novel.synopsis]);
  useEffect(() => { setPov(novel.pov || ''); }, [novel.pov]);
  const savePov = (v) => {
    setPov(v);
    api('PUT', `/api/novels/${uid}`, { pov: v })
      .then((d) => onNovelReload(d.novel))
      .catch((e) => message.error(`叙事视角保存失败：${e.message}`));
  };
  const save = (v) => {
    setSyn(v);
    api('PUT', `/api/novels/${uid}`, { synopsis: v })
      .then((d) => { onNovelReload(d.novel); setEditing(false); })
      .catch((e) => message.error(`总纲保存失败：${e.message}`));
  };
  return (
    <div className="nvo-syn-modal">
      <div className="nvo-pov-row">
        <span className="nvc-hint">叙事视角</span>
        <LazyInput size="small" value={pov} maxLength={120}
                   placeholder="未设 = 第三人称限制（跟随主角）；如：第一人称（我）"
                   onSave={savePov} />
      </div>
      {editing ? (
        <>
          <LazyInput area rows={16} value={syn} maxLength={20000}
                     placeholder="总纲正文（结构按篇幅自适应）……" onSave={save} />
          <div className="nvo-card-foot">
            <Button size="small" type="primary" icon={<CheckOutlined />}
                    onClick={() => save(syn)}>保存</Button>
            <Button size="small" type="text" onClick={() => setEditing(false)}>取消</Button>
            <span className="nvo-flex" />
            <span className="nvc-hint">失焦即自动保存</span>
          </div>
        </>
      ) : (
        <>
          <div className="nvo-syn-text full">
            {novel.synopsis
              || '（还没有总纲——在右侧对话框输入 / 选「生成总纲」，补一句简述再发；或点「编辑」自己写）'}
          </div>
          <div className="nvo-card-foot">
            <Button size="small" type="primary" onClick={() => setEditing(true)}>编辑</Button>
            <span className="nvo-flex" />
            <span className="nvc-hint">起草总纲：对话框输入 / → 选「生成总纲」→ 补一句简述 → 回车</span>
          </div>
        </>
      )}
    </div>
  );
}

/* 强度条（伏笔 1-10） */
function StrengthBar({ value }) {
  const v = Math.max(0, Math.min(10, Number(value) || 0));
  return (
    <span className="nvb-strength">
      <span className="nvb-strength-label">强度</span>
      <span className="nvb-strength-bar">
        <span style={{ width: `${v * 10}%` }} />
      </span>
      <span className="nvb-strength-num">{v}/10</span>
    </span>
  );
}

/* 设定卡：图标 + 名称 + 摘要 + 标签签；点卡片打开编辑弹窗 */
export function BibleCard({ card, onOpen }) {
  const ex = card.extras || {};
  const stage = FB_STAGE[ex.status || 'planned'] || FB_STAGE.planned;
  const roleColor = ex.role === '主角' ? 'nvb-tag main'
    : ex.role === '反派' ? 'nvb-tag villain' : 'nvb-tag';

  return (
    <div className={`nvb-card cat-${card.category} nvb-card-click`}
         onClick={() => onOpen(card)} role="button" tabIndex={0}
         onKeyDown={(e) => { if (e.key === 'Enter') onOpen(card); }}>
      <div className="nvb-ico">{CAT_ICON[card.category]}</div>
      <div className="nvb-main">
        <div className="nvb-name-row">
          <span className="nvb-name">{card.name || '未命名'}</span>
          <span className="nvb-tags">
            {card.category === 'character' && ex.role && (
              <span className={roleColor}>{ex.role}</span>)}
            {card.category === 'character' && (ex.gender || ex.age) && (
              <span className="nvb-tag">
                {[ex.gender, ex.age].filter(Boolean).join(' · ')}
              </span>)}
            {card.category === 'foreshadow' && (
              <span className={`nvb-tag stage-${ex.status || 'planted'}`}>{stage.text}</span>)}
            {card.category === 'world' && ex.rules && <span className="nvb-tag rule">硬规则</span>}
          </span>
        </div>
        <div className="nvb-desc">{(card.content || '').slice(0, 90) || '（空）'}</div>
        {card.category === 'character' && ex.speech && (
          <div className="nvb-desc">说话方式：{ex.speech}</div>)}
        {card.category === 'character' && (ex.goals || {}).surface && (
          <div className="nvb-two">
            <span>表面 {ex.goals.surface}</span>
            <span>深层 {ex.goals.deep || '—'}</span>
          </div>
        )}
        {card.category === 'foreshadow' && (
          <div className="nvb-two col">
            {ex.fb && <span>【{ex.fb}】{ex.suggest_pos ? `建议位置：${ex.suggest_pos}` : ''}</span>}
            <StrengthBar value={ex.strength ?? 5} />
            {ex.plant_beat && <span className="nvb-beat">埋：{ex.plant_beat}</span>}
            {ex.pay_beat && <span className="nvb-beat">收：{ex.pay_beat}</span>}
          </div>
        )}
        {card.category === 'plotline' && (
          <div className="nvb-two col">
            {ex.goal && <span className="nvb-beat">目标：{ex.goal}</span>}
            <span className="nvb-beat">
              进度：{ex.progress || '（未记录——写完一章存档时自动写回）'}
            </span>
            {(ex.beats || []).slice(0, 3).map((b, i) => (
              <span key={i} className="nvb-beat">
                节拍{b.at ? `·${b.at}` : ''}：{b.event}
              </span>
            ))}
            {(ex.beats || []).length > 3 && (
              <span className="nvb-beat">…共 {ex.beats.length} 个节拍</span>
            )}
          </div>
        )}
        {card.category === 'timeline' && (ex.span || (ex.anchors || []).length > 0) && (
          <div className="nvb-two col">
            {ex.span && <span className="nvb-beat">跨度：{ex.span}</span>}
            {(ex.anchors || []).slice(0, 4).map((a, i) => (
              <span key={i} className="nvb-beat">
                死线：{a.name}
                {a.deadline ? `（${a.deadline}）` : ''}
                {a.by_chapter ? `，第${a.by_chapter}章前` : ''}
                {a.done ? ' · 已兑现' : ' · 未兑现'}
              </span>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}

/* 角色定位选择：签式（替代下拉） */
function SelectLikeRole({ value, onPick }) {
  return (
    <div className="nvb-seg">
      {ROLES.map((r) => (
        <button key={r} className={value === r ? 'on' : ''}
                onClick={() => onPick(value === r ? '' : r)}>{r}</button>
      ))}
    </div>
  );
}

/* 设定卡编辑表单：失焦即存（LazyInput），删除走 onDelete */
export function BibleEditForm({ card, onSave, onDelete }) {
  const ex = card.extras || {};
  const [draft, setDraft] = useState({
    name: card.name || '',
    content: card.content || '',
    role: ex.role || '',
    gender: ex.gender || '',
    age: ex.age || '',
    surface: (ex.goals || {}).surface || '',
    deep: (ex.goals || {}).deep || '',
    soul: (ex.goals || {}).soul || '',
    secrets: ex.secrets || '',
    weaknesses: ex.weaknesses || '',
    speech: ex.speech || '',
    state: ex.state || '',
    aliases: (ex.aliases || []).join('、'),
    rules: ex.rules || '',
    strength: ex.strength ?? 5,
    suggest_pos: ex.suggest_pos || '',
  });
  const commit = (patch) => {
    const next = { ...draft, ...patch };
    setDraft(next);
    const payload = {};
    if (patch.name !== undefined && next.name !== card.name) payload.name = next.name;
    if (patch.content !== undefined && next.content !== card.content) payload.content = next.content;
    const newExtras = { ...ex };
    let extrasDirty = false;
    const consider = (key, cur, val) => {
      if (val !== undefined && val !== cur) { newExtras[key] = val; extrasDirty = true; }
    };
    consider('state', ex.state || '', patch.state !== undefined ? next.state : undefined);
    consider('rules', ex.rules || '', patch.rules !== undefined ? next.rules : undefined);
    consider('secrets', ex.secrets || '', patch.secrets !== undefined ? next.secrets : undefined);
    consider('weaknesses', ex.weaknesses || '', patch.weaknesses !== undefined ? next.weaknesses : undefined);
    consider('speech', ex.speech || '', patch.speech !== undefined ? next.speech : undefined);
    consider('role', ex.role || '', patch.role !== undefined ? next.role : undefined);
    consider('gender', ex.gender || '', patch.gender !== undefined ? next.gender : undefined);
    consider('age', ex.age || '', patch.age !== undefined ? next.age : undefined);
    consider('suggest_pos', ex.suggest_pos || '', patch.suggest_pos !== undefined ? next.suggest_pos : undefined);
    if (patch.aliases !== undefined) {
      const arr = next.aliases.split(/[、,]/).map((s) => s.trim()).filter(Boolean);
      if (JSON.stringify(arr) !== JSON.stringify(ex.aliases || [])) { newExtras.aliases = arr; extrasDirty = true; }
    }
    if (patch.strength !== undefined) {
      const n = Number(next.strength) || 5;
      if (n !== (ex.strength ?? 5)) { newExtras.strength = n; extrasDirty = true; }
    }
    if (patch.surface !== undefined || patch.deep !== undefined || patch.soul !== undefined) {
      const goals = { ...(ex.goals || {}) };
      let gd = false;
      if (patch.surface !== undefined && next.surface !== (goals.surface || '')) { goals.surface = next.surface; gd = true; }
      if (patch.deep !== undefined && next.deep !== (goals.deep || '')) { goals.deep = next.deep; gd = true; }
      if (patch.soul !== undefined && next.soul !== (goals.soul || '')) { goals.soul = next.soul; gd = true; }
      if (gd) { newExtras.goals = goals; extrasDirty = true; }
    }
    if (extrasDirty) payload.extras = newExtras;
    if (Object.keys(payload).length) onSave(payload);
  };
  const p = (k) => (v) => commit({ [k]: v });
  return (
    <div className="nvb-edit nvb-edit-modal">
      <LazyInput size="small" value={draft.name} maxLength={100} placeholder="名称"
                 onSave={(v) => commit({ name: v })} />
      {card.category === 'character' && (
        <>
          <div className="nvb-grid">
            <SelectLikeRole value={ex.role} onPick={(v) => commit({ role: v || '' })} />
            <LazyInput size="small" value={draft.gender || ''} placeholder="性别"
                       onSave={p('gender')} />
            <LazyInput size="small" value={draft.age || ''} placeholder="年龄（如 29 / 二十七八）"
                       onSave={p('age')} />
          </div>
          <LazyInput size="small" value={draft.aliases}
                     placeholder="别名/昵称（逗号分隔）" onSave={p('aliases')} />
        </>
      )}
      <LazyInput area size="small" rows={6} value={draft.content} maxLength={8000}
                 placeholder="基础设定（外貌/性格/背景，不随剧情变化）"
                 onSave={p('content')} />
      {card.category === 'character' && (
        <>
          <div className="nvb-grid">
            <LazyInput size="small" value={draft.surface} placeholder="表面追求" onSave={p('surface')} />
            <LazyInput size="small" value={draft.deep} placeholder="深层渴望" onSave={p('deep')} />
          </div>
          <LazyInput size="small" value={draft.soul} placeholder="灵魂需求（哲学层）" onSave={p('soul')} />
          <LazyInput area size="small" rows={3} value={draft.secrets} placeholder="秘密（读者不知道的）" onSave={p('secrets')} />
          <LazyInput area size="small" rows={3} value={draft.weaknesses} placeholder="弱点（可被拿捏的）" onSave={p('weaknesses')} />
          <LazyInput size="small" value={draft.speech} placeholder="台词风格（如：冷峻短句）" onSave={p('speech')} />
          <LazyInput area size="small" rows={3} value={draft.state} placeholder="当前状态（随剧情更新）" onSave={p('state')} />
        </>
      )}
      {card.category === 'foreshadow' && (
        <>
          <LazyInput size="small" value={draft.suggest_pos} placeholder="建议位置" onSave={p('suggest_pos')} />
          <div className="nvb-grid">
            <span className="nvb-grid-label">强度 {draft.strength}/10</span>
            <input type="range" min="1" max="10" value={draft.strength} className="nvb-range"
                   onChange={(e) => setDraft((o) => ({ ...o, strength: e.target.value }))}
                   onMouseUp={() => commit({ strength: draft.strength })}
                   onTouchEnd={() => commit({ strength: draft.strength })} />
          </div>
          <div className="nvc-hint">
            阶段由「存档」推进：埋设 → 强化 → 回收
          </div>
        </>
      )}
      {card.category === 'world' && (
        <LazyInput area size="small" rows={4} value={draft.rules}
                   placeholder="硬规则（AI 生成时最高优先注入）" onSave={p('rules')} />
      )}
      <div className="nvb-card-ops">
        <Button size="small" type="text" danger icon={<DeleteOutlined />}
                onClick={onDelete}>删除</Button>
      </div>
    </div>
  );
}

/* 章纲：分卷结构 + 每卷章节预览（点章切章）+ 卷纲编辑 + AI 生成本卷细纲 */
export function VolumePlanView({ novel, chapters, uid, chapter, onNovelReload,
                                 onSwitchChapter, aiRunning, onRunAi,
                                 planJob, onPlanVolume, onOpenVol }) {
  const { message } = AntApp.useApp();
  const saveVolume = (idx, patch) => {
    const volumes = (novel.volumes || []).slice();
    const hit = volumes.find((v) => v.idx === idx);
    const cur = { idx, title: `第${idx}卷`, summary: '', ...(hit || {}), ...patch };
    if (hit) volumes[volumes.indexOf(hit)] = cur;
    else volumes.push(cur);
    return api('PUT', `/api/novels/${uid}`, { volumes })
      .then((d) => { onNovelReload(d.novel); return true; })
      .catch((e) => { message.error(`卷纲保存失败：${e.message}`); return false; });
  };
  const volChapters = (idx) => chapters.filter((c) => c.volume_idx === idx);
  const globalNo = (ch) => chapters.findIndex((c) => c.id === ch.id) + 1;

  return (
    <div className="nvo">
      {(novel.volumes || []).length === 0 && (
        <div className="nvo-card nvo-volcard">
          <div className="nvo-card-name">分卷与细纲</div>
          <div className="nvo-vol-sum">
            还没有分卷。可以让 AI 基于总纲与设定集生成分卷结构，并为第一卷写出 10-15 章细纲；
            之后的每一卷在卷卡上点「生成本卷章节」继续。
          </div>
          <div className="nvo-vol-stats">
            <Button size="small" icon={<RobotOutlined />}
                    disabled={aiRunning || !novel?.synopsis}
                    title={novel?.synopsis ? '' : '先起草总纲'}
                    onClick={() => onRunAi('book_plan')}>
              AI 生成分卷与第一卷细纲
            </Button>
          </div>
        </div>
      )}
      {(novel.volumes || []).map((v) => {
        const vchs = volChapters(v.idx);
        const words = vchs.reduce((n, c) => n + (c.word_count || 0), 0);
        return (
          <div key={v.idx} className="nvo-card nvo-volcard">
            <div className="nvo-card-name">{v.title || `第${v.idx}卷`}</div>
            <div className="nvo-vol-sum">{v.summary || '（本卷摘要待补——可用 AI 汇总）'}</div>
            <div className="nvo-vol-stats">
              <span>正文 {words.toLocaleString()} 字</span>
              <span>{vchs.length} 章</span>
              <span className="nvo-flex" />
              {planJob?.running && planJob.volume_idx === v.idx ? (
                <span className="nvo-planing"><RobotOutlined /> 生成细纲中…</span>
              ) : (
                <button className="nvo-link" disabled={aiRunning}
                        onClick={() => onPlanVolume?.(v.idx)}>
                  生成本卷章节
                </button>
              )}
              <button className="nvo-link" onClick={() => onOpenVol?.(v.idx)}>编辑卷纲</button>
            </div>
            {vchs.length > 0 && (
              <div className="nvo-vol-chs">
                {vchs.map((ch) => (
                  <button key={ch.id}
                          className={`nvo-chrow${ch.id === chapter?.id ? ' on' : ''}`}
                          onClick={() => onSwitchChapter?.(ch.id)}>
                    <span className="nvo-ch-no">{globalNo(ch)}</span>
                    <span className="nvo-ch-body">
                      <span className="nvo-ch-name">
                        {ch.title || `第${globalNo(ch)}章`}
                        {(ch.card?.suspense ?? 0) >= 8 && <em className="nwc-badge hot">悬念高</em>}
                        {['大', '重大'].includes(ch.card?.turn) && <em className="nwc-badge turn">转折{ch.card.turn}</em>}
                      </span>
                      {(ch.outline || ch.card?.conflict) && (
                        <span className="nvo-ch-outline">{ch.outline || ch.card.conflict}</span>)}
                      {(ch.card?.foreshadow_ops?.plant || []).length > 0 && (
                        <span className="nvo-ch-fb">
                          【埋】{fbNames(ch.card.foreshadow_ops.plant).join('、')}
                        </span>)}
                      {(ch.card?.foreshadow_ops?.pay || []).length > 0 && (
                        <span className="nvo-ch-fb pay">
                          【收】{fbNames(ch.card.foreshadow_ops.pay).join('、')}
                        </span>)}
                    </span>
                  </button>
                ))}
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}

/* 细纲（章节卡）表单：分区布局 + 防抖自动保存（无需手动保存按钮）；
   外部更新（AI 起草细纲落库）会同步进表单，除非用户正在编辑。 */
export function CardForm({ chapter, characters = [], openForeshadows = [],
                           reinforcible = [], lastTimeline, onRunAi, aiRunning }) {
  const base = chapter.card && Object.keys(chapter.card).length ? chapter.card
    : { characters: [], scene: '', conflict: '',
        foreshadow_ops: { plant: [], reinforce: [], pay: [] },
        time_place: '', suspense: 5, turn: '无', target_words: 3000 };
  const [draft, setDraft] = useState(base);
  const draftRef = useRef(draft);
  const dirtyRef = useRef(false);
  const timerRef = useRef(null);
  const [savedHint, setSavedHint] = useState(false);
  const matchScore = matchScoreOf(chapter);
  const matchStale = matchStaleOf(chapter);

  const commit = useCallback(() => {
    clearTimeout(timerRef.current);
    timerRef.current = null;
    if (!dirtyRef.current) return;
    api('PUT', `/api/novels/chapters/${chapter.id}`, { card: draftRef.current })
      .then(() => { setSavedHint(true); setTimeout(() => setSavedHint(false), 1600); })
      .catch(() => {});
    dirtyRef.current = false;
  }, [chapter.id]);

  const schedule = useCallback(() => {
    clearTimeout(timerRef.current);
    timerRef.current = setTimeout(commit, 800);
  }, [commit]);

  const patch = (p2) => setDraft((o) => {
    const n = { ...o, ...p2 };
    draftRef.current = n;
    dirtyRef.current = true;
    schedule();
    return n;
  });

  /* 卸载兜底：还有未落盘的细纲就立即提交 */
  useEffect(() => () => {
    clearTimeout(timerRef.current);
    if (dirtyRef.current) {
      api('PUT', `/api/novels/chapters/${chapter.id}`, { card: draftRef.current })
        .catch(() => {});
    }
  }, [chapter.id]);

  const ops = draft.foreshadow_ops || {};
  const toggleOp = (key, name, extras) => setDraft((o) => {
    const cur = (o.foreshadow_ops || {})[key] || [];
    const has = cur.some((x) => fbName(x) === name);
    const beat = key === 'pay'
      ? (extras?.pay_beat || extras?.content || '')
      : (extras?.plant_beat || extras?.content || '');
    const next = has
      ? cur.filter((x) => fbName(x) !== name)
      : [...cur, { name, beat: String(beat || '').slice(0, 300) }];
    const n = { ...o, foreshadow_ops: { ...(o.foreshadow_ops || {}), [key]: next } };
    draftRef.current = n;
    dirtyRef.current = true;
    api('PUT', `/api/novels/chapters/${chapter.id}`, { card: n }).catch(() => {});
    return n;
  });

  return (
    <div className="nvc-form">
      <div className="nvc-match-row">
        <MatchBadge score={matchScore} stale={matchStale}
                    aiScore={chapter?.card?.match_score_ai} />
        <span className="nvc-hint">
          {matchScore == null ? '生成正文后自动评估匹配度'
            : (matchStale ? '正文改过，点「审查」可刷新这一版的分'
              : '正文对细纲的落实程度')}
        </span>
        {savedHint && <span className="nvc-hint">细纲已自动保存</span>}
      </div>
      <div className="nvc-field">
        <label>出场人物（从名册选）</label>
        <div className="nvb-seg wrap">
          {characters.length === 0 && (
            <span className="nvc-hint warn">设定集还没有人物卡——AI 只写名册内的人物。</span>)}
          {characters.map((c) => (
            <button key={c.name}
                    className={`nvb-seg-btn${(draft.characters || []).includes(c.name) ? ' on' : ''}`}
                    onClick={() => patch({ characters:
                      (draft.characters || []).includes(c.name)
                        ? (draft.characters || []).filter((x) => x !== c.name)
                        : [...(draft.characters || []), c.name] })}>
              {c.name}
            </button>
          ))}
        </div>
      </div>
      <div className="nvb-grid three">
        <div className="nvc-field">
          <label>悬念 {draft.suspense ?? 5}/10</label>
          <input type="range" min="1" max="10" value={draft.suspense ?? 5}
                 className="nvb-range"
                 onChange={(e) => patch({ suspense: e.target.value })} />
        </div>
        <div className="nvc-field">
          <label>转折量级</label>
          <div className="nvb-seg">
            {['无', '小', '大', '重大'].map((t) => (
              <button key={t} className={`nvb-seg-btn${draft.turn === t ? ' on' : ''}`}
                      onClick={() => patch({ turn: t })}>{t}</button>
            ))}
          </div>
        </div>
        <div className="nvc-field">
          <label>目标字数</label>
          <LazyInput size="small" value={String(draft.target_words ?? 3000)}
                     onSave={(v) => patch({ target_words: Number(v) || 3000 })} />
        </div>
      </div>
      <div className="nvc-field">
        <label>场景</label>
        <LazyInput size="small" value={draft.scene || ''}
                   onSave={(v) => patch({ scene: v })} />
      </div>
      <div className="nvc-field">
        <label>目标 / 冲突 / 转折</label>
        <LazyInput area size="small" rows={3} value={draft.conflict || ''}
                   onSave={(v) => patch({ conflict: v })} />
      </div>
      <div className="nvc-field">
        <label>伏笔操作</label>
        <div className="nvc-fo">
          <div>
            <span>埋：</span>
            <LazyInput size="small" placeholder="新伏笔名，逗号分隔"
                       value={fbNames(ops.plant).join('、')}
                       onSave={(v) => {
                         const names = v.split(/[、,]/).map((x) => x.trim())
                           .filter(Boolean);
                         const keep = ops.plant || [];
                         const plant = names.map((n) => {
                           const old = keep.find((x) => fbName(x) === n);
                           return old || { name: n, beat: '' };
                         });
                         patch({ foreshadow_ops: { ...ops, plant } });
                       }} />
            {(ops.plant || []).some((x) => _fbBeat(x)) && (
              <div className="nvc-beats">
                {(ops.plant || []).map((x) => {
                  const b = _fbBeat(x);
                  return b ? (
                    <div key={fbName(x)} className="nvc-beat">
                      <b>{fbName(x)}</b>：{b}
                    </div>
                  ) : null;
                })}
              </div>
            )}
          </div>
          <div>
            <span>强化：</span>
            <div className="nvb-seg wrap">
              {reinforcible.length === 0 && (
                <span className="nvc-hint">暂无可强化的伏笔（先埋设）</span>)}
              {reinforcible.map((f) => (
                <button key={f.name}
                        className={`nvb-seg-btn${fbNames(ops.reinforce).includes(f.name) ? ' on' : ''}`}
                        onClick={() => toggleOp('reinforce', f.name, f.extras)}>
                  {f.extras?.fb || 'FB?'} {f.name}
                </button>
              ))}
            </div>
          </div>
          <div>
            <span>收：</span>
            <div className="nvb-seg wrap">
              {openForeshadows.length === 0 && (
                <span className="nvc-hint">暂无未收伏笔</span>)}
              {openForeshadows.map((f) => (
                <button key={f.name}
                        className={`nvb-seg-btn${fbNames(ops.pay).includes(f.name) ? ' on' : ''}`}
                        onClick={() => toggleOp('pay', f.name, f.extras)}>
                  {f.extras?.fb || 'FB?'} {f.name}
                </button>
              ))}
            </div>
          </div>
        </div>
        {openForeshadows.length > 3 && (
          <p className="nvc-hint">已有 {openForeshadows.length} 个未收伏笔——挖坑太久建议尽快回收。</p>
        )}
      </div>
      <div className="nvc-field">
        <label>时间 / 地点（衔接前文）</label>
        <LazyInput size="small" value={draft.time_place || ''}
                   placeholder={lastTimeline ? `上章时间：${lastTimeline}` : '如：第3天夜 · 老城巷口'}
                   onSave={(v) => patch({ time_place: v })} />
      </div>
      <div className="nvc-actions">
        <Button size="small" icon={<RobotOutlined />} disabled={aiRunning}
                onClick={() => onRunAi('chapter_card')}>AI 起草细纲</Button>
      </div>
      {chapter.outline && <p className="nvc-hint">章纲：{chapter.outline}</p>}
    </div>
  );
}

/* ---------- 作者偏好（会注入每次生成的提示词）+ 工作备忘 ----------
   偏好本来只在后台攒（智能体 note_preference / 采纳反馈沉淀），页面上看不到。
   这里给作者一个「看 + 改 + 删 + 手动加」的地方：写得越具体，AI 越照做。 */
const PREF_KIND = {
  manual: { text: '手动添加', color: 'blue' },
  explicit: { text: '智能体记下', color: 'purple' },
  accept: { text: '采纳沉淀', color: 'green' },
  reject: { text: '撤销沉淀', color: 'red' },
};

const fmtPrefAt = (at) => {
  const n = Number(at || 0);
  return n ? new Date(n * 1000).toLocaleDateString('zh-CN') : '';
};

export function PrefsView({ uid, novel, onNovelReload }) {
  const { message } = AntApp.useApp();
  const [prefs, setPrefs] = useState(() => novel.agent_prefs || []);
  const [note, setNote] = useState(novel.agent_note || '');
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => { setPrefs(novel.agent_prefs || []); }, [novel.agent_prefs]);
  useEffect(() => { setNote(novel.agent_note || ''); }, [novel.agent_note]);

  /* 偏好在库里是整列 JSON，编辑/删除都按下标：一律以服务端返回的列表回填，
     避免本地下标与服务端错位（删错人比不显示更糟）。
     注意 onNovelReload 必须收到 novel 对象——空参调用会把书的 state 清成 undefined。 */
  const apply = (d, okText) => {
    setPrefs(d?.prefs || []);
    if (d?.novel) onNovelReload?.(d.novel);
    message.success(okText);
  };
  const add = async () => {
    const t = draft.trim();
    if (!t) { message.warning('先写一句偏好'); return; }
    setBusy(true);
    try {
      apply(await api('POST', `/api/novels/${uid}/prefs`, { note: t }),
            '已加入偏好：之后每次生成都会带上');
      setDraft('');
    } catch (e) { message.error(e.message); } finally { setBusy(false); }
  };
  const edit = async (idx, next) => {
    if (!String(next || '').trim()) { message.warning('偏好不能留空'); return; }
    try {
      apply(await api('PUT', `/api/novels/${uid}/prefs/${idx}`, { note: next }),
            '偏好已更新');
    } catch (e) { message.error(e.message); }
  };
  const remove = async (idx) => {
    try {
      apply(await api('DELETE', `/api/novels/${uid}/prefs/${idx}`),
            '已删除这条偏好');
    } catch (e) { message.error(e.message); }
  };
  const saveNote = (v) => {
    setNote(v);
    api('PUT', `/api/novels/${uid}/note`, { note: v })
      .then((d) => {
        message.success('工作备忘已保存');
        if (d?.novel) onNovelReload?.(d.novel);
      })
      .catch((e) => message.error(`备忘保存失败：${e.message}`));
  };

  return (
    <div className="nbp-sec nbp-prefs">
      <div className="nbp-prefs-head">
        <b>作者偏好（{prefs.length}）</b>
        <span className="nbp-hint">
          每次生成都会注入提示词（总纲 / 细纲 / 正文 / 评审）；
          与铁律冲突时以铁律为准。改完立即生效，不用重新生成设定。
        </span>
      </div>
      <div className="nbp-prefs-add">
        <Input value={draft} maxLength={300} allowClear
               placeholder="例如：多用短句，少用排比；对话不写「他说道」"
               onChange={(e) => setDraft(e.target.value)}
               onPressEnter={add} />
        <Button type="primary" size="small" loading={busy} onClick={add}>
          加入
        </Button>
      </div>
      {prefs.length === 0 ? (
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE}
               description="还没有偏好——写一句，AI 之后每次都照做" />
      ) : (
        <ul className="nbp-prefs-list">
          {prefs.map((p, i) => (
            <li key={`${i}-${p.at || 0}-${p.note || ''}`} className="nbp-pref-row">
              <Tag color={(PREF_KIND[p.kind] || {}).color || 'default'}>
                {(PREF_KIND[p.kind] || { text: p.kind || '偏好' }).text}
              </Tag>
              <LazyInput className="nbp-pref-input" value={p.note || ''}
                         maxLength={300} onSave={(v) => edit(i, v)} />
              <span className="nbp-pref-at">{fmtPrefAt(p.at)}</span>
              <Popconfirm title="删除这条偏好？" okText="删除" cancelText="取消"
                          okButtonProps={{ danger: true }}
                          onConfirm={() => remove(i)}>
                <Button size="small" type="text" danger title="删除"
                        icon={<DeleteOutlined />} />
              </Popconfirm>
            </li>
          ))}
        </ul>
      )}

      <div className="nbp-prefs-head nbp-prefs-note">
        <b>工作备忘</b>
        <span className="nbp-hint">
          智能体的跨会话记忆（它自己会往里写「下一步做什么」），你也可以直接改。
        </span>
      </div>
      <LazyInput area rows={5} value={note} maxLength={20000}
                 placeholder="例如：第三章之后开始收红绳伏笔；主角别再用「然后」……"
                 onSave={saveNote} />
    </div>
  );
}
