/** 工具箱 · 人生进度：把「活了多少」画成一条看得懂的轴。
 *
 *  口径全在后端 vigil/life.py（周岁、闰年生日、周一为一周始、农历换算），这一层
 *  只显示——前端再算一遍日期就会出现两套答案。
 *
 *  版面：页头（身份 + 更新时间 + 刷新）→ 一屏舞台（每日一句 / 人生点阵轴 / 四条节奏 /
 *  统计 / 生日与退休）。**参数全部收进右上角的「个人信息」弹窗**，页面底下不再放
 *  一条参数条——那一条会把舞台压矮，也不属于「看进度」这件事。
 *  舞台不出滚动条：点阵轴是唯一可伸缩块，窗口高低由它吸收，其余各块固定高度。
 *
 *  紧迫感模式只换显示：主数字改成「还剩多少天」、四条节奏与点阵轴统一走红橙、
 *  「还剩」提到「已过」前面；数据与计算一个都不动。
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { usePagePending } from '../components/PagePreparation.jsx';
import {
  App as AntApp, Avatar, Button, DatePicker, Input, InputNumber, Modal, Segmented, Select, Switch,
} from 'antd';
import {
  DeleteOutlined, FieldTimeOutlined, GiftOutlined, HourglassOutlined, ReloadOutlined,
  SyncOutlined, UploadOutlined, UserOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../lib/api.js';
import PageHead from '../components/PageHead.jsx';
import { FreshAt, useSkeleton } from '../lib/ui.jsx';
import { fmtMb, MAX_AVATAR_MB, readImageAsDataURL, shrinkAvatar } from './settings/avatarUtils.js';
import LifeBar from '../features/life/LifeBar.jsx';
import { fmtBig, fmtClock, fmtDayClock, fmtDays, fmtPct, pad2 } from '../features/life/format.js';
import { useCountUp } from '../features/life/useCountUp.js';
import { useNow } from '../features/life/useNow.js';
import '../styles/life.css';

const TONES = ['cyan', 'primary', 'purple', 'gold'];
const MODES = [{ value: 'solar', label: '公历' }, { value: 'lunar', label: '农历' }];
const WEEKDAYS = '一二三四五六日';
/** 紧迫感模式的配色档位：走得越多越红；刚开始的那段留绿色（0.9% 的今天不该报警）。 */
const urgentTone = (pct) => (pct >= 70 ? 'red' : pct >= 45 ? 'orange' : 'green');

/** 一年一格的人生点阵轴 + 下面的十年刻度。
 *  鼠标划过时那一格戴一圈高亮、顶端浮一张跟着走的提示（比原生 title 好认，
 *  也不受 8px 格子宽度限制）——交互思路取自 Bencho 的 StackedBars，
 *  但那边是「四类来源堆叠 + 假数据」，这一页没有那种数据，所以只借交互不搬组件。 */
