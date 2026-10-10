/* 小说工作台右栏：设定集 / 大纲 / 细纲 / 存档 四个 tab。
   UI 语言（参考马良）：搜索框 + 计数签 + 图标卡片流——编辑靠点卡片展开
   （LazyInput 失焦保存，输入法安全），全程无下拉框表单感。
   设定卡结构化：人物卡定位/驱动力三角；伏笔卡三段式链条（FB 编号+强度）。 */
import React, {
  forwardRef, useCallback, useEffect, useImperativeHandle, useRef, useState,
} from 'react';
import { App as AntApp, Button, Empty, Input, Modal, Tag, Tooltip } from 'antd';
import {
  ApartmentOutlined, BookOutlined, CheckOutlined, CloseOutlined,
  DeleteOutlined, FieldTimeOutlined, GlobalOutlined, HourglassOutlined,
  PlusOutlined, RobotOutlined, SearchOutlined, UserOutlined,
} from '@ant-design/icons';
import { api } from '../api.js';

const CATEGORIES = [
  { value: 'character', label: '人物', icon: <UserOutlined /> },
  { value: 'world', label: '世界观', icon: <GlobalOutlined /> },
  { value: 'plotline', label: '剧情线', icon: <ApartmentOutlined /> },
  { value: 'foreshadow', label: '伏笔', icon: <HourglassOutlined /> },
  { value: 'timeline', label: '时间线', icon: <FieldTimeOutlined /> },
];
const CAT_ICON = Object.fromEntries(CATEGORIES.map((c) => [c.value, c.icon]));
const TAB_LABELS = {
  overview: '总览', bible: '设定', outline: '章纲', card: '细纲', archive: '存档',
};
const ROLES = ['主角', '配角', '反派', '龙套'];
const TURNS = ['无', '小', '大', '重大'];
const ISSUE_TYPES = {
  unknown_character: '名册外人物', timeline: '时间断裂',
  rule: '违反硬规则', foreshadow: '伏笔对不上',
  missed_plant: '细纲埋点未落实', missed_pay: '细纲回收未落实',
  card_mismatch: '细纲冲突/转折未落地', text: '语病/不通顺', other: '其他',
};

/* 细纲匹配度只读服务端落库值（card.match_score，随审查结论一起算好）——
   前端不再自己算，前后端各一份迟早漂移。 */
function matchScoreOf(chapter) {
  const s = chapter?.card?.match_score;
  return typeof s === 'number' ? s : null;
}

function MatchBadge({ score }) {
  if (score == null) return null;
  const tone = score >= 90 ? 'good' : score >= 70 ? 'mid' : 'low';
  return (
    <span className={`nvc-match ${tone}`} title="正文对细纲的落实程度（生成后自动终审计算）">
      匹配度 {score}%
    </span>
  );
}
const FB_STAGE = {
  candidate: { text: '候选', color: 'purple' },
  planned: { text: '规划中', color: 'default' },
  planted: { text: '已埋设', color: 'gold' },
  reinforced: { text: '已强化', color: 'blue' },
  paid: { text: '已回收', color: 'green' },
};

/* plant/pay 项兼容「字符串名」与「{name, beat}」 */
const fbName = (it) => (typeof it === 'string' ? it : (it?.name || ''));
const fbNames = (arr) => (arr || []).map(fbName).filter(Boolean);
const _fbBeat = (it) => (typeof it === 'string' ? '' : (it?.beat || ''));

