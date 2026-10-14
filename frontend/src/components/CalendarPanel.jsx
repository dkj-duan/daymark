import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { App as AntApp, Modal, Spin } from 'antd';
import {
  CheckOutlined, ClockCircleOutlined, FileTextOutlined, GithubOutlined,
  LeftOutlined, RightOutlined, SnippetsOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../lib/api.js';
import '../styles/calendar.css';

const WEEKDAY_CN = ['日', '一', '二', '三', '四', '五', '六'];

/* 格子副标签着色：节日/公历节日红、节气绿、农历灰 */
function labelClass(d) {
  if (d.festivals && d.festivals.length) return 'cal-label fest';
  if (d.term) return 'cal-label term';
  if (d.day_type === 'holiday' && d.holiday) return 'cal-label fest';
  return 'cal-label';
}

function fmtTime(ms) {
  return ms ? dayjs(ms).format('HH:mm') : '';
}

/* 日历弹窗（只读总览，不做新增操作）：
   左＝固定 6×7 月网格，右＝选中日「当天做了什么 / 接下来要做什么」。
   整体尺寸固定——换日期/月份不改变弹窗高度，条目在各自分组内滚动。 */
export default function CalendarPanel({ open, onClose }) {
  const { message } = AntApp.useApp();
  const [ym, setYm] = useState('');
  const [selected, setSelected] = useState('');
  const [month, setMonth] = useState(null);
  const [day, setDay] = useState(null);
  const [dayLoading, setDayLoading] = useState(false);
  const [monthLoading, setMonthLoading] = useState(false);

  const loadMonth = useCallback(async (m) => {
    setMonthLoading(true);
    try {
      setMonth(await api('GET', `/api/calendar/month?ym=${m}`));
    } catch (e) {
      message.error(e.message || '日历加载失败');
    }
    setMonthLoading(false);
  }, [message]);

  const loadDay = useCallback(async (date) => {
    setDayLoading(true);
    try {
      setDay(await api('GET', `/api/calendar/day?date=${date}`));
    } catch (e) {
      message.error(e.message || '日详情加载失败');
    }
    setDayLoading(false);
  }, [message]);

  /* 打开时回到「今天」；月/日数据由下面两个 effect 各拉一次 */
  useEffect(() => {
    if (!open) return;
    setYm(dayjs().format('YYYY-MM'));
    setSelected(dayjs().format('YYYY-MM-DD'));
  }, [open]);

  useEffect(() => {
    if (open && ym) loadMonth(ym);
  }, [open, ym, loadMonth]);

  useEffect(() => {
    if (open && selected) loadDay(selected);
  }, [open, selected, loadDay]);

  const days = month?.days || [];
  /* 跨年网格里个别年份可能「抓取失败 / 尚未发布」——分清提示，别把未发布当故障 */
  const fetchNotes = useMemo(() => {
    const f = month?.fetch || {};
    return Object.values(f)
      .filter((x) => x && (x.error || x.message))
      .map((x) => ({ text: x.error || x.message, warn: !!x.error }));
  }, [month]);

  const selDate = selected ? dayjs(selected) : dayjs();
  const nav = (n) => setYm(dayjs(`${ym}-01`).add(n, 'month').format('YYYY-MM'));

  const goToday = () => {
    setYm(dayjs().format('YYYY-MM'));
    setSelected(dayjs().format('YYYY-MM-DD'));
  };

  const lunar = day?.lunar || {};
  const lunarLine = lunar.gz_year
    ? `${lunar.gz_year}年 ${lunar.gz_month}月 ${lunar.gz_day}日 · 属${lunar.shengxiao}` +
      (lunar.chong ? ` · 冲${lunar.chong}${lunar.sha ? `煞${lunar.sha}` : ''}` : '')
    : '';
  const almanacLine = [lunar.term, ...(lunar.festivals || [])].filter(Boolean).join(' · ');
  const yiText = (lunar.yi || []).slice(0, 6).join(' ');
  const jiText = (lunar.ji || []).slice(0, 6).join(' ');
  const entries = day?.entries || [];
  const todosDone = day?.todos_done || [];
  const todosDue = (day?.todos_due || []).filter((t) => !t.done);
  const todosNext = day?.todos_next || [];
  const counts = day?.counts || {};
  const doneSum = `随手记 ${counts.manual || 0} · 提交 ${counts.git || 0} · 完成 ${counts.done || 0}`;
  const nothingDone = entries.length === 0 && todosDone.length === 0 && !day?.devlog;

  return (
    <Modal
      open={open}
      onCancel={onClose}
      footer={null}
      width={1020}
      centered
      title={null}
      className="cal-modal"
    >
      <div className="cal">
        <header className="cal-head">
          <div className="cal-nav">
            <button type="button" className="cal-icon-btn" title="上一月" onClick={() => nav(-1)}>
              <LeftOutlined />
            </button>
            <div className="cal-ym">{ym ? `${ym.slice(0, 4)}年${Number(ym.slice(5))}月` : ''}</div>
            <button type="button" className="cal-icon-btn" title="下一月" onClick={() => nav(1)}>
              <RightOutlined />
            </button>
            <button type="button" className="cal-today-btn" onClick={goToday}>今天</button>
          </div>
          <div className="cal-legend">
            <span><i className="dot manual" />随手记</span>
            <span><i className="dot git" />提交</span>
            <span><i className="dot done" />完成</span>
            <span className="cal-legend-tag holiday">节日</span>
            <span className="cal-legend-tag makeup">补班</span>
          </div>
        </header>

        {fetchNotes.map((n, i) => (
          <div key={i} className={n.warn ? 'cal-fetch-warn' : 'cal-fetch-note'}>{n.text}</div>
        ))}

        <div className="cal-body">
          {(monthLoading || !month) && (
            <div className="cal-mask">
              <Spin size="small" />
              <span>{month ? '加载中…' : '正在初始化日期数据（首次拉取节假日）…'}</span>
            </div>
          )}
          <div className="cal-grid-wrap">
            <div className="cal-weekrow">
              {['一', '二', '三', '四', '五', '六', '日'].map((w, i) => (
                <span key={w} className={i >= 5 ? 'wknd' : ''}>{w}</span>
              ))}
            </div>
            <div className="cal-grid">
              {days.map((d) => {
                const cls = ['cal-cell'];
                if (d.other_month) cls.push('other');
                if (d.is_today) cls.push('today');
                if (d.date === selected) cls.push('selected');
                if (d.day_type === 'holiday') cls.push('holiday');
                if (d.day_type === 'makeup') cls.push('makeup');
                if (d.week >= 5 && d.day_type === 'work') cls.push('wknd');
                const c = d.counts || {};
                return (
                  <button
                    key={d.date}
                    type="button"
                    className={cls.join(' ')}
                    onClick={() => setSelected(d.date)}
                  >
                    <span className="cal-num">{d.day}</span>
                    {d.day_type === 'makeup' && <i className="cal-badge makeup">班</i>}
                    {d.day_type === 'holiday' && <i className="cal-badge holiday">休</i>}
                    <span className={labelClass(d)}>{d.label || ''}</span>
                    <span className="cal-dots">
                      {c.manual > 0 && <i className="manual" title={`随手记 ${c.manual}`} />}
                      {c.git > 0 && <i className="git" title={`提交 ${c.git}`} />}
                      {c.done > 0 && <i className="done" title={`完成待办 ${c.done}`} />}
                      {c.due > 0 && <span className="cal-due" title={`当天截止 ${c.due} 项`}>待{c.due}</span>}
                    </span>
                  </button>
                );
              })}
            </div>
          </div>

          <aside className={`cal-detail${dayLoading ? ' is-loading' : ''}`}>
            <div className="cal-d-head">
              <span className="cal-d-date">{selDate.format('M月D日')}</span>
              <span className="cal-d-week">周{WEEKDAY_CN[selDate.day()]}</span>
              {selected === dayjs().format('YYYY-MM-DD') && <span className="cal-chip today">今天</span>}
              {day?.day_type === 'holiday' && (
                <span className="cal-chip holiday">{day.holiday || '放假'}</span>
              )}
              {day?.day_type === 'makeup' && (
                <span className="cal-chip makeup">补班{day.target ? ` · ${day.target}` : ''}</span>
              )}
              {dayLoading && <span className="cal-d-load">加载中…</span>}
            </div>

            {(lunarLine || almanacLine) && (
              <div className="cal-almanac">
                {lunarLine && <div className="cal-lunar">{lunarLine}</div>}
                {almanacLine && <div className="cal-lunar">{almanacLine}</div>}
                {(yiText || jiText) && (
                  <div className="cal-yiji">
                    {yiText && (
                      <div className="cal-yiji-row">
                        <span className="yj-tag yi">宜</span>
                        <span className="yj-text">{yiText}</span>
                      </div>
                    )}
                    {jiText && (
                      <div className="cal-yiji-row">
                        <span className="yj-tag ji">忌</span>
                        <span className="yj-text">{jiText}</span>
                      </div>
                    )}
                  </div>
                )}
              </div>
            )}

            <section className="cal-sec grow">
              <div className="cal-sec-title">
                <span>当天做了什么</span>
                <span className="cal-sec-sum">{doneSum}</span>
              </div>
              <div className="cal-list">
                {nothingDone && <div className="cal-empty">这一天还没有记录</div>}
                {day?.devlog && (
                  <div className="cal-row">
                    <FileTextOutlined className="row-ico manual" />
                    <div className="row-title">开发日志</div>
                    <div className="row-meta">{day.devlog.word_count} 字</div>
                  </div>
                )}
                {entries.map((e) => (
                  <div className="cal-row" key={`e-${e.id}`}>
                    {e.source === 'git'
                      ? <GithubOutlined className="row-ico git" />
                      : <SnippetsOutlined className="row-ico manual" />}
                    <div className="row-title">
                      {e.source === 'git' ? (e.excerpt || e.title) : (e.title || e.excerpt)}
                    </div>
                    <div className="row-meta">{fmtTime(e.committed_at || e.created_at)}</div>
                  </div>
                ))}
                {todosDone.map((t) => (
                  <div className="cal-row done-row" key={`d-${t.id}`}>
                    <CheckOutlined className="row-ico done" />
                    <div className="row-title">{t.title}</div>
                    <div className="row-meta">{fmtTime(t.completed_at)}</div>
                  </div>
                ))}
              </div>
            </section>

            <section className="cal-sec">
              <div className="cal-sec-title">
                <span>接下来要做什么</span>
              </div>
              <div className="cal-list">
                {todosDue.length === 0 && todosNext.length === 0 && (
                  <div className="cal-empty">没有待安排的事</div>
                )}
                {todosDue.map((t) => (
                  <div className="cal-row" key={`u-${t.id}`}>
                    <ClockCircleOutlined className="row-ico due" />
                    <div className="row-title">{t.title}</div>
                    <div className="row-meta">
                      {t.due_at ? dayjs(t.due_at).format('M/D HH:mm') : '当天'}
                    </div>
                  </div>
                ))}
                {todosNext.map((t) => (
                  <div className="cal-row" key={`n-${t.id}`}>
                    <ClockCircleOutlined className="row-ico" />
                    <div className="row-title">{t.title}</div>
                    <div className="row-meta">
                      {t.due_at ? dayjs(t.due_at).format('M/D HH:mm') : '未定'}
                    </div>
                  </div>
                ))}
              </div>
            </section>
          </aside>
        </div>
      </div>
    </Modal>
  );
}
