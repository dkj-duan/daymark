/** 工具箱 · 倒数日：倒数日与纪念日的卡片墙。
 *
 *  口径（与后端 vigil/countdowns.py 同源）：倒数日 = 目标日 - 今天（未来为正）；
 *  纪念日 = 今天 - 起始日（已经多少天），并且每年到同月同日高亮为「今天」。
 *  卡片封面走 blobs（内容寻址），URL 带 sha 片段 → 内容变了 URL 才变，可以长缓存。
 *  没有封面时用标题哈希出的色相做底 + 首两字，整面墙才不会「一半是图片一半是空白」。
 */
import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import {
  App as AntApp, Button, DatePicker, Empty, Input, Modal, Popconfirm, Segmented,
  Select, Switch, TimePicker, Tooltip,
} from 'antd';
import {
  CalendarOutlined, CameraOutlined, DeleteOutlined, EditOutlined,
  PlusOutlined, StarOutlined, ThunderboltOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../lib/api.js';
import { bigNumber, isToday as isTodayItem, nextDayText, REPEAT_LABEL } from '../features/countdown/dates.js';
import PageHead from '../components/PageHead.jsx';
import { BackToTop } from '../lib/ui.jsx';
import '../styles/countdown.css';

const KINDS = [
  { value: 'countdown', label: '倒数日' },
  { value: 'anniversary', label: '纪念日' },
];
const REMIND = [
  { value: 0, label: '不提醒' },
  { value: 1, label: '当天' },
  { value: 2, label: '提前 1 天' },
  { value: 3, label: '提前 2 天' },
  { value: 7, label: '提前 7 天' },
];
const REMIND_LABEL = Object.fromEntries(REMIND.map((r) => [r.value, r.label]));
const REPEATS = [
  { value: 'none', label: '不循环' },
  { value: 'week', label: '每周' },
  { value: 'month', label: '每月' },
  { value: 'year', label: '每年' },
];

function hueOf(text) {
  let h = 0;
  for (const ch of String(text || '')) h = (h * 31 + ch.codePointAt(0)) % 360;
  return h;
}
/** 'HH:MM' → TimePicker 的值（不用字符串+format 解析：没装 customParseFormat 插件会得到 Invalid Date） */
const timeValue = (hhmm) => {
  const [h, m] = String(hhmm || '09:00').split(':').map((v) => Number(v) || 0);
  return dayjs().hour(h).minute(m).second(0);
};

/** 卡片封面：方形 + cover 居中裁切。
 *  横竖图混在一面墙里时，只有「统一比例 + 裁切」不会出现空边或模糊带；
 *  完整原图在详情与编辑弹层里看（那边是原比例 + 中性底，不裁也不模糊）。 */
function Cover({ url, hue, title, children }) {
  if (!url) {
    return (
      <div className="cd-cover" style={{ '--hue': hue }}>
        <span className="cd-initial">{(title || '·').slice(0, 2)}</span>
        {children}
      </div>
    );
  }
  return (
    <div className="cd-cover" style={{ '--hue': hue }}>
      <img className="cd-cover-img" src={url} alt="" loading="lazy" />
      {children}
    </div>
  );
}

const lunarMonthOptions = (info) => {
  const opts = (info.months || []).map((label, i) => ({ value: i + 1, label }));
  if (info.leap_month) {
    opts.splice(info.leap_month, 0, {
      value: -info.leap_month,
      label: `闰${(info.months || [])[info.leap_month - 1] || ''}`,
    });
  }
  return opts;
};
const lunarDayOptions = (info) => (info.days || []).map((label, i) => ({ value: i + 1, label }));
const lunarYearOptions = (info) => {
  const top = (info.lunar_year || new Date().getFullYear()) + 1;
  return Array.from({ length: 121 }, (_, i) => ({ value: top - i, label: `${top - i} 年` }));
};

export default function CountdownPage() {
  const { message } = AntApp.useApp();
  const [items, setItems] = useState([]);
  const [loading, setLoading] = useState(true);
  const [editor, setEditor] = useState(null);      // {uid?, title, day, kind, note, remind, remind_at, cover_url}
  const [detail, setDetail] = useState(null);      // 查看详情的条目
  const scrollRef = useRef(null);
  const [saving, setSaving] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [lunarInfo, setLunarInfo] = useState({
    available: false, months: [], days: [], leap_month: 0, lunar_year: 0,
  });

  const load = useCallback(async () => {
    try {
      const d = await api('GET', '/api/countdowns');
      setItems(d.items || []);
    } catch (e) {
      message.error(e.message || '读取失败');
    } finally {
      setLoading(false);
    }
  }, [message]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    const onSyncDone = () => load();
    window.addEventListener('vigil-sync-done', onSyncDone);
    return () => window.removeEventListener('vigil-sync-done', onSyncDone);
  }, [load]);
  useEffect(() => {
    api('GET', '/api/countdowns/status')
      .then((d) => setLunarInfo({
        available: !!d.lunar_available,
        months: d.months || [],
        days: d.days || [],
        leap_month: d.leap_month || 0,
        lunar_year: d.lunar_year || 0,
      }))
      .catch(() => setLunarInfo((cur) => ({ ...cur, available: false })));
  }, []);

  const groups = useMemo(() => {
    const todayItems = [];
    const upcoming = [];
    const passed = [];
    const anniversaries = [];
    for (const it of items) {
      if (it.kind === 'anniversary') {
        (isTodayItem(it) ? todayItems : anniversaries).push(it);
        continue;
      }
      if (it.days_left == null) passed.push(it);          // 一次性且已过
      else if (it.days_left === 0) todayItems.push(it);
      else upcoming.push(it);
    }
    upcoming.sort((a, b) => (a.days_left ?? 0) - (b.days_left ?? 0));
    passed.sort((a, b) => (b.days_since ?? 0) - (a.days_since ?? 0));
    anniversaries.sort((a, b) => (a.days_left ?? 1e9) - (b.days_left ?? 1e9));
    return [
      { key: 'today', title: '今天', items: todayItems },
      { key: 'upcoming', title: '即将到来', items: upcoming },
      { key: 'anniversary', title: '纪念日', items: anniversaries },
      { key: 'passed', title: '已经过去', items: passed },
    ].filter((g) => g.items.length);
  }, [items]);

  const openNew = () => setEditor({
    uid: '', title: '', day: dayjs().add(1, 'month').format('YYYY-MM-DD'),
    kind: 'countdown', note: '', remind: 1, remind_at: '09:00', cover_url: '',
    repeat: 'none', lunar: 0, lunar_y: 0, lunar_m: 0, lunar_d: 0, lunar_preview: '',
    pendingCover: '',                      // 新建时先选的封面：保存后再落到 uid 上
  });

  const openEdit = (it) => {
    setEditor({ ...it, lunar_preview: it.lunar_text ? (it.next_day || it.day) : '' });
    if (it.lunar && it.lunar_m && it.lunar_d) {
      api('GET', `/api/countdowns/lunar?day=${it.day}`)
        .then((d) => setEditor((cur) => (cur ? {
          ...cur, lunar_y: d.y, lunar_m: d.m, lunar_d: d.d, lunar_preview: d.solar,
        } : cur)))
        .catch(() => {});
    }
  };

  /* 打开农历：把当前选的公历日期换算成农历月日种进两个下拉；
     关掉：保留公历 day（之前那份），循环退回不循环 */
  const toggleLunar = async (on) => {
    if (!on) {
      setEditor((cur) => ({ ...cur, lunar: 0, lunar_m: 0, lunar_d: 0, lunar_preview: '' }));
      return;
    }
    try {
      const d = await api('GET',
        `/api/countdowns/lunar?day=${editor.day || dayjs().format('YYYY-MM-DD')}`);
      setEditor((cur) => (cur ? {
        ...cur, lunar: 1, repeat: 'year',
        lunar_y: d.y || lunarInfo.lunar_year, lunar_m: d.m, lunar_d: d.d, lunar_preview: d.solar,
      } : cur));
    } catch (e) {
      message.error(e.message || '农历换算失败');
    }
  };

  /* 改月或日：向后端要「下次落在哪天」，实时显示在输入框旁边 */
  const pickLunar = (y, m, d) => {
    setEditor((cur) => (cur ? { ...cur, lunar_y: y || 0, lunar_m: m || 0, lunar_d: d || 0 } : cur));
    if (!m || !d) return;
    const qs = `/api/countdowns/lunar?m=${m}&d=${d}${y ? `&y=${y}` : ''}`;
    api('GET', qs)
      .then((r) => setEditor((cur) => (cur ? { ...cur, lunar_preview: r.solar } : cur)))
      .catch(() => setEditor((cur) => (cur ? { ...cur, lunar_preview: '' } : cur)));
  };

  const save = async () => {
    if (!editor) return;
    const title = String(editor.title || '').trim();
    if (!title) { message.warning('写个标题吧'); return; }
    if (!editor.day) { message.warning('选个日期'); return; }
    setSaving(true);
    try {
      const payload = {
        title,
        ...(editor.lunar ? null : { day: dayjs(editor.day).format('YYYY-MM-DD') }),
        kind: editor.kind,
        note: editor.note || '',
        remind: editor.remind || 0,
        remind_at: editor.remind_at || '09:00',
        repeat: editor.lunar ? 'year' : (editor.repeat || 'none'),
        lunar: editor.lunar ? 1 : 0,
        ...(editor.lunar
          ? { lunar_m: editor.lunar_m, lunar_d: editor.lunar_d, lunar_y: editor.lunar_y }
          : null),
      };
      const d = editor.uid
        ? await api('PUT', `/api/countdowns/${editor.uid}`, payload)
        : await api('POST', '/api/countdowns', payload);
      const uid = editor.uid || d.item.uid;
      if (editor.pendingCover) {
        // 新建时先选的封面：这里补传（上传接口按 uid 走）
        await api('POST', `/api/countdowns/${uid}/cover`, { image: editor.pendingCover });
      }
      if (!editor.uid) message.success('已添加');
      setEditor(null);
      await load();
    } catch (e) {
      message.error(e.message || '保存失败');
    } finally {
      setSaving(false);
    }
  };

  const remove = async (it) => {
    try {
      await api('DELETE', `/api/countdowns/${it.uid}`);
      message.success('已删除');
      load();
    } catch (e) {
      message.error(e.message || '删除失败');
    }
  };

  const uploadCover = (file) => {
    if (!file || !editor) return;
    if (!editor.uid) {
      // 还没保存：先留在本地预览，保存时跟着创建一起提交
      const reader = new FileReader();
      reader.onload = () => setEditor((cur) => (cur
        ? { ...cur, pendingCover: reader.result, cover_url: reader.result } : cur));
      reader.readAsDataURL(file);
      return;
    }
    const reader = new FileReader();
    reader.onload = async () => {
      setUploading(true);
      try {
        const d = await api('POST', `/api/countdowns/${editor.uid}/cover`, { image: reader.result });
        setEditor((cur) => (cur ? { ...cur, ...d.item } : cur));
        await load();
      } catch (e) {
        message.error(e.message || '封面上传失败');
      } finally {
        setUploading(false);
      }
    };
    reader.readAsDataURL(file);
  };

  const clearCover = async () => {
    if (!editor?.uid) {
      setEditor((cur) => ({ ...cur, cover_url: '', pendingCover: '' }));
      return;
    }
    try {
      const d = await api('DELETE', `/api/countdowns/${editor.uid}/cover`);
      setEditor((cur) => (cur ? { ...cur, ...d.item } : cur));
      await load();
    } catch (e) {
      message.error(e.message || '移除失败');
    }
  };

  const card = (it) => {
    const isToday = isTodayItem(it);
    const { big, unit } = bigNumber(it);
    return (
      <div key={it.uid} className={`cd-card${isToday ? ' is-today' : ''}`}
        style={{ '--hue': hueOf(it.title) }}
        role="button" tabIndex={0}
        onClick={() => setDetail(it)}
        onKeyDown={(e) => {
          if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); setDetail(it); }
        }}>
        <Cover url={it.cover_url} hue={hueOf(it.title)} title={it.title}>
          {it.remind ? (
            <span className="cd-bell" title={`提醒：${REMIND_LABEL[it.remind] || ''} ${it.remind_at}`}>
              <ThunderboltOutlined />
            </span>
          ) : null}
        </Cover>
        <div className="cd-info">
          <div className="cd-title" title={it.title}>{it.title}</div>
          <div className="cd-num">
            <b>{big}</b><span>{unit}</span>
            {it.kind === 'anniversary' && <i className="cd-tag">纪念</i>}
          </div>
          <div className="cd-meta">
            {nextDayText(it)}
            {it.repeat && it.repeat !== 'none' ? ` · ${REPEAT_LABEL[it.repeat] || ''}` : ''}
            {it.lunar_text ? ` · 农历${it.lunar_text}` : ''}
            {it.note ? ` · ${it.note}` : ''}
          </div>
        </div>
        {/* 操作区统一拦冒泡：Popconfirm 的确认按钮虽是 portal 渲染在 body 下，
            React 事件仍沿组件树冒回卡片 → 删除完会把编辑弹窗又弹出来（真实反馈） */}
        <div className="cd-acts" onClick={(e) => e.stopPropagation()}>
          <Tooltip title="编辑">
            <Button size="small" type="text" icon={<EditOutlined />}
              onClick={(e) => { e.stopPropagation(); openEdit(it); }} />

          </Tooltip>
          <Popconfirm title="删除这个日子？" description="同步后其它设备也会消失"
            okText="删除" okButtonProps={{ danger: true }} cancelText="取消"
            onConfirm={() => remove(it)}>
            <Button size="small" type="text" danger icon={<DeleteOutlined />}
              onClick={(e) => e.stopPropagation()} />
          </Popconfirm>
        </div>
      </div>
    );
  };

  return (
    <div className="page cd-screen">
      <PageHead
        icon={<CalendarOutlined />}
        title="倒数日"
        sub="纪念日与倒数日 —— 重要的事，一眼看到还剩几天"
        acts={(
          <Button type="primary" icon={<PlusOutlined />} onClick={openNew}>新建</Button>
        )}
        stats={<span>共 <b>{items.length}</b> 个日子</span>}
      />

      <div className="cd-scroll" ref={scrollRef}>
        {loading ? null : items.length === 0 ? (
          <div className="cd-empty">
            <Empty description={(
              <span>
                还没有记下任何日子<br />
                <em>生日、纪念日、考试、发版……写下来就不会忘</em>
              </span>
            )} />
            <Button type="primary" icon={<PlusOutlined />} onClick={openNew}>记下第一个日子</Button>
          </div>
        ) : groups.map((g) => (
          <section key={g.key} className="cd-group">
            <div className="cd-group-head">
              <span className="cd-group-title">
                {g.key === 'today' ? <StarOutlined /> : null}
                {g.title}
              </span>
              <span className="cd-group-count">{g.items.length}</span>
            </div>
            <div className="cd-grid">{g.items.map(card)}</div>
          </section>
        ))}
      </div>
      <BackToTop containerRef={scrollRef} threshold={240} />

      {/* 查看详情：封面完整大图 + 全部字段；编辑/删除从这里进 */}
      <Modal open={!!detail} footer={null} width={560} className="cd-detail-modal"
        onCancel={() => setDetail(null)} destroyOnClose>
        {detail ? (
          <div className="cd-detail">
            <div className={`cd-banner${detail.cover_url ? ' has' : ''}`}
              style={{ '--hue': hueOf(detail.title) }}>
              {detail.cover_url ? (
                <img className="cd-banner-img" src={detail.cover_url} alt="" />
              ) : (
                <span className="cd-initial">{(detail.title || '·').slice(0, 2)}</span>
              )}
            </div>
            <div className="cd-detail-head">
              <h3>{detail.title}</h3>
              <div className="cd-detail-num">
                <b>{bigNumber(detail).big}</b>
                <span>{bigNumber(detail).unit}</span>
              </div>
            </div>
            <div className="cd-detail-meta">
              <div><span>日期</span><b>{nextDayText(detail)}</b></div>
              {detail.repeat && detail.repeat !== 'none' ? (
                <div><span>循环</span><b>{REPEAT_LABEL[detail.repeat]}</b></div>
              ) : null}
              {detail.lunar_text ? <div><span>农历</span><b>{detail.lunar_text}</b></div> : null}
              <div>
                <span>提醒</span>
                <b>{detail.remind
                  ? `${REMIND_LABEL[detail.remind] || ''} ${detail.remind_at}`.trim()
                  : '不提醒'}</b>
              </div>
              {detail.note ? <div><span>备注</span><b>{detail.note}</b></div> : null}
            </div>
            <div className="cd-detail-acts">
              <Popconfirm title="删除这个日子？" description="同步后其它设备也会消失"
                okText="删除" okButtonProps={{ danger: true }} cancelText="取消"
                onConfirm={() => { const it = detail; setDetail(null); remove(it); }}>
                <Button danger>删除</Button>
              </Popconfirm>
              <div className="cd-detail-right">
                <Button onClick={() => setDetail(null)}>关闭</Button>
                <Button type="primary" icon={<EditOutlined />}
                  onClick={() => { const it = detail; setDetail(null); openEdit(it); }}>
                  编辑
                </Button>
              </div>
            </div>
          </div>
        ) : null}
      </Modal>

      <Modal
        open={!!editor}
        title={editor?.uid ? '编辑日子' : '记一个日子'}
        onCancel={() => setEditor(null)}
        onOk={save}
        okText="保存"
        cancelText="取消"
        confirmLoading={saving}
        width={540}
        className="cd-edit-modal"
        destroyOnClose
      >
        {editor ? (
          <div className="cd-form">
            {/* 封面横幅：整张图完整显示（contain），空出来的边用同图模糊铺底 */}
            <div className={`cd-banner${editor.cover_url ? ' has' : ''}`}
              style={{ '--hue': hueOf(editor.title) }}>
              {editor.cover_url ? (
                <img className="cd-banner-img" src={editor.cover_url} alt="" />
              ) : (
                <label className="cd-banner-empty">
                  <CameraOutlined />
                  <span>加一张封面（可选）</span>
                  <em>PNG / JPEG / WebP，20MB 内</em>
                  <input type="file" accept="image/png,image/jpeg,image/webp,image/gif" hidden
                    onChange={(e) => { uploadCover(e.target.files?.[0]); e.target.value = ''; }} />
                </label>
              )}
              {editor.cover_url ? (
                <div className="cd-banner-acts">
                  <label className="ant-btn ant-btn-default ant-btn-sm cd-upload">
                    <CameraOutlined />
                    <span>{uploading ? '上传中…' : '换封面'}</span>
                    <input type="file" accept="image/png,image/jpeg,image/webp,image/gif" hidden
                      onChange={(e) => { uploadCover(e.target.files?.[0]); e.target.value = ''; }} />
                  </label>
                  <Button size="small" onClick={clearCover}>移除</Button>
                </div>
              ) : null}
            </div>

            <div className="cd-form-sec">基本信息</div>
            <div className="cd-field">
              <span>标题</span>
              <Input value={editor.title} maxLength={30} placeholder="例如：春节、公司成立日"
                onChange={(e) => setEditor((cur) => ({ ...cur, title: e.target.value }))} />
            </div>
            <div className="cd-field">
              <span>类型</span>
              <Segmented options={KINDS} value={editor.kind} block
                onChange={(v) => setEditor((cur) => ({ ...cur, kind: v }))} />
            </div>
            <div className="cd-form-sec">时间</div>
            <div className="cd-field">
              <span>{editor.lunar ? '农历日期' : (editor.kind === 'anniversary' ? '起始日期' : '目标日期')}</span>
              {editor.lunar ? (
                <div className="cd-field-col">
                  <div className="cd-field-row">
                    <Select value={editor.lunar_y || undefined} style={{ width: 112 }}
                      placeholder="年" showSearch
                      options={lunarYearOptions(lunarInfo)}
                      onChange={(v) => pickLunar(v, editor.lunar_m, editor.lunar_d)} />
                    <Select value={editor.lunar_m || undefined} style={{ width: 112 }}
                      placeholder="月"
                      options={lunarMonthOptions(lunarInfo)}
                      onChange={(v) => pickLunar(editor.lunar_y, v, editor.lunar_d)} />
                    <Select value={editor.lunar_d || undefined} style={{ width: 104 }}
                      placeholder="日"
                      options={lunarDayOptions(lunarInfo)}
                      onChange={(v) => pickLunar(editor.lunar_y, editor.lunar_m, v)} />
                  </div>
                  <span className="cd-hint cd-lunar-preview">
                    {editor.lunar_preview ? `公历 ≈ ${editor.lunar_preview}` : '选完年月日自动换算公历'}
                  </span>
                </div>
              ) : (
                <DatePicker allowClear={false} style={{ width: '100%' }}
                  value={editor.day ? dayjs(editor.day) : null}
                  onChange={(v) => setEditor((cur) => ({ ...cur, day: v ? v.format('YYYY-MM-DD') : '' }))} />
              )}
            </div>
            <div className="cd-field">
              <span>循环</span>
              <div className="cd-field-row">
                <Select value={editor.lunar ? 'year' : (editor.repeat || 'none')}
                  options={REPEATS} style={{ width: 132 }}
                  disabled={!!editor.lunar}
                  onChange={(v) => setEditor((cur) => ({ ...cur, repeat: v }))} />
                <Tooltip title={lunarInfo.available ? '按农历月日重复（生日、祭日）'
                  : '农历换算需要 lunar_python，当前环境未安装'}>
                  <span className="cd-lunar">
                    <Switch size="small" checked={!!editor.lunar} disabled={!lunarInfo.available}
                      onChange={toggleLunar} />
                    农历
                  </span>
                </Tooltip>
              </div>
            </div>
            <div className="cd-form-sec">提醒与备注</div>
            <div className="cd-field">
              <span>提醒</span>
              <div className="cd-field-row">
                <Select value={editor.remind || 0} options={REMIND}
                  style={{ width: 132 }}
                  onChange={(v) => setEditor((cur) => ({ ...cur, remind: v }))} />
                <TimePicker format="HH:mm" allowClear={false} minuteStep={5}
                  disabled={!editor.remind}
                  value={timeValue(editor.remind_at)}
                  onChange={(v) => setEditor((cur) => ({ ...cur, remind_at: v ? v.format('HH:mm') : '09:00' }))} />
              </div>
            </div>
            <div className="cd-field">
              <span>备注</span>
              <Input.TextArea value={editor.note} rows={3} maxLength={200}
                placeholder="留一句话，卡片上会显示"
                onChange={(e) => setEditor((cur) => ({ ...cur, note: e.target.value }))} />
            </div>
          </div>
        ) : null}
      </Modal>
    </div>
  );
}