function LifeAxis({ life }) {
  const [hover, setHover] = useState(null);
  const cells = useMemo(() => Array.from({ length: life.lifespan }, (_, i) => ({
    age: i,
    state: i < life.age ? 'past'
      : i === life.age ? 'now' : i === life.age + 1 ? 'next' : 'future',
  })), [life]);
  const birthYear = Number(life.birth_day.slice(0, 4)) || 0;
  const shift = (age) => (age === 0 ? 'none'
    : age === life.lifespan ? 'translateX(-100%)' : 'translateX(-50%)');
  const onMove = (e) => {
    const r = e.currentTarget.getBoundingClientRect();
    if (!r.width) return;
    const raw = Math.floor(((e.clientX - r.left) / r.width) * life.lifespan);
    const age = Math.max(0, Math.min(life.lifespan - 1, raw));
    setHover((h) => (h === age ? h : age));
  };
  const tip = hover === null ? null : (
    <span
      className="lf-axis-tip"
      style={{ left: `clamp(64px, ${((hover + 0.5) / life.lifespan) * 100}%, calc(100% - 64px))` }}
    >
      <b>{hover} 岁</b>
      <span>
        {hover < life.age ? `${birthYear + hover} 年 · 已经过去`
          : hover === life.age ? `${life.age_start} 起 · 已过 ${fmtPct(life.year_pct)}`
            : `${birthYear + hover} 年 · 还没到`}
      </span>
    </span>
  );
  return (
    <div className="lf-axis-wrap">
      <div
        className="lf-axis"
        role="img"
        aria-label={`人生进度 ${fmtPct(life.pct)}，已过完 ${life.age} 岁`}
        onMouseMove={onMove}
        onMouseLeave={() => setHover(null)}
      >
        {cells.map((c, i) => (
          <span
            key={c.age}
            className={`lf-cell ${c.state}${hover === c.age ? ' is-hot' : ''}`}
            style={{ animationDelay: `${i * 4}ms` }}
          >
            {c.state === 'now' ? <i style={{ height: `${life.year_pct}%` }} /> : null}
          </span>
        ))}
        {tip}
      </div>
      <div className="lf-scale">
        {life.ticks.map((t) => (
          <span key={t.age} style={{ left: `${t.at}%`, transform: shift(t.age) }}>{t.age}</span>
        ))}
      </div>
      {life.marker ? (
        <span
          className={`lf-retire${life.marker.at > 85 ? ' flip' : ''}`}
          style={{ left: `${life.marker.at}%` }}
        >
          <b>{life.marker.label}</b>
        </span>
      ) : null}
    </div>
  );
}

/** 农历出生日期：年 / 月 / 日 三个下拉直接选农历（与倒数日同一口径）。
 *  控件外层用 div 不用 label——label 会把下拉的点击当成"焦点转移"，选一项就自己关了。 */
function LunarField({ birth, disabled, onPick }) {
  const yearOpts = (birth.years || []).map((y) => ({ value: y, label: `${y} 年` }));
  return (
    <div className="lf-lunar">
      <Select
        showSearch
        placeholder="农历年"
        disabled={disabled}
        value={birth.lunar_year || undefined}
        options={yearOpts}
        onChange={(v) => onPick({ lunar_year: v })}
      />
      <Select
        placeholder="月"
        disabled={disabled}
        value={birth.lunar_month || undefined}
        options={birth.months || []}
        onChange={(v) => onPick({ lunar_month: v })}
      />
      <Select
        placeholder="日"
        disabled={disabled}
        value={birth.lunar_day || undefined}
        options={birth.days || []}
        onChange={(v) => onPick({ lunar_day: v })}
      />
    </div>
  );
}

function StatTile({ item, index }) {
  const n = useCountUp(item.value);
  return (
    <div className="lf-stat" style={{ animationDelay: `${100 + index * 45}ms` }}>
      <div className="lf-stat-num">
        <b>{fmtBig(n)}</b>
        <i>{item.unit}</i>
      </div>
      <span className="lf-stat-label">{item.label}</span>
    </div>
  );
}

/** 生日卡：主口径由**录入方式**决定（农历录入就按农历倒数，与倒数日同一套换算），
 *  紧迫感模式只换配色、不许翻口径——否则一开模式生日就「换了个日子」。 */
function BirthdayCard({ b }) {
  if (!b.ok) return null;
  const lunar = b.primary === 'lunar';
  return (
    <section className="lf-card enter">
      <div className="lf-card-head">
        <h3>
          <GiftOutlined />
          {lunar ? '农历生日' : '下一次生日'}
        </h3>
        <span>{lunar ? `农历${b.lunar.text}` : `${b.solar_day} 周${b.weekday}`}</span>
      </div>
      <div className="lf-bd-main">
        <b>{b.days_left === 0 ? '今天' : `${b.days_left} 天后`}</b>
        <span>{b.next_day} · 届时 {b.turning} 岁</span>
      </div>
      <div className="lf-bd-lunar">
        {lunar
          ? `公历 ${b.solar_day} · 还有 ${b.solar_left} 天`
          : (b.lunar.available
            ? `农历${b.lunar.text} · ${b.lunar.next_day} · 还有 ${b.lunar.days_left} 天`
            : <span className="muted">装好 lunar_python 才能看农历生日</span>)}
      </div>
    </section>
  );
}

