/* AI 回合时间线：按轮渲染「思考 → 工具调用 → …」，底部挂实时活动。
   会话气泡与任务进度共用。思考是按轮折叠的卡片，工具是带图标的时间线行，
   正在执行的那一步永远有动静（转圈 + 动画点），界面不再像卡死。 */
import React, { useEffect, useState } from 'react';
import {
  BookOutlined, BulbOutlined, CheckOutlined, CheckSquareOutlined,
  CloseOutlined, DownOutlined, EditOutlined, LoadingOutlined,
  SearchOutlined, ThunderboltOutlined, UpOutlined,
} from '@ant-design/icons';

/* 工具名 → [中文标签, 类别]；类别决定图标与配色 */
const TOOL_META = {
  get_book_state: ['查看进度', 'read'], get_note: ['读备忘', 'read'],
  plan_list: ['查计划', 'plan'], get_character: ['查人物', 'read'],
  get_world_rules: ['查规则', 'read'], get_foreshadows: ['查伏笔', 'read'],
  get_timeline: ['查时间线', 'read'], get_plotline: ['查剧情线', 'read'],
  list_chapters: ['章节目录', 'read'], get_chapter_summary: ['读摘要', 'read'],
  get_chapter_text: ['读正文', 'read'], get_open_issues: ['查问题', 'read'],
  run_quality_checks: ['体检', 'read'], full_text_search: ['全文检索', 'search'],
  web_search: ['联网查证', 'search'],
  edit_text: ['替换正文', 'write'], insert_text: ['插入文本', 'write'],
  delete_text: ['删除文本', 'write'], revise_passage: ['润色段落', 'write'],
  set_body: ['覆盖正文', 'write'], register_foreshadow: ['登记伏笔', 'write'],
  update_character_state: ['更新人物', 'write'], upsert_lore: ['补设定', 'write'],
  write_key_fact: ['记关键事实', 'write'], write_note: ['写备忘', 'write'],
  apply_action: ['执行动作', 'write'], fix_issue: ['修复问题', 'write'],
  plan_add: ['加任务', 'plan'], plan_update: ['更新任务', 'plan'],
  generate_chapter: ['写整章（闭环）', 'gen'], write_chapter: ['写正文', 'gen'],
  revise_chapter: ['改正文', 'gen'], continue_chapter: ['续写', 'gen'],
  plan_chapter: ['起草细纲', 'gen'], gen_synopsis: ['起草总纲', 'gen'],
  gen_bible: ['生成设定', 'gen'], gen_volumes: ['生成卷纲', 'gen'],
  plan_foreshadows: ['规划伏笔', 'gen'], review_chapter: ['评审', 'gen'],
  archive_chapter: ['存档写回', 'gen'], polish_chapter: ['润色', 'gen'],
  /* 后补的工具：没登记就会显示成英文原名（如 replan_structure） */
  replan_structure: ['结构复盘', 'plan'], book_review: ['全书审读', 'gen'],
  auto_write: ['自动续写', 'gen'], stop_auto_run: ['叫停续写', 'plan'],
  note_preference: ['记写作偏好', 'write'], upsert_bible: ['补设定卡', 'write'],
};

/* 工具参数摘要：空对象/空数组不算内容（原来会显示成裸的 {}）；
   只留一行能读懂的 —— 参数是给「知道它在干嘛」用的，不是给读 JSON 的 */
const ARGS_MAX = 48;

function argsBrief(ev) {
  const raw = String(ev?.args_brief || '').trim();
  if (!raw || raw === '{}' || raw === '[]' || raw === 'null') return '';
  if (raw.startsWith('{') || raw.startsWith('[')) {
    try {
      const obj = JSON.parse(raw);
      const parts = Object.entries(obj)
        .filter(([, v]) => v !== '' && v !== null && v !== undefined)
        .map(([k, v]) => `${k}=${typeof v === 'object' ? JSON.stringify(v) : v}`);
      return parts.join(' · ').slice(0, ARGS_MAX);
    } catch (e) { /* 不是合法 JSON 就原样显示 */ }
  }
  return raw.slice(0, ARGS_MAX);
}

/** 工具行的完整参数（悬停看全文用；模型给的参数可能很长） */
function argsFull(ev) {
  const raw = String(ev?.args_brief || '').trim();
  return !raw || raw === '{}' || raw === '[]' ? '' : raw;
}

const KIND_ICON = {
  read: <BookOutlined />, search: <SearchOutlined />,
  write: <EditOutlined />, plan: <CheckSquareOutlined />,
  gen: <ThunderboltOutlined />,
};

const fmtMs = (ms) => {
  const n = Number(ms) || 0;
  return n >= 1000 ? `${(n / 1000).toFixed(1)}s` : `${n}ms`;
};

/** 工具名 → 中文标签（状态气泡等处复用） */
export function toolLabel(name) {
  const meta = TOOL_META[name];
  return meta ? meta[0] : (name || '工具');
}

