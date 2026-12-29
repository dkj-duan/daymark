/* 鼠标悬停双链笔记预览卡片：支持正文任意 #/notes/<uid> 链接，缓存摘要并一键跳转。 */
import React, { useEffect, useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { Tag } from 'antd';
import { ArrowRightOutlined, FileTextOutlined, FolderOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../../lib/api.js';

const CACHE = new Map();
const CACHE_TTL_MS = 60_000;
const CARD_WIDTH = 320;

function extractNoteUid(anchor) {
  if (!anchor) return '';
  const href = anchor.getAttribute('href') || '';
  const m = href.match(/#\/notes\/([\w-]{8,64})(?:[/?#]|$)/);
  return m ? m[1] : '';
}

function cleanExcerpt(md) {
  return String(md || '')
    .replace(/```[\s\S]*?```/g, ' [代码] ')
    .replace(/!\[[^\]]*\]\([^)]*\)/g, ' [图片] ')
    .replace(/\[([^\]]+)\]\([^)]*\)/g, '$1')
    .replace(/^#{1,6}\s+/gm, '')
    .replace(/[*_~`>-]/g, ' ')
    .replace(/\s+/g, ' ')
    .trim()
    .slice(0, 180);
}

export default function NoteLinkHoverCard({ editor, onOpenNote }) {
  const [hover, setHover] = useState(null); // { uid, rect }
  const [note, setNote] = useState(null);
  const [loading, setLoading] = useState(false);
  const openTimerRef = useRef(null);
  const closeTimerRef = useRef(null);
  const overCardRef = useRef(false);

  const clearTimers = () => {
    if (openTimerRef.current) { clearTimeout(openTimerRef.current); openTimerRef.current = null; }
    if (closeTimerRef.current) { clearTimeout(closeTimerRef.current); closeTimerRef.current = null; }
  };

  useEffect(() => {
    const dom = editor?.view?.dom;
    if (!dom) return undefined;

    const onOver = (e) => {
      const anchor = e.target?.closest?.('a');
      const uid = extractNoteUid(anchor);
      if (!uid || !dom.contains(anchor)) return;
      if (closeTimerRef.current) { clearTimeout(closeTimerRef.current); closeTimerRef.current = null; }
      if (hover?.uid === uid) return;
      if (openTimerRef.current) clearTimeout(openTimerRef.current);
      const rect = anchor.getBoundingClientRect();
      openTimerRef.current = setTimeout(() => {
        setHover({ uid, rect });
      }, 220);
    };

    const onOut = (e) => {
      const anchor = e.target?.closest?.('a');
      if (!anchor || !extractNoteUid(anchor)) return;
      if (openTimerRef.current) { clearTimeout(openTimerRef.current); openTimerRef.current = null; }
      closeTimerRef.current = setTimeout(() => {
        if (!overCardRef.current) setHover(null);
      }, 180);
    };

    dom.addEventListener('mouseover', onOver);
    dom.addEventListener('mouseout', onOut);
    return () => {
      clearTimers();
      dom.removeEventListener('mouseover', onOver);
      dom.removeEventListener('mouseout', onOut);
    };
  }, [editor, hover?.uid]);

  useEffect(() => {
    if (!hover?.uid) { setNote(null); setLoading(false); return undefined; }
    const uid = hover.uid;
    const hit = CACHE.get(uid);
    if (hit && (Date.now() - hit.ts) < CACHE_TTL_MS) {
      setNote(hit.note);
      setLoading(false);
      return undefined;
    }
    let alive = true;
    setLoading(true);
    api('GET', `/api/notes/${uid}`).then(
      (res) => {
        if (!alive) return;
        const n = res?.note || null;
        if (n) {
          if (CACHE.size >= 60) CACHE.delete(CACHE.keys().next().value);
          CACHE.set(uid, { note: n, ts: Date.now() });
        }
        setNote(n);
        setLoading(false);
      },
      () => {
        if (alive) { setNote(null); setLoading(false); }
      },
    );
    return () => { alive = false; };
  }, [hover?.uid]);

  if (!hover) return null;
  const { rect, uid } = hover;
  const below = window.innerHeight - rect.bottom;
  const up = below < 190 && rect.top > below;
  const left = Math.max(10, Math.min(rect.left, window.innerWidth - CARD_WIDTH - 10));
  const top = up ? rect.top - 8 : rect.bottom + 8;
  const tags = String(note?.tags || '').split(',').map((t) => t.trim()).filter(Boolean);
  const excerpt = note ? cleanExcerpt(note.body) : '';

  return createPortal(
    <div
      className="ntt-link-preview"
      data-above={up}
      style={{ left, top }}
      onMouseEnter={() => {
        overCardRef.current = true;
        if (closeTimerRef.current) { clearTimeout(closeTimerRef.current); closeTimerRef.current = null; }
      }}
      onMouseLeave={() => {
        overCardRef.current = false;
        closeTimerRef.current = setTimeout(() => setHover(null), 150);
      }}
    >
      {loading ? (
        <div className="ntt-lp-loading">加载笔记预览…</div>
      ) : note ? (
        <>
          <div className="ntt-lp-head">
            <FileTextOutlined className="ntt-lp-ico" />
            <strong>{note.title || '无标题'}</strong>
          </div>
          <div className="ntt-lp-meta">
            {note.folder && <span><FolderOutlined /> {note.folder}</span>}
            {note.updated_at && <span>更新于 {dayjs(note.updated_at).format('MM-DD HH:mm')}</span>}
          </div>
          {tags.length > 0 && (
            <div className="ntt-lp-tags">
              {tags.slice(0, 4).map((t) => <Tag key={t} bordered={false}>#{t}</Tag>)}
            </div>
          )}
          <div className="ntt-lp-excerpt">
            {excerpt || '（正文暂无内容）'}
          </div>
          <div className="ntt-lp-foot">
            <span>Ctrl + 点击直达</span>
            {onOpenNote && (
              <button
                type="button"
                className="ntt-lp-open"
                onClick={() => { setHover(null); onOpenNote(uid); }}
              >
                打开笔记 <ArrowRightOutlined />
              </button>
            )}
          </div>
        </>
      ) : (
        <div className="ntt-lp-loading">未找到该关联笔记（可能已删除）</div>
      )}
    </div>,
    document.body,
  );
}