function RetireCard({ r, urgency }) {
  if (!r.ok) return null;
  return (
    <section className="lf-card enter">
      <div className="lf-card-head">
        <h3>
          <FieldTimeOutlined />
          退休倒计时
        </h3>
        <span>{r.passed ? '已到期' : r.retire_day}</span>
      </div>
      <div className="lf-bd-main">
        <b>{r.passed ? '已经退休' : r.left_text}</b>
        <span>
          {r.work_days > 0
            ? <>还剩 <b>{fmtDays(r.workdays_left)}</b> 个工作日</>
            : '每周工作日填 0，就不算工作日了'}
        </span>
      </div>
      <LifeBar pct={r.pct} tone={urgency ? urgentTone(r.pct) : 'green'} thin showPct={false} />
      <div className="lf-rt-foot">
        <span className="muted">按 {r.retire_age} 岁退休</span>
        <span className="muted">出生到退休走了 {fmtPct(r.pct)}</span>
      </div>
    </section>
  );
}

/** 页头身份块：头像 + 用户名，点开就地改（与「设置 · 个人资料」同一份数据与接口）。 */
/** 走秒时钟：这一页的主题就是「时间在走」，它值得自己占一块位置。
 *  只读本机时间——不是日期数学（周岁/农历那些仍在后端）。 */
function Clock() {
  const now = useNow(1000);
  const d = new Date(now);
  const wd = WEEKDAYS[(d.getDay() + 6) % 7];
  return (
    <div className="lf-clock" title="本机时间，每秒走动">
      <b>
        {pad2(d.getHours())}<em>:</em>{pad2(d.getMinutes())}<em>:</em>
        <i>{pad2(d.getSeconds())}</i>
      </b>
      <span>
        {d.getFullYear()}-{pad2(d.getMonth() + 1)}-{pad2(d.getDate())} 周{wd}
      </span>
    </div>
  );
}

/** 一条节奏卡：每秒把后端给的秒数往前推，条与文字一起走。
 *  只做加减——月末天数、周一为一周始这些口径全在后端，前端不重算日历。 */
function RhythmCard({ row, tone, index, baseMs, urgency }) {
  const tickMs = row.tick === 'sec' ? 1000 : 60000;
  const now = useNow(tickMs);
  const drift = row.tick === 'sec' ? Math.max(0, (now - baseMs) / 1000) : 0;
  const gone = row.elapsed_sec + drift;
  const left = Math.max(0, row.total_sec - gone);
  const pct = row.total_sec ? Math.min(100, (gone / row.total_sec) * 100) : 0;
  const liveElapsed = row.tick === 'sec'
    ? (row.key === 'day' ? fmtClock(gone) : fmtDayClock(gone))
    : row.elapsed;
  const liveLeft = row.tick === 'sec'
    ? (row.key === 'day' ? fmtClock(left) : fmtDayClock(left))
    : row.left;
  return (
    <section className="lf-card enter" style={{ animationDelay: `${40 + index * 40}ms` }}>
      <div className="lf-card-head">
        <h3>{row.label}</h3>
        <span>{row.span}</span>
      </div>
      <LifeBar pct={pct} tone={urgency ? urgentTone(pct) : tone} />
      <div className="lf-rhythm-foot">
        {urgency ? (
          <>
            <span>还剩 <b>{liveLeft}</b></span>
            <span className="muted">已过 {liveElapsed}</span>
          </>
        ) : (
          <>
            <span>已过 <b>{liveElapsed}</b></span>
            <span>还剩 <b>{liveLeft}</b></span>
          </>
        )}
      </div>
    </section>
  );
}