function ThinkCard({ round, live }) {
  const [open, setOpen] = useState(!!live);
  useEffect(() => { if (live) setOpen(true); }, [live]);
  const t = String(round?.text || '');
  if (!t) return null;
  return (
    <div className={`ai-think${open ? ' open' : ''}${live ? ' live' : ''}`}>
      <button type="button" className="ai-think-head"
              onClick={() => setOpen((o) => !o)}>
        <span className="ai-think-ico">
          {live ? <LoadingOutlined spin /> : <BulbOutlined />}
        </span>
        <span className="ai-think-title">
          {live ? `思考中 · 第 ${round?.turn || 1} 轮` : `思考 · 第 ${round?.turn || 1} 轮`}
        </span>
        <span className="ai-think-len">{t.length} 字</span>
        <span className="ai-think-chev">{open ? <UpOutlined /> : <DownOutlined />}</span>
      </button>
      {open && <div className="ai-think-body">{t}</div>}
    </div>
  );
}

function ToolRow({ ev }) {
  const meta = TOOL_META[ev.name];
  const label = meta ? meta[0] : ev.name;
  const kind = meta ? meta[1] : (ev.write ? 'write' : 'read');
  const args = argsBrief(ev);
  const running = ev.ms == null && ev.ok === undefined;
  const tip = [ev.name, argsFull(ev), ev.ok === false ? (ev.result_preview || '') : '']
    .filter(Boolean).join('\n');
  return (
    <div className={`ai-tool ${kind}${ev.ok === false ? ' err' : ''}`
      + `${running ? ' live' : ''}`} title={tip}>
      <span className="ai-tool-ico">{KIND_ICON[kind] || <ThunderboltOutlined />}</span>
      <span className="ai-tool-name">{label}</span>
      {!meta && ev.name && ev.name !== label
        && <span className="ai-tool-raw">{ev.name}</span>}
      {args && <span className="ai-tool-args">{args}</span>}
      <span className="ai-tool-meta">
        {ev.cached && <em className="ai-tag">缓存</em>}
        <em className="ai-ms">
          {running ? <LoadingOutlined spin />
            : ev.ok ? <CheckOutlined /> : <CloseOutlined />}
          {ev.ms != null ? ` ${fmtMs(ev.ms)}` : ''}
        </em>
      </span>
    </div>
  );
}

function ActivityLine({ activity }) {
  if (!activity) return null;
  const meta = TOOL_META[activity.name];
  const text = activity.kind === 'think'
    ? `正在思考 · 第 ${activity.turn || 1} 轮`
    : `正在调用：${meta ? meta[0] : activity.name || '工具'}`;
  return (
    <div className="ai-activity">
      <LoadingOutlined spin />
      <span>{text}</span>
      <i className="ai-dots"><i /><i /><i /></i>
    </div>
  );
}

/** 按轮合并思考与工具调用；轮内顺序：思考 → 工具行。
    工具行数量封顶（默认 6 条）——一次搭骨架能调十几二十个工具，
    全铺开会把气泡撑成一面墙，聊天就看不见正文了。 */
export default function AiTurns({
  thinking = [], events = [], activity = null, streaming = false, cap = 6,
}) {
  const [all, setAll] = useState(false);
  const turns = new Map();
  const slot = (t) => {
    if (!turns.has(t)) turns.set(t, { think: null, tools: [] });
    return turns.get(t);
  };
  (thinking || []).forEach((r) => { slot(r.turn ?? 1).think = r; });
  (events || []).forEach((ev, i) => {
    slot(ev.turn ?? 9999).tools.push({ ev, key: ev.tool_call_id || `t${i}` });
  });
  const order = [...turns.keys()].sort((a, b) => a - b);
  if (!order.length && !activity) return null;
  // 只保留最近 cap 条工具行（正在跑的那步一定在视野内）；思考卡片不算行数
  const flat = [];
  order.forEach((t) => turns.get(t).tools.forEach((it) => flat.push({ t, ...it })));
  const total = flat.length;
  const visible = all ? flat : flat.slice(Math.max(0, total - cap));
  const seen = new Set(visible.map((x) => x.key));
  return (
    <div className="ai-turns">
      {order.map((t) => {
        const g = turns.get(t);
        const isLast = t === order[order.length - 1];
        const rows = g.tools.filter((it) => seen.has(it.key));
        if (!rows.length && !g.think) return null;
        return (
          <div className="ai-turn" key={t}>
            <ThinkCard round={g.think} live={streaming && isLast && !g.tools.length} />
            {rows.map(({ ev, key }) => <ToolRow key={key} ev={ev} />)}
          </div>
        );
      })}
      {total > cap && (
        <button type="button" className="ai-tools-more"
                onClick={() => setAll((v) => !v)}>
          {all ? '收起工具调用' : `展开前面 ${total - cap} 条工具调用`}
        </button>
      )}
      <ActivityLine activity={activity} />
    </div>
  );
}
