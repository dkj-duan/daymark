import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { App as AntApp, Button, DatePicker, Modal, Space, Tag, Tooltip } from 'antd';
import dayjs from 'dayjs';
import {
  GithubOutlined, ReloadOutlined, StarOutlined, ThunderboltOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import PageHead from '../components/PageHead.jsx';
import SegTabs from '../components/SegTabs.jsx';
import { AiText } from '../components/AiText.jsx';
import { BackToTop, FreshAt, PageEmpty, useSkeleton } from '../lib/ui.jsx';
import '../styles/trending.css';

const SCOPES = [
  { value: 'new', label: '新贵榜' },
  { value: 'top', label: '总榜' },
];

const fmtStars = (n) => (n >= 1000 ? `${(n / 1000).toFixed(n >= 10000 ? 0 : 1)}k` : String(n));

/** GitHub 热门项目：新贵榜 / 总榜，本地按天缓存。
 *  设计：先出榜；每个项目「AI 解读」按钮——首次点击生成（README 全文 + 榜单字段），
 *  成功后以**弹窗卡片**展示；已生成的点「查看解读」直接弹窗，结果随缓存保存；
 *  弹窗里「重新解读」强制覆盖旧结果（regen，供提示词升级后刷新旧解读）。 */
export default function TrendingPage({ initialDate = null }) {
  const { message } = AntApp.useApp();
  const [scope, setScope] = useState('new');
  const [date, setDate] = useState(() => initialDate || dayjs().format('YYYY-MM-DD'));
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);          // 刷新
  const [aiRepo, setAiRepo] = useState(null);       // 正在解读的 repo
  const [view, setView] = useState(null);           // 弹窗展示的项目（含 ai）
  const bodyRef = useRef(null);                     // 列表滚动容器（返回顶部监听它）
  const showSkeleton = useSkeleton(loading, { delay: 200, minShow: 260 });
  const today = useMemo(() => dayjs().format('YYYY-MM-DD'), []);
  const isToday = date === today;

  const load = useCallback(async (s, d, force = false) => {
    setLoading(true);
    try {
      const q = `scope=${s}&date=${d}${force ? '&refresh=1' : ''}`;
      const res = await api('GET', `/api/trending?${q}`);
      setData(res);
      if (force && res.ok) message.success(res.cached ? '已读取缓存' : '榜单已刷新');
      if (res.stale_error) message.warning('刷新失败，已回退到当天缓存');
    } catch (e) {
      setData({ ok: false, scope: s, date: d, items: [], llm: '', error: e.message });
    } finally {
      setLoading(false);
    }
  }, [message]);

  useEffect(() => { load(scope, date); }, [scope, date, load]);
  useEffect(() => { setView(null); }, [scope, date]); // 切口径/日期关弹窗
  // 搜索/启动器带 ?date= 跳进来：同步日期（同页再点另一条会更新 prop）
  useEffect(() => {
    if (initialDate && initialDate !== date) setDate(initialDate);
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialDate]);

  const refresh = async () => {
    if (!isToday) return;                          // 历史只读，别覆盖
    setBusy(true);
    await load(scope, date, true);
    setBusy(false);
  };

  const genAi = async (item, regen) => {
    const repo = item.full_name;
    if (!repo) return;
    setAiRepo(repo);
    try {
      const d = await api('POST', '/api/trending/item-summarize',
        { scope, date, repo, ...(regen ? { regen: true } : {}) });
      const mine = (d.items || []).find((x) => x.full_name === repo);
      if (d.llm === 'no_key') {
        message.info('还没配置 AI：到「设置 → 报告与 AI → GitHub 热榜 AI」添加模型连接');
      } else if (mine?.ai) {
        setData((prev) => ({ ...(prev || {}), ...d }));
        setView(mine);                   // 生成成功 → 弹窗卡片展示
        if (regen) message.success('已重新解读');
      } else if (d.error) {
        message.error(d.error);
      }
    } catch (e) {
      message.error(e.message || 'AI 解读失败');
    }
    setAiRepo(null);
  };

  const toggleAi = async (item) => {
    if (!item.full_name) return;
    if (item.ai) {                       // 已解读：直接弹窗（重新解读在弹窗里）
      setView(item);
      return;
    }
    await genAi(item, false);
  };

  const copyAi = async () => {
    try {
      await navigator.clipboard.writeText(view?.ai || '');
      message.success('解读已复制');
    } catch {
      message.error('复制失败');
    }
  };

  const items = data?.items || [];
  const sub = scope === 'new'
    ? `近 7 天创建、按星标排序 · ${date}${isToday ? '（今天）' : '（历史）'}`
    : `全局星标 Top · ${date}${isToday ? '（今天）' : '（历史）'}`;

  return (
    <div className="page-screen trend-page">
      <PageHead
        icon={<GithubOutlined />}
        title="GitHub 热榜"
        sub={sub}
        tools={(
          <>
            <SegTabs items={SCOPES} value={scope} onChange={setScope} ariaLabel="榜单口径" />
            <DatePicker
              className="trend-date"
              value={dayjs(date)}
              allowClear={false}
              format="YYYY-MM-DD"
              placeholder="选择日期"
              disabledDate={(d) => !!(d && d.isAfter(dayjs(), 'day'))}
              onChange={(v) => { if (v) setDate(v.format('YYYY-MM-DD')); }}
            />
            {!isToday && (
              <Button size="small" onClick={() => setDate(today)}>回到今天</Button>
            )}
          </>
        )}
        acts={(
          <>
            <FreshAt time={data?.fetched_at || 0} />
            <Tooltip title={isToday ? '重新抓取今天的榜单（覆盖当天缓存与解读）'
                                    : '历史日期为只读，不能刷新'}>
              <span>
                <Button icon={<ReloadOutlined />} disabled={!isToday}
                        loading={busy} onClick={refresh}>刷新</Button>
              </span>
            </Tooltip>
          </>
        )}
      />

      {showSkeleton ? (
        <div className="trend-skel">
          {[0, 1, 2].map((i) => <div key={i} className="trend-skel-row" />)}
        </div>
      ) : (
        <div className="trend-body" ref={bodyRef}>
          <section className="trend-list">
            {items.map((it, i) => {
              const repo = it.full_name || '';
              const busyOne = aiRepo === repo;
              return (
                <div key={repo || i} className="trend-card card">
                  <div className="trend-row">
                    <a className="trend-item" href={it.url || 'https://github.com'}
                       target="_blank" rel="noreferrer">
                      <span className="trend-rank">{i + 1}</span>
                      <span className="trend-main">
                        <span className="trend-name">
                          <GithubOutlined className="trend-gh" />
                          {it.full_name}
                        </span>
                        {it.desc && <span className="trend-desc">{it.desc}</span>}
                        <span className="trend-meta">
                          {it.lang && <Tag className="trend-lang">{it.lang}</Tag>}
                          {(it.topics || []).slice(0, 4).map((t) => (
                            <Tag key={t} className="trend-topic">{t}</Tag>
                          ))}
                          {it.created_at && <span className="trend-created">{it.created_at} 创建</span>}
                        </span>
                      </span>
                    </a>
                    <div className="trend-side">
                      <span className="trend-stars" title={`${it.stars} stars`}>
                        <StarOutlined /> {fmtStars(it.stars || 0)}
                      </span>
                      <Button
                        size="small"
                        type={it.ai ? 'default' : 'primary'}
                        icon={<ThunderboltOutlined />}
                        loading={busyOne}
                        onClick={() => toggleAi(it)}
                      >
                        {it.ai ? '查看解读' : 'AI 解读'}
                      </Button>
                    </div>
                  </div>
                </div>
              );
            })}
            {!items.length && !loading && (
              <div className="trend-empty-wrap">
                <PageEmpty
                  description={data?.error || '榜单还没有数据'}
                  minHeight={64}
                />
                {isToday && data?.error && (
                  <div className="trend-empty-actions">
                    <Button onClick={refresh} loading={busy}>重试</Button>
                  </div>
                )}
              </div>
            )}
          </section>
        </div>
      )}

      {/* 解读弹窗卡片：生成成功与查看都从这里出 */}
      <Modal
        open={!!view}
        onCancel={() => setView(null)}
        width={680}
        title={view ? (
          <span className="trend-modal-title">
            <GithubOutlined />
            {view.full_name}
            <Tag className="trend-lang"><StarOutlined /> {fmtStars(view.stars || 0)}</Tag>
            {view.lang && <Tag className="trend-lang">{view.lang}</Tag>}
          </span>
        ) : ''}
        footer={(
          <Space>
            {view?.url && (
              <Button href={view.url} target="_blank">在 GitHub 打开</Button>
            )}
            <Button onClick={copyAi}>复制解读</Button>
            <Button loading={aiRepo === view?.full_name}
                    onClick={() => view && genAi(view, true)}>
              重新解读
            </Button>
            <Button type="primary" onClick={() => setView(null)}>关闭</Button>
          </Space>
        )}
      >
        <div className="trend-modal-body">
          <AiText text={view?.ai || ''} />
        </div>
      </Modal>

      {/* 全站统一返回顶部（ui.jsx）：监听列表容器滚动，绝对定位挂本页右下 */}
      <BackToTop containerRef={bodyRef} threshold={160} />
    </div>
  );
}