/* 本地草稿输入框：value 仅作初值/外部刷新，输入过程零父级渲染，失焦才回调 */
function LazyInput({ area, value, onSave, ...props }) {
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

/* 总纲弹窗内容：完整阅读 + 编辑 + AI 起草 + 应用草稿 */
function SynModalBody({ novel, uid, onNovelReload, aiRunning, onRunAi,
                        aiDraft, onClearDraft, onDraftText, onOpenGenesis, onClose }) {
  const { message } = AntApp.useApp();
  const [editing, setEditing] = useState(false);
  const [syn, setSyn] = useState(novel.synopsis || '');
  useEffect(() => { setSyn(novel.synopsis || ''); setEditing(false); }, [novel.synopsis]);
  const save = (v) => {
    setSyn(v);
    api('PUT', `/api/novels/${uid}`, { synopsis: v })
      .then((d) => { onNovelReload(d.novel); onClose?.(); })
      .catch((e) => message.error(`总纲保存失败：${e.message}`));
  };
  return (
    <div className="nvo-syn-modal">
      {editing ? (
        <>
          <LazyInput area rows={16} value={syn} maxLength={20000}
                     placeholder="总纲正文（结构按篇幅自适应）……" onSave={save} />
          <div className="nvo-card-foot">
            <Button size="small" type="primary" icon={<CheckOutlined />}
                    onClick={() => save(syn)}>保存并关闭</Button>
            <Button size="small" type="text" onClick={() => setEditing(false)}>取消</Button>
            <span className="nvo-flex" />
            <span className="nvc-hint">失焦即自动保存</span>
          </div>
        </>
      ) : (
        <>
          <div className="nvo-syn-text full">{novel.synopsis || '（还没有总纲）'}</div>
          <div className="nvo-card-foot">
            <Button size="small" icon={<RobotOutlined />} disabled={aiRunning}
                    onClick={() => onRunAi('synopsis_draft')}>AI 起草</Button>
            <button className="nvo-link" onClick={() => onOpenGenesis?.()}>生成全书框架</button>
            <span className="nvo-flex" />
            <Button size="small" type="primary" onClick={() => setEditing(true)}>编辑</Button>
          </div>
          {aiDraft && aiDraft.target === 'synopsis' && (
            <div className="nvo-card nvo-draft" style={{ marginTop: 10 }}>
              <div className="nvo-card-name">AI 草稿（未应用）</div>
              <Input.TextArea rows={6} value={aiDraft.text}
                              onChange={(e) => onDraftText?.(e.target.value)} />
              <div className="nvo-card-foot">
                <span className="nvo-flex" />
                <Button size="small" onClick={onClearDraft}>丢弃</Button>
                <Button size="small" type="primary" icon={<CheckOutlined />}
                        onClick={() => save(aiDraft.text)}>应用</Button>
              </div>
            </div>
          )}
        </>
      )}
    </div>
  );
}

/* 强度条（伏笔 1-10，参考马良的横条） */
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

/* 设定卡：图标 + 名称 + 摘要 + 标签签；点卡片展开编辑（LazyInput 失焦提交） */
function BibleCard({ card, onOpen }) {
  const ex = card.extras || {};
  const [draft, setDraft] = useState({
    name: card.name || '',
    content: card.content || '',
    role: ex.role || '',
    gender: ex.gender || '',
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
    if (Object.keys(payload).length) onUpdate(payload);
  };
  const p = (k) => (v) => commit({ [k]: v });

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
            {card.category === 'character' && ex.gender && (
              <span className="nvb-tag">{ex.gender}</span>)}
            {card.category === 'foreshadow' && (
              <span className={`nvb-tag stage-${ex.status || 'planted'}`}>{stage.text}</span>)}
            {card.category === 'world' && ex.rules && <span className="nvb-tag rule">硬规则</span>}
          </span>
        </div>
        <div className="nvb-desc">{(card.content || '').slice(0, 90) || '（空）'}</div>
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
            {ex.plant_beat && (
              <span className="nvb-beat">埋：{ex.plant_beat}</span>)}
            {ex.pay_beat && (
              <span className="nvb-beat">收：{ex.pay_beat}</span>)}
          </div>
        )}
        {card.category === 'plotline' && (
          <div className="nvb-two col">
            <span className="nvb-beat">
              进度：{ex.progress || '（未记录——写完一章存档时自动写回）'}
            </span>
          </div>
        )}
        {card.category === 'timeline' && (ex.anchors || []).length > 0 && (
          <div className="nvb-two col">
            {ex.anchors.slice(0, 4).map((a, i) => (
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

/* 设定卡编辑表单：Modal 内使用；失焦即存（LazyInput），删除走 onDelete */
function BibleEditForm({ card, onSave, onDelete }) {
  const ex = card.extras || {};
  const [draft, setDraft] = useState({
    name: card.name || '',
    content: card.content || '',
    role: ex.role || '',
    gender: ex.gender || '',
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
            <LazyInput size="small" value={draft.gender || ''} placeholder="性别/年龄"
                       onSave={p('gender')} />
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

/* 伏笔账本：状态机一览（规划中→已埋→已强化→已回收） */
function ForeshadowLedger({ bible }) {
  const fbs = (bible || []).filter((c) => c.category === 'foreshadow');
  if (!fbs.length) {
    return (
      <div className="nv-sec">
        <div className="nv-sec-head">伏笔账本</div>
        <p className="nvc-hint">账本是空的——点「从总纲生成」或手动添加伏笔卡。</p>
      </div>
    );
  }
  const stageOf = (ex) => ex.status || 'planned';
  return (
    <div className="nv-sec">
      <div className="nv-sec-head">
        伏笔账本 <em>{fbs.length} 条</em>
      </div>
      <ul className="nv-ledger">
        {fbs.map((c) => {
          const ex = c.extras || {};
          const st = stageOf(ex);
          const tier = st === 'paid' ? ''
            : ((ex.strength ?? 5) >= 5 ? ' · 必收' : ' · 点缀');
          return (
            <li key={c.id} className={`nv-leg ${st}`}>
              <span className="nv-leg-fb">{ex.fb || 'FB'}</span>
              <div className="nv-leg-main">
                <div className="nv-leg-name">{c.name}</div>
                <div className="nv-leg-meta">
                  强度 {ex.strength ?? 5}/10{tier}
                  {ex.planted_ch ? ` · 埋于第${ex.planted_ch}章` : ''}
                  {ex.suggest_pos ? ` · ${ex.suggest_pos}` : ''}
                </div>
              </div>
              <span className={`nv-leg-st s-${st}`}>
                {{ planned: '规划', planted: '已埋',
                   reinforced: '已强化', paid: '已收' }[st] || st}
              </span>
            </li>
          );
        })}
      </ul>
    </div>
  );
}

/* 本书健康度：统计 + 风险清单（悬空伏笔/低匹配/未归档…） */
function HealthPanel({ uid, refreshKey }) {
  const [data, setData] = useState(null);
  useEffect(() => {
    if (!uid) return;
    let dead = false;
    api('GET', `/api/novels/${uid}/health`)
      .then((d) => { if (!dead) setData(d); })
      .catch(() => {});
    return () => { dead = true; };
  }, [uid, refreshKey]);
  if (!data?.stats) return null;
  const s = data.stats;
  const risks = data.risks || [];
  return (
    <div className="nv-sec">
      <div className="nv-sec-head">健康度</div>
      <div className="nv-kpis">
        <div className="nv-kpi"><b>{s.chapters}</b><span>章节</span></div>
        <div className="nv-kpi"><b>{(s.words / 10000).toFixed(1)}</b><span>万字</span></div>
        <div className="nv-kpi"><b>{s.empty}</b><span>空章</span></div>
        <div className="nv-kpi">
          <b>{s.match_avg != null ? `${s.match_avg}%` : '—'}</b>
          <span>匹配度</span>
        </div>
        <div className="nv-kpi"><b>{s.open_fb}</b><span>未收伏笔</span></div>
        <div className="nv-kpi"><b>{s.issues}</b><span>审查问题</span></div>
      </div>
      {risks.length > 0 ? (
        <ul className="nv-risks">
          {risks.map((r, i) => (
            <li key={i} className={r.level}>
              <i />
              {r.text}
            </li>
          ))}
        </ul>
      ) : (
        <p className="nvc-hint">暂无风险：伏笔有归宿、匹配度正常、正文都已归档。</p>
      )}
    </div>
  );
}

/* 大纲 tab：全局大纲 + 卷纲卡片（含各卷统计与章纲预览，点章纲切章） */
function OutlinePanel({ novel, chapters, uid, chapter, onNovelReload, onSwitchChapter,
                        aiDraft, aiRunning, onRunAi, onClearDraft, onDraftText,
                        planJob, onPlanVolume, onOpenGenesis,
                        onOpenSyn, onOpenVol, healthKey }) {
  const { message } = AntApp.useApp();
  const saveVolumes = (idx, patch) => {
    const volumes = (novel.volumes || []).slice();
    const hit = volumes.find((v) => v.idx === idx);
    const cur = { idx, title: `第${idx}卷`, summary: '', ...(hit || {}), ...patch };
    if (hit) volumes[volumes.indexOf(hit)] = cur;
    else volumes.push(cur);
    api('PUT', `/api/novels/${uid}`, { volumes })
      .then((d) => { onNovelReload(d.novel); return true; })
      .catch((e) => { message.error(`卷纲保存失败：${e.message}`); return false; });
  };
  const volOf = (idx) => (novel.volumes || []).find((v) => v.idx === idx)
    || { idx, title: `第${idx}卷`, summary: '' };
  const volChapters = (idx) => chapters.filter((c) => c.volume_idx === idx);
  const globalNo = (ch) => chapters.findIndex((c) => c.id === ch.id) + 1;

  return (
    <div className="nvo">
      <div className="nvo-card nvo-syn">
        <div className="nvo-card-name"><BookOutlined /> 全局大纲</div>
        <>
            <div className="nvo-syn-text clamp">
              {novel.synopsis || '（还没有总纲——点右上 AI 起草，或点编辑手写）'}
            </div>
            <div className="nvo-card-foot">
              {(novel.synopsis || '').length > 120 && (
                <button className="nvo-link" onClick={() => onOpenSyn?.()}>查看全部</button>
              )}
              <span className="nvo-flex" />
              <Button size="small" icon={<RobotOutlined />} disabled={aiRunning}
                      onClick={() => onRunAi('synopsis_draft')}>AI 起草</Button>
              <button className="nvo-link" title="一段简述 → 总纲 / 人物与世界观 / 伏笔 / 分卷大纲与细纲 / 章节"
                      onClick={() => onOpenGenesis?.()}>生成全书框架</button>
              <button className="nvo-link" onClick={() => onOpenSyn?.()}>编辑</button>
            </div>
        </>
      </div>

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
                <button className="nvo-link"
                        disabled={aiRunning}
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
function CardForm({ chapter, characters = [], openForeshadows = [],
                    reinforcible = [], lastTimeline, onRunAi, aiRunning,
                    issues = null }) {
  const base = chapter.card && Object.keys(chapter.card).length ? chapter.card
    : { characters: [], scene: '', conflict: '',
        foreshadow_ops: { plant: [], reinforce: [], pay: [] },
        time_place: '', suspense: 5, turn: '无', target_words: 3000 };
  const [draft, setDraft] = useState(base);
  const draftRef = useRef(draft);
  const dirtyRef = useRef(false);
  const timerRef = useRef(null);
  const [savedHint, setSavedHint] = useState(false);
  const matchScore = matchScoreOf(chapter, issues);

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
        <MatchBadge score={matchScore} />
        <span className="nvc-hint">
          {matchScore == null ? '生成正文后自动评估匹配度' : '正文对细纲的落实程度'}
        </span>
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
        {savedHint && <span className="nvc-hint">细纲已自动保存</span>}
      </div>
      {chapter.outline && <p className="nvc-hint">章纲：{chapter.outline}</p>}
    </div>
  );
}

const NovelSidePanel = forwardRef(function NovelSidePanel({
  novel, chapters, bible, chapter, currentNo,
  archiveData, issues, aiDraft, aiRunning,
  onApplyArchive, onRunAi, onBibleReload, onNovelReload, onClearDraft, onDraftText,
  onSwitchChapter, planJob, onPlanVolume, onFixIssue, onDismissIssue,
  onOpenGenesis, uid,
}, ref) {
  const [tab, setTab] = useState('bible');
  const [open, setOpen] = useState(false);   // 贴边抽屉：常驻竖排 tab，点开滑出面板
  const [cat, setCat] = useState('character');
  const [query, setQuery] = useState('');
  const [suggestions, setSuggestions] = useState(null);

  const pickTab = (k) => {
    if (k === tab && open) { setOpen(false); return; }
    setTab(k);
    setOpen(true);
  };
  const [bibleModal, setBibleModal] = useState(null);   // {card, isNew}
  const [synModal, setSynModal] = useState(false);
  const [volModal, setVolModal] = useState(null);       // {idx}
  const [cardModal, setCardModal] = useState(false);

  const foreshadows = bible.filter((c) => c.category === 'foreshadow');
  const openForeshadows = foreshadows.filter((c) => (c.extras || {}).status !== 'paid');
  const reinforcible = foreshadows.filter(
    (c) => ['planted', 'reinforced'].includes((c.extras || {}).status));
  const characters = bible.filter((c) => c.category === 'character');

  useImperativeHandle(ref, () => ({
    receiveSuggestions(list) {
      setSuggestions(list || []);
      setTab('bible');
      setOpen(true);       // 提炼建议要让人看见，抽屉自动打开
    },
    openTab(k) {
      if (TAB_LABELS[k]) setTab(k);
      setOpen(true);
    },
    openSyn() {          // 总纲：直达总纲弹窗（点左栏「总纲」）
      setTab('outline');
      setOpen(true);
      setSynModal(true);
    },
    openCard() {         // 细纲：直达本章细纲弹窗
      setTab('card');
      setOpen(true);
      setCardModal(true);
    },
    openBibleCat(c) {    // 人设 / 剧情：直达设定集对应分类
      if (c) setCat(c);
      setTab('bible');
      setOpen(true);
    },
  }), []);

  const counts = Object.fromEntries(CATEGORIES.map((c) => [c.value,
    bible.filter((x) => x.category === c.value).length]));
  const visible = bible.filter((c) => c.category === cat)
    .filter((c) => !query.trim()
      || (c.name || '').includes(query.trim())
      || (c.content || '').includes(query.trim()));

  const addCard = () => setBibleModal({ isNew: true });
  const saveNewCard = async (payload) => {
    try {
      const d = await api('POST', `/api/novels/${uid}/bible`,
        { category: payload._category || cat, name: payload.name || '新设定',
          content: payload.content || '', extras: payload.extras || {} });
      onBibleReload([...bible, d.card]);
      setBibleModal(null);
    } catch (e) { message.error(e.message); }
  };
  const patchCard = (id, patch) => {
    api('PUT', `/api/novels/bible/${id}`, patch)
      .then((d) => onBibleReload(bible.map((c) => (c.id === id ? d.card : c))))
      .catch(() => {});
  };
  const delCard = (id) => {
    api('DELETE', `/api/novels/bible/${id}`)
      .then(() => onBibleReload(bible.filter((c) => c.id !== id)))
      .catch(() => {});
  };
  const adoptSuggestion = async (s) => {
    try {
      const d = await api('POST', `/api/novels/${uid}/bible`,
        { category: s.category, name: s.name, content: s.content });
      onBibleReload([...bible, d.card]);
      setSuggestions((old) => old.filter((x) => x !== s));
    } catch (e) { /* ignore */ }
  };

  return (
    <aside className={`nv-side${open ? ' open' : ''}`}>
      <div className="nv-tabs">
        {[['overview', '总览'], ['bible', '设定'], ['outline', '章纲'],
          ['card', '细纲'], ['archive', '存档']].map(([k, label]) => (
          <button key={k} className={`nv-tab${tab === k && open ? ' on' : ''}`}
                  onClick={() => pickTab(k)}>{label}</button>
        ))}
      </div>
      <div className="nv-tabbody">
        <div className="nv-panel-head">
          <span className="nv-panel-title">{TAB_LABELS[tab]}</span>
          <button className="nv-panel-x" title="收起面板"
                  onClick={() => setOpen(false)}><CloseOutlined /></button>
        </div>
        {tab === 'overview' && (
          <div className="nv-ov">
            <HealthPanel uid={uid}
                         refreshKey={`${chapters.length}:${chapters.reduce((n, c) => n + (c.word_count || 0), 0)}`} />
            <ForeshadowLedger bible={bible} />
          </div>
        )}
        {tab === 'bible' && (
          <div className="nvb">
            <div className="nvb-tools">
              <div className="nvb-search">
                <SearchOutlined />
                <input placeholder="搜索设定…" value={query} maxLength={50}
                       onChange={(e) => setQuery(e.target.value)} />
              </div>
              <button className="nvb-round add" title="新建设定" onClick={addCard}>
                <PlusOutlined />
              </button>
            </div>
            <div className="nvb-acts">
              <Tooltip title="从本章正文提炼未登记的设定">
                <button className="nvb-act" disabled={aiRunning || !(chapter?.word_count || 0)}
                        onClick={() => onRunAi('extract_bible')}>
                  <RobotOutlined /> 提炼本章
                </button>
              </Tooltip>
              <Tooltip title={novel?.synopsis
                ? '从总纲生成人物 / 世界观 / 长线伏笔'
                : '先在「章纲」起草总纲，才能生成设定'}>
                <button className="nvb-act" disabled={aiRunning || !novel?.synopsis}
                        onClick={() => onRunAi('bible_from_synopsis')}>
                  <RobotOutlined /> 从总纲生成
                </button>
              </Tooltip>
            </div>
            <div className="nvb-chips">
              {CATEGORIES.map((c) => (
                <button key={c.value}
                        className={`nvb-chip${cat === c.value ? ' on' : ''}`}
                        onClick={() => setCat(c.value)}>
                  {c.label} {counts[c.value]}
                </button>
              ))}
            </div>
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
                      <button title="忽略" onClick={() => setSuggestions((old) => old.filter((x) => x !== s))}>
                        <CloseOutlined />
                      </button>
                    </span>
                  </div>
                ))}
              </div>
            )}
            {visible.length === 0
              ? <Empty image={Empty.PRESENTED_IMAGE_SIMPLE}
                       description={query ? '没有匹配的设定' : cat === 'character'
                         ? '还没有人物卡——AI 写作只认名册内的人物，先建主要角色' : '暂无卡片'} />
              : visible.map((c) => (
                  <BibleCard key={c.id} card={c}
                             onOpen={(card) => setBibleModal({ card, isNew: false })} />
                ))}
          </div>
        )}
        {tab === 'outline' && (
          <OutlinePanel novel={novel} chapters={chapters} uid={uid} chapter={chapter}
                        onNovelReload={onNovelReload} onSwitchChapter={onSwitchChapter}
                        aiDraft={aiDraft} aiRunning={aiRunning}
                        onRunAi={onRunAi} onClearDraft={onClearDraft}
                        onDraftText={onDraftText}
                        planJob={planJob} onPlanVolume={onPlanVolume}
                        onOpenGenesis={onOpenGenesis}
                        onOpenSyn={() => setSynModal(true)}
                        onOpenVol={(idx) => setVolModal({ idx })}
                        healthKey={`${chapters.length}:${chapters.reduce((n, c) => n + (c.word_count || 0), 0)}`} />
        )}
        {tab === 'card' && (chapter ? (
          <div className="nvb">
            <div className="nvc-match-row">
              <MatchBadge score={matchScoreOf(chapter)} />
              <span className="nvc-hint">
                {matchScoreOf(chapter) == null
                  ? '生成正文后自动评估匹配度'
                  : '正文对细纲的落实程度'}
              </span>
            </div>
            <div className="nvb-card nvb-card-click" onClick={() => setCardModal(true)}
                 role="button" tabIndex={0} onKeyDown={(e) => { if (e.key === 'Enter') setCardModal(true); }}>
              <div className="nvb-main">
                <div className="nvb-name-row"><span className="nvb-name">细纲 · {chapter.title || '本章'}</span></div>
                <div className="nvb-desc">
                  {(chapter.card?.scene || chapter.outline || '点击打开细纲卡片，查看并编辑完整字段').slice(0, 120)}
                </div>
                <div className="nvb-tags">
                  {(chapter.card?.characters || []).slice(0, 6).map((n) => (
                    <span key={n} className="nvb-tag">{n}</span>
                  ))}
                  {chapter.card && <span className="nvb-tag">悬念 {chapter.card.suspense ?? 5}/10</span>}
                </div>
              </div>
            </div>
            <div className="nvc-hint" style={{ marginTop: 8 }}>点上方卡片打开完整细纲弹窗。</div>
          </div>
        ) : (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="先选择一章" />
        ))}
        {tab === 'archive' && (
          <div className="nva">
            {issues && (
              <div className="nva-issues">
                <div className="nva-sec-head">一致性审查{issues.length ? `（${issues.length} 个问题）` : '：通过'}</div>
                {issues.length === 0 && <p className="nvc-hint">未发现名册外人物、时间断裂、硬规则冲突、伏笔错位或细纲未落实项。</p>}
                {issues.map((it, i) => (
                  <div key={i} className="nva-issue">
                    <Tag color="orange">{ISSUE_TYPES[it.type] || it.type}</Tag>
                    <div className="nva-issue-main">
                      <div>{it.detail}</div>
                      {it.quote && <div className="nva-quote">“{it.quote}”</div>}
                      <div className="nva-issue-ops">
                        <button disabled={aiRunning}
                                onClick={() => onFixIssue?.(it)}>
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
                <div className="nva-sec-head">本章存档（确认后写回设定集）</div>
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
                      <p key={u.name}>· {u.name}{u.strength ? `（强度 ${u.strength}/10）` : ''}：{u.content}</p>))}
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
            ) : chapter && (chapter.summary || chapter.timeline) ? (
              /* 已写回的历史：只回显摘要与时间线（明细的真相在设定集里） */
              <div className="nva-diff">
                <div className="nva-sec-head">本章存档（已写回设定集）</div>
                {chapter.summary && (
                  <div className="nva-sec"><b>事件摘要</b><p>{chapter.summary}</p></div>)}
                {chapter.timeline && (
                  <div className="nva-sec"><b>时间推进</b><p>{chapter.timeline}</p></div>)}
                <p className="nvc-hint">
                  人物状态与伏笔账本已并入「设定」页签；想重新提取就再点一次顶栏「存档」。
                </p>
              </div>
            ) : (
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE}
                     description="写完一章后点顶栏「存档」，AI 会提取本章的状态变化、伏笔与摘要，供你确认写回" />
            )}
          </div>
        )}
      </div>
      {/* 设定卡弹窗（查看/编辑/新增） */}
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
          <BibleEditForm
            key={bibleModal.card.id}
            card={bibleModal.card}
            onSave={(patch) => patchCard(bibleModal.card.id, patch)}
            onDelete={() => { delCard(bibleModal.card.id); setBibleModal(null); }} />
        ))}
      </Modal>

      {/* 总纲弹窗（完整阅读 + 编辑） */}
      <Modal open={synModal} footer={null} width={720}
             title="全局大纲" onCancel={() => setSynModal(false)}>
        <SynModalBody novel={novel} uid={uid} onNovelReload={onNovelReload}
                      aiRunning={aiRunning} onRunAi={onRunAi} aiDraft={aiDraft}
                      onClearDraft={onClearDraft} onDraftText={onDraftText}
                      onOpenGenesis={onOpenGenesis}
                      onClose={() => setSynModal(false)} />
      </Modal>

      {/* 卷纲弹窗 */}
      <Modal open={!!volModal} footer={null} width={640}
             title={volModal ? `编辑卷纲` : '卷纲'}
             onCancel={() => setVolModal(null)}>
        {volModal && (
          <div className="nvo-vol-edit nvo-vol-edit-modal">
            <LazyInput size="small" value={(novel.volumes || []).find((v) => v.idx === volModal.idx)?.title || `第${volModal.idx}卷`}
                       onSave={(t) => api('PUT', `/api/novels/${uid}`, {
                         volumes: (novel.volumes || []).map((v) => v.idx === volModal.idx ? { ...v, title: t } : v),
                       }).then((d) => onNovelReload(d.novel))} />
            <LazyInput area size="small" rows={10} value={(novel.volumes || []).find((v) => v.idx === volModal.idx)?.summary || ''}
                       placeholder="本卷摘要（可 AI 汇总）"
                       onSave={(sm) => api('PUT', `/api/novels/${uid}`, {
                         volumes: (novel.volumes || []).map((v) => v.idx === volModal.idx ? { ...v, summary: sm } : v),
                       }).then((d) => onNovelReload(d.novel))} />
          </div>
        )}
      </Modal>

      {/* 细纲弹窗（当前章） */}
      <Modal open={cardModal} footer={null} width={720}
             title={chapter ? `细纲 · ${chapter.title || '本章'}` : '细纲'}
             onCancel={() => setCardModal(false)}>
        {cardModal && chapter && (
          <CardForm key={`${chapter.id}:${chapter.updated_at || 0}`}
                    chapter={chapter} characters={characters}
                    openForeshadows={openForeshadows} reinforcible={reinforcible}
                    lastTimeline={chapters.filter((c) => c.timeline).slice(-1)[0]?.timeline}
                    onRunAi={onRunAi} aiRunning={aiRunning} issues={issues} />
        )}
      </Modal>

    </aside>
  );
});

export default NovelSidePanel;
