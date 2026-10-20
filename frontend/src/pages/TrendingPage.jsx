import React, { useCallback, useEffect, useMemo, useRef, useState } from 'react';
import { App as AntApp, Button, DatePicker, Input, Modal, Select, Space, Tag, Tooltip } from 'antd';
import dayjs from 'dayjs';
import {
  GithubOutlined, ReloadOutlined, SearchOutlined, StarOutlined, ThunderboltOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import PageHead from '../components/PageHead.jsx';
import SegTabs from '../components/SegTabs.jsx';
import { AiText } from '../components/AiText.jsx';
import { BackToTop, FreshAt, PageEmpty, useSkeleton } from '../lib/ui.jsx';
import '../styles/trending.css';

/* GitHub 热榜：多口径 + 语言维度 + 日环比，本地按天缓存。
 *
 * 口径与语言的**真源在后端**（vigil/trending.py 的 _SCOPE_SPECS / LANGS），随接口一起回，
 * 页签与下拉都由它渲染——以前前端自己手写一份 SCOPES 清单，加一个榜要改两处、迟早漂移
 * （AGENTS.md「同一件事只允许一种实现」）。metaCache 走模块级：二次进入不必等接口
 * 回来才出页签（同截图页 enginesCached 的打法）。
 *
 * 设计：先出榜（不做整榜总结）；每个项目「AI 解读」按钮——首次点击生成（README 全文 +
 * 榜单字段），成功后以**弹窗卡片**展示；已生成的点「查看解读」直接弹窗，结果随缓存保存；
 * 弹窗里「重新解读」强制覆盖旧结果（regen，供提示词升级后刷新旧解读）。 */

let metaCache = null;

const fmtStars = (n) => (n >= 1000 ? `${(n / 1000).toFixed(n >= 10000 ? 0 : 1)}k` : String(n));

const fmtDelta = (n) => {
  const a = Math.abs(n);
  const s = a >= 1000 ? `${(a / 1000).toFixed(a >= 10000 ? 0 : 1)}k` : String(a);
  if (n > 0) return `+${s}`;
  return n < 0 ? `-${s}` : '0';
};

export default function TrendingPage({ initialDate = null, initialLang = null }) {
  const { message } = AntApp.useApp();
  const [meta, setMeta] = useState(metaCache);    // {scopes, langs}：后端注册表给的
  // 初值只是「首屏用哪个口径请求」（与后端 DEFAULT_SCOPE 同一份）；
  // meta 到位后由下面的 effect 校正，口径真源始终在后端
  const [scope, setScope] = useState('hot');
  const [lang, setLang] = useState(initialLang || '');
  const [date, setDate] = useState(() => initialDate || dayjs().format('YYYY-MM-DD'));
  const [data, setData] = useState(null);
  const [loading, setLoading] = useState(true);
  const [busy, setBusy] = useState(false);          // 刷新
  const [aiRepo, setAiRepo] = useState(null);       // 正在解读的 repo
  const [view, setView] = useState(null);           // 弹窗展示的项目（含 ai）
  const [aiQuery, setAiQuery] = useState('');       // AI 找项目：一句话需求
  const [aiRes, setAiRes] = useState(null);         // null=看榜单；对象=AI 搜索结果
  const [aiSearching, setAiSearching] = useState(false);
  const bodyRef = useRef(null);                     // 列表滚动容器（返回顶部监听它）
  const showSkeleton = useSkeleton(loading, { delay: 200, minShow: 260 });
  const today = useMemo(() => dayjs().format('YYYY-MM-DD'), []);
  const isToday = date === today;
  const scopeMeta = useMemo(
    () => (meta?.scopes || []).find((s) => s.value === scope) || null,
    [meta, scope]);

  const load = useCallback(async (s, d, l, force = false) => {
    setLoading(true);
    try {
      const sp = new URLSearchParams({ scope: s, date: d });
      if (l) sp.set('lang', l);
      if (force) sp.set('refresh', '1');
      const res = await api('GET', `/api/trending?${sp}`);
      setData(res);
      if (res.scopes?.length) {
        const m = { scopes: res.scopes, langs: res.langs || [] };
        metaCache = m;
        setMeta(m);
      }
      if (force && res.ok) message.success(res.cached ? '已读取缓存' : '榜单已刷新');
      if (res.stale_error) message.warning('刷新失败，已回退到当天缓存');
    } catch (e) {
      setData({
        ok: false, scope: s, date: d, lang: l, items: [], llm: '', error: e.message,
      });
    } finally {
      setLoading(false);
    }
  }, [message]);

  useEffect(() => { load(scope, date, lang); }, [scope, date, lang, load]);
  useEffect(() => { setView(null); }, [scope, date, lang]); // 切口径/语言/日期关弹窗
  // 搜索/启动器带 ?date=&lang= 跳进来：同步到本地状态（同页再点另一条会更新 prop）
  useEffect(() => {
    if (initialDate && initialDate !== date) setDate(initialDate);
    setLang(initialLang || '');
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [initialDate, initialLang]);

  // 口径清单的真源在后端注册表：万一它改了自己的默认/键名，本地那个初值就作废，
  // 回落到接口给的第一项，别让页签和请求参数对不上
  useEffect(() => {
    const list = meta?.scopes;
    if (list?.length && !list.some((s) => s.value === scope)) setScope(list[0].value);
  }, [meta, scope]);

  const refresh = async () => {
    if (!isToday) return;                          // 历史只读，别覆盖
    setBusy(true);
    await load(scope, date, lang, true);
    setBusy(false);
  };

  const genAi = async (item, regen) => {
    const repo = item.full_name;
    if (!repo) return;
    setAiRepo(repo);
    try {
      const d = await api('POST', '/api/trending/item-summarize',
        { scope, lang, date, repo, ...(regen ? { regen: true } : {}) });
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

  /* AI 找项目：一句话 → 后端翻译成检索条件 → GitHub 结果（覆盖榜单视图）。
     没配 AI Key 后端自动降级为原文直搜，功能永远可用。 */
  const runAiSearch = async () => {
    const q = aiQuery.trim();
    if (!q) {
      message.info('先描述一下想找什么，比如「自托管网盘」');
      return;
    }
    setAiSearching(true);
    setAiRes(null);
    try {
      const d = await api('POST', '/api/trending/ai-search', { q, limit: 20 });
      setAiRes(d);
      if (d.llm === 'no_key') {
        message.info('还没配 AI（设置 → 报告与 AI → GitHub 热榜 AI），本次按原文关键词直搜');
      } else if (d.ok && d.items?.length) {
        message.success(`命中 ${d.total} 个项目，展示前 ${d.items.length} 个`);
      }
    } catch (e) {
      setAiRes({ ok: false, items: [], error: e.message, plan: null });
      message.error(e.message || '搜索失败');
    }
    setAiSearching(false);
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
  const sub = `${scopeMeta?.sub || 'GitHub 热门项目'} · ${date}`
    + `${isToday ? '（今天）' : '（历史）'}`
    + (lang ? ` · ${lang}` : '');

  return (
    <div className="page-screen trend-page">
      <PageHead
        icon={<GithubOutlined />}
        title="GitHub 热榜"
        sub={sub}
        tools={(
          <>
            {meta ? (
              <SegTabs items={meta.scopes} value={scope}
                       onChange={setScope} ariaLabel="榜单口径" />
            ) : (
              <div className="trend-tabs-skel" aria-hidden="true"><i /><i /><i /></div>
            )}
            {(meta?.langs?.length || 0) > 1 && (
              <Select
                className="trend-lang-select"
                value={lang}
                onChange={setLang}
                options={meta.langs.map((l) => ({ value: l.value, label: l.label }))}
              />
            )}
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

      {/* AI 找项目：一句话描述 → 后端用 AI 翻译成检索条件 → GitHub 结果（覆盖榜单视图）。
          没配 AI Key 后端自动降级为原文直搜，这条入口永远可用。 */}
      <div className="trend-ai-bar card">
        <SearchOutlined className="trend-ai-ico" />
        <Input
          className="trend-ai-input"
          value={aiQuery}
          placeholder="用一句话找项目：如「自托管网盘」「AI 代码审查 TypeScript」"
          maxLength={120}
          onChange={(e) => setAiQuery(e.target.value)}
          onPressEnter={runAiSearch}
          allowClear
        />
        <Button type="primary" icon={<ThunderboltOutlined />}
                loading={aiSearching} onClick={runAiSearch}>
          AI 找项目
        </Button>
        {aiRes && <Button onClick={() => setAiRes(null)}>返回榜单</Button>}
      </div>

      {aiSearching ? (
        <div className="trend-skel">
          {[0, 1, 2].map((i) => <div key={i} className="trend-skel-row" />)}
        </div>
      ) : aiRes ? (
        <div className="trend-body" ref={bodyRef}>
          {aiRes.plan?.note && <div className="trend-note">🧭 {aiRes.plan.note}</div>}
          {aiRes.llm === 'no_key' && (
            <div className="trend-note">未配置 AI（设置 → 报告与 AI → GitHub 热榜 AI），本次按原文关键词直搜</div>
          )}
          {!!aiRes.error && <div className="trend-note">搜索失败：{aiRes.error}</div>}
          <section className="trend-list">
            {(aiRes.items || []).map((it) => (
              <div key={it.full_name} className="trend-card card">
                <div className="trend-row">
                  <a className="trend-item" href={it.url || 'https://github.com'}
                     target="_blank" rel="noreferrer">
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
                  </div>
                </div>
              </div>
            ))}
            {!(aiRes.items || []).length && (
              <div className="trend-empty-wrap">
                <PageEmpty
                  description={aiRes.error || '没有找到匹配的项目，换个说法再试'}
                  minHeight={64}
                />
              </div>
            )}
          </section>
        </div>
      ) : (
        showSkeleton ? (
        <div className="trend-skel">
          {[0, 1, 2].map((i) => <div key={i} className="trend-skel-row" />)}
        </div>
      ) : (
        <div className="trend-body" ref={bodyRef}>
          {/* 缺上一期榜单时后端会给一句 note：如实说明哪些字段算不出来，别默默少掉 */}
          {!!items.length && data?.note && (
            <div className="trend-note">{data.note}</div>
          )}
          <section className="trend-list">
            {items.map((it, i) => {
              const repo = it.full_name || '';
              const busyOne = aiRepo === repo;
              const hasDelta = typeof it.delta_stars === 'number';
              // 官方榜自带 gained（页面标注的「今日/本周/本月新增」），有就用它，
              // 没有再退回我们自己两次快照的差
              const gained = Number(it.gained || 0);
              const rank = Number(it.rank_change || 0);
              const streak = Number(it.streak_days || 0);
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
                          {it.new_entry ? <Tag className="trend-tag-new">新进榜</Tag> : null}
                          {rank > 0 ? (
                            <Tag className="trend-tag-up" title={`上一期第 ${i + 1 + rank} 位`}>
                              ↑{rank}
                            </Tag>
                          ) : null}
                          {rank < 0 ? (
                            <Tag className="trend-tag-down" title={`上一期第 ${i + 1 + rank} 位`}>
                              ↓{-rank}
                            </Tag>
                          ) : null}
                          {streak > 0 ? (
                            <Tag className="trend-topic" title={`连续 ${streak} 天都在榜`}>
                              连续 {streak} 天
                            </Tag>
                          ) : null}
                          {it.suspect ? (
                            <Tooltip title={`疑似刷星：${it.suspect}`}>
                              <Tag className="trend-tag-suspect">数据存疑</Tag>
                            </Tooltip>
                          ) : null}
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
                      {(gained > 0 || hasDelta) && (
                        <span className={`trend-delta${
                          gained > 0 || it.delta_stars > 0 ? ' up' : ' down'
                        }`}
                              title={gained > 0
                                ? `官方标注：${gained.toLocaleString()} stars ${it.gain_window || ''}`
                                : `与上一期相比 ${fmtDelta(it.delta_stars)} ★`}>
                          {gained > 0 ? `+${fmtStars(gained)}`
                            : (it.delta_stars === 0 ? '持平' : fmtDelta(it.delta_stars))}
                        </span>
                      )}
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
      ))}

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
            {view.suspect ? (
              <Tooltip title={`疑似刷星：${view.suspect}`}>
                <Tag className="trend-tag-suspect">数据存疑</Tag>
              </Tooltip>
            ) : null}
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
