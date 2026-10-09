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
};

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
  const tip = `${ev.name}${ev.args_brief ? `\n${ev.args_brief}` : ''}`
    + (ev.ok ? '' : `\n${ev.result_preview || ''}`);
  return (
    <div className={`ai-tool ${kind}${ev.ok ? '' : ' err'}`} title={tip}>
      <span className="ai-tool-ico">{KIND_ICON[kind] || <ThunderboltOutlined />}</span>
      <span className="ai-tool-name">{label}</span>
      {!meta && <span className="ai-tool-raw">{ev.name}</span>}
      {ev.args_brief && <span className="ai-tool-args">{ev.args_brief}</span>}
      <span className="ai-tool-meta">
        {ev.cached && <em className="ai-tag">缓存</em>}
        <em className="ai-ms">
          {ev.ok ? <CheckOutlined /> : <CloseOutlined />} {fmtMs(ev.ms)}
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

/** 按轮合并思考与工具调用；轮内顺序：思考 → 工具行。 */
export default function AiTurns({
  thinking = [], events = [], activity = null, streaming = false,
}) {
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
  return (
    <div className="ai-turns">
      {order.map((t) => {
        const g = turns.get(t);
        const isLast = t === order[order.length - 1];
        return (
          <div className="ai-turn" key={t}>
            <ThinkCard round={g.think} live={streaming && isLast && !g.tools.length} />
            {g.tools.map(({ ev, key }) => <ToolRow key={key} ev={ev} />)}
          </div>
        );
      })}
      <ActivityLine activity={activity} />
    </div>
  );
}