/** 数字输入：焦点内不跟着接口回显改草稿，失焦/回车才提交。 */
function NumInput({ value, min, max, suffix, disabled, onCommit }) {
  const [draft, setDraft] = useState(value);
  const [editing, setEditing] = useState(false);
  useEffect(() => { if (!editing) setDraft(value); }, [value, editing]);
  const commit = () => { if (draft !== value) onCommit(draft); };
  return (
    <InputNumber
      min={min}
      max={max}
      disabled={disabled}
      value={draft}
      addonAfter={suffix}
      onFocus={() => setEditing(true)}
      onChange={(v) => setDraft(v)}
      onPressEnter={commit}
      onBlur={() => { setEditing(false); commit(); }}
    />
  );
}

/** 弹窗里的一行：左标签（可带一句说明）＋ 右控件。 */
function PMRow({ label, hint, children }) {
  return (
    <div className="lf-pm-row">
      <div className="lf-pm-label">
        <span>{label}</span>
        {hint ? <em>{hint}</em> : null}
      </div>
      <div className="lf-pm-ctl">{children}</div>
    </div>
  );
}

/** 农历字段那一行的标题：换算结果与「还差什么」都写在这里，不另占一条横向位置。 */
function birthLabel(birth) {
  if (birth.mode !== 'lunar') return '出生日期';
  if (birth.preview_solar) return `农历 → ${birth.preview_solar}`;
  if (!birth.available) return '农历 · 需要 lunar_python';
  return '农历 · 年月日选齐';
}

/** 个人信息弹窗：身份 + 生日录入 + 人生参数 + 显示模式，全部改完即存。
 *  参数只在这里改（页面底下不再放参数条）；头像与昵称走设置页同一份数据与接口。 */
function ProfileModal({ open, onClose, profile, onProfileSaved, settings, birth, save, saving, go }) {
  const { message } = AntApp.useApp();
  const [name, setName] = useState('');
  const [avatarBusy, setAvatarBusy] = useState(false);
  const fileRef = useRef(null);
  const url = profile?.avatar_url || '';
  useEffect(() => { setName(profile?.name || ''); }, [profile?.name]);

  /* Esc 关弹窗时别再触发全局「Esc 返回工具箱」：在 window 捕获阶段先把它标成已处理，
     antd 的关闭逻辑不看 defaultPrevented，照样会关（踩过：按 Esc 直接跳回工具箱） */
  useEffect(() => {
    if (!open) return undefined;
    const onKey = (e) => { if (e.key === 'Escape') e.preventDefault(); };
    window.addEventListener('keydown', onKey, true);
    return () => window.removeEventListener('keydown', onKey, true);
  }, [open]);

  const saveName = async () => {
    if (name === (profile?.name || '')) return;
    try {
      await api('POST', '/api/settings', { profile: { name } });
      onProfileSaved?.();
    } catch (e) { message.error(e.message || '昵称保存失败'); }
  };
  const upload = async (e) => {
    const file = e.target.files?.[0];
    e.target.value = '';
    if (!file) return;
    if (!/^image\//.test(file.type)) { message.warning('请选择图片文件（PNG / JPEG / WebP）'); return; }
    if (file.size > MAX_AVATAR_MB * 1024 * 1024) {
      message.error(`${fmtMb(file.size)} 超过 ${MAX_AVATAR_MB}MB 限制，没有上传`);
      return;
    }
    setAvatarBusy(true);
    try {
      const image = await shrinkAvatar(await readImageAsDataURL(file), file.size > 200 * 1024);
      const r = await api('POST', '/api/profile/avatar', { image });
      if (!r?.ok && r?.error) message.error(r.error);
      else onProfileSaved?.();
    } catch (err) { message.error(err.message || '头像上传失败'); }
    setAvatarBusy(false);
  };
  const removeAvatar = async () => {
    setAvatarBusy(true);
    try { await api('DELETE', '/api/profile/avatar'); onProfileSaved?.(); }
    catch (e) { message.error(e.message || '移除失败'); }
    setAvatarBusy(false);
  };

  const lunarMode = birth.mode === 'lunar';
  return (
    <Modal
      open={open}
      onCancel={onClose}
      width={560}
      footer={null}
      title="个人信息"
      destroyOnHidden
    >
      <div className="lf-pm">
        <section className="lf-pm-sec">
          <div className="lf-pm-title">身份</div>
          <div className="lf-pm-id">
            <Avatar size={56} src={url || undefined} icon={<UserOutlined />} />
            <div className="lf-pm-id-main">
              <Input
                maxLength={30}
                placeholder="请输入昵称"
                value={name}
                onChange={(e) => setName(e.target.value)}
                onBlur={saveName}
                onPressEnter={saveName}
              />
              <div className="lf-pm-id-btns">
                <Button size="small" icon={<UploadOutlined />} loading={avatarBusy}
                  onClick={() => fileRef.current?.click()}>上传头像</Button>
                {url ? (
                  <Button size="small" danger icon={<DeleteOutlined />} loading={avatarBusy}
                    onClick={removeAvatar}>移除头像</Button>
                ) : null}
              </div>
            </div>
            <input ref={fileRef} type="file" accept="image/png,image/jpeg,image/webp,image/gif"
              style={{ display: 'none' }} onChange={upload} />
          </div>
        </section>

        <section className="lf-pm-sec">
          <div className="lf-pm-title">生日</div>
          <PMRow label="录入方式" hint={lunarMode ? birthLabel(birth) : '公历日期'}>
            <Segmented
              value={birth.mode || 'solar'}
              options={MODES}
              disabled={saving}
              onChange={(v) => save({ birth_mode: v })}
            />
          </PMRow>
          <PMRow label={lunarMode ? '农历日期' : '公历日期'}>
            {lunarMode ? (
              <LunarField
                birth={birth}
                disabled={saving}
                onPick={(patch) => save({ birth_mode: 'lunar', ...patch })}
              />
            ) : (
              <DatePicker
                allowClear={false}
                disabled={saving}
                format="YYYY-MM-DD"
                placeholder="选择出生日期"
                value={settings.birth_day ? dayjs(settings.birth_day) : null}
                disabledDate={(d) => !!d && d.isAfter(dayjs().subtract(1, 'day'))}
                onChange={(d) => save({ birth_day: d ? d.format('YYYY-MM-DD') : '' })}
              />
            )}
          </PMRow>
        </section>

        <section className="lf-pm-sec">
          <div className="lf-pm-title">人生参数与退休</div>
          <PMRow label="预期寿命" hint="人生轴按它算长度">
            <NumInput
              value={settings.lifespan ?? 80}
              min={40}
              max={120}
              suffix="岁"
              disabled={saving}
              onCommit={(v) => save({ lifespan: v })}
            />
          </PMRow>
          <PMRow label="退休年龄" hint="退休倒计时按它算">
            <NumInput
              value={settings.retire_age ?? 60}
              min={40}
              max={75}
              suffix="岁"
              disabled={saving}
              onCommit={(v) => save({ retire_age: v })}
            />
          </PMRow>
          <PMRow label="每周工作日" hint="算剩余多少个工作日">
            <NumInput
              value={settings.work_days ?? 5}
              min={0}
              max={7}
              suffix="天"
              disabled={saving}
              onCommit={(v) => save({ work_days: v })}
            />
          </PMRow>
        </section>

        <section className="lf-pm-sec">
          <div className="lf-pm-title">显示</div>
          <PMRow label="紧迫感模式" hint="暖色 + 剩余优先，只影响显示">
            <Switch
              checked={!!settings.urgency}
              disabled={saving}
              onChange={(v) => save({ urgency: v })}
            />
          </PMRow>
        </section>

        <div className="lf-pm-foot">
          <button
            type="button"
            className="lf-pm-more"
            onClick={() => { onClose(); go('#/settings?section=profile'); }}
          >
            到设置页看完整资料 <span aria-hidden>→</span>
          </button>
          <Button type="primary" onClick={onClose}>完成</Button>
        </div>
      </div>
    </Modal>
  );
}

export default function LifePage({ profile, onProfileSaved, go }) {
  const { message } = AntApp.useApp();
  const [data, setData] = useState(null);
  const [failed, setFailed] = useState(false);
  const [busy, setBusy] = useState(false);
  const [refreshing, setRefreshing] = useState(false);
  const [seq, setSeq] = useState(0);
  const [fresh, setFresh] = useState(0);
  const [pmOpen, setPmOpen] = useState(false);
  const [quote, setQuote] = useState(null);       // 手动换的那句（跨轮询保留，跨天失效）
  const [quoteBusy, setQuoteBusy] = useState(false);
  usePagePending(!data && !failed);
  const showSkel = useSkeleton(!data && !failed, { delay: 200, minShow: 260 });

  const load = useCallback(async () => {
    try {
      setData(await api('GET', '/api/life'));
      setFailed(false);
      setFresh(Date.now());
    } catch (e) {
      setFailed(true);
      message.error(`人生进度读取失败：${e.message}`);
    }
  }, [message]);

  useEffect(() => {
    load();
    /* 「今天还剩 8 小时」精确到分钟就够，60s 一轮足够，别按秒打接口 */
    const t = setInterval(() => { if (!document.hidden) load(); }, 60000);
    return () => clearInterval(t);
  }, [load]);

  const save = useCallback(async (patch) => {
    setBusy(true);
    try {
      await api('POST', '/api/settings', { life: patch });
      setData(await api('GET', '/api/life'));
      setFailed(false);
      setFresh(Date.now());
    } catch (e) {
      message.error(`保存失败：${e.message}`);
    }
    setBusy(false);
  }, [message]);

  /* 手动刷新要看得见：按钮转圈 + 点阵轴重画一遍 + 一道扫光。至少 700ms——
     本地接口几十毫秒就回来，不兜底的话那一下看着就像「点了没反应」。 */
  const refresh = useCallback(async () => {
    setRefreshing(true);
    setSeq((n) => n + 1);
    try {
      await Promise.all([load(), new Promise((r) => { setTimeout(r, 700); })]);
    } finally {
      setRefreshing(false);
    }
  }, [load]);

  /* 换一句：走后端 /api/life/quote（优先一言；拉不到时后端已回落本地句子，
     所以拿到手的永远是一句能显示的）。手动换的那句跨轮询保留，跨天自动失效。 */
  const swapQuote = useCallback(async () => {
    if (quoteBusy) return;
    setQuoteBusy(true);
    try {
      const r = await api('GET', '/api/life/quote');
      if (r?.quote?.text) setQuote({ ...r.quote, day: data?.today || '' });
    } catch (e) {
      message.error(`换一句失败：${e.message}`);
    }
    setQuoteBusy(false);
  }, [quoteBusy, data?.today, message]);

  const st = data?.settings || {};
  const urgency = !!st.urgency;
  const shownQuote = (quote && quote.day === data?.today ? quote : null)
    || data?.quote || { text: '', source: '' };
  const life = data?.life || { ok: false };
  const birth = data?.birth || {};

  return (
    <div className={`page life-screen${urgency ? ' urgent' : ''}${refreshing ? ' is-refreshing' : ''}`}>
      <PageHead
        icon={<HourglassOutlined />}
        title="人生进度"
        sub={life.ok ? `生于 ${st.birth_day} · ${data?.birthday?.age ?? life.age} 岁 · ${urgency ? `还剩 ${fmtDays(life.left_days)} 天` : `已走过 ${fmtPct(life.pct)}`}`
          : '填一个出生日期，看看走到了哪儿'}
        acts={(
          <div className="lf-acts">
            <button
              type="button"
              className="lf-me"
              title="个人信息与人生参数"
              onClick={() => setPmOpen(true)}
            >
              <Avatar size={28} src={profile?.avatar_url || undefined} icon={<UserOutlined />} />
              <span className="lf-me-name">{profile?.name || '个人信息'}</span>
            </button>
            <FreshAt time={fresh} />
            <Button icon={<ReloadOutlined />} loading={refreshing} onClick={refresh}>刷新</Button>
          </div>
        )}
      />

      <div className="lf-stage">
        {!data && showSkel ? <div className="lf-skel" /> : null}
        {!data && !showSkel ? (
          <div className="lf-fail">{failed ? '人生进度读取失败' : '加载中…'}</div>
        ) : null}
        {data ? (
          <>
            <div className="lf-quote enter">
              <p>{shownQuote.text}</p>
              <span>{shownQuote.source}</span>
              <Button
                type="text"
                size="small"
                className="lf-quote-more"
                icon={<SyncOutlined />}
                loading={quoteBusy}
                onClick={swapQuote}
              >
                换一句
              </Button>
            </div>
            {life.ok ? (
              <section className="lf-hero enter">
                <div className="lf-hero-top">
                  <div className="lf-hero-num">
                    <b>{urgency ? fmtDays(life.left_days) : fmtPct(life.pct)}</b>
                    <span>
                      {urgency ? `天后 · ${life.left_text} · 走过 ${fmtPct(life.pct)}`
                        : '这一生长度走完了'}
                    </span>
                  </div>
                  <Clock />
                  <div className="lf-hero-side">
                    <span>走过 <b>{fmtDays(life.lived_days)}</b> 天</span>
                    <span>还剩 <b>{fmtDays(life.left_days)}</b> 天</span>
                    <span>距 {life.milestone.label} 还有 {life.milestone.text}</span>
                  </div>
                </div>
                <LifeAxis key={seq} life={life} />
                <div className="lf-hero-foot">
                  <span>
                    一年一格 · 共 {life.lifespan} 格 · 这一岁（{life.age_start} 起）已过 {fmtPct(life.year_pct)}
                  </span>
                  <span className="muted">按 {life.lifespan} 岁估算，只是把日子数摊开看，不是预测</span>
                </div>
              </section>
            ) : (
              <section className="lf-need enter">
                <HourglassOutlined />
                <h3>还没填出生日期</h3>
                <p>
                  {birth.mode === 'lunar' && !birth.available
                    ? '农历录入需要 lunar_python（装好后可用），或先切回公历录入'
                    : '填一个出生日期，这条轴就画出来了。只存本地，不联网。'}
                </p>
                <Button type="primary" icon={<UserOutlined />} onClick={() => setPmOpen(true)}>
                  填写个人信息
                </Button>
              </section>
            )}

            <div className="lf-rhythm">
              {data.rhythm.map((row, i) => (
                <RhythmCard
                  key={`${row.key}-${seq}`}
                  row={row}
                  index={i}
                  tone={TONES[i % TONES.length]}
                  baseMs={data.now_ms || Date.now()}
                  urgency={urgency}
                />
              ))}
            </div>

            {data.stats.length ? (
              <section className="lf-stats enter">
                {data.stats.map((s, i) => <StatTile key={s.key} item={s} index={i} />)}
              </section>
            ) : null}

            <div className="lf-cards">
              <BirthdayCard key={`bd-${seq}`} b={data.birthday} />
              <RetireCard key={`rt-${seq}`} r={data.retire} urgency={urgency} />
            </div>

            <p className="lf-note enter">
              统计按人均口径从「活过的天数」推出（一日三餐、心跳 72 次/分、呼吸 16 次/分、
              三分之一在睡），只图一乐。
            </p>
          </>
        ) : null}
      </div>

      <ProfileModal
        open={pmOpen}
        onClose={() => setPmOpen(false)}
        profile={profile}
        onProfileSaved={onProfileSaved}
        settings={st}
        birth={birth}
        save={save}
        saving={busy}
        go={go}
      />
    </div>
  );
}
