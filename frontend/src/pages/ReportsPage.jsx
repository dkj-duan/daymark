import React, { useCallback, useEffect, useRef, useState } from 'react';
import { usePageInitialLoads, usePagePending } from '../components/PagePreparation.jsx';
import { App as AntApp } from 'antd';
import { FundProjectionScreenOutlined } from '@ant-design/icons';
import '../styles/reports.css';
import { api } from '../lib/api.js';
import PageHead from '../components/PageHead.jsx';
import TabSearch from '../components/TabSearch.jsx';
import { Hi, searchSnippet } from '../lib/search.jsx';
import ReportLibrary from '../features/reports/ReportLibrary.jsx';
import ReportWorkbench from '../features/reports/ReportWorkbench.jsx';
import {
  REPORT_KINDS, currentPeriod, kindLabel, periodAnchor,
} from '../lib/reportPeriod.js';

const KIND_KEY = 'vigil.reports.kind';
const LIB_KEY = 'vigil.reports.lib';

function latestOf(rows, kind) {
  return (rows || [])
    .filter((r) => r.kind === kind)
    .sort((a, b) => (
      periodAnchor(kind, b.period).valueOf() - periodAnchor(kind, a.period).valueOf()
    ))[0];
}

export default function ReportsPage({ kind, period, current, refine, q: qProp, hl }) {
  const { message } = AntApp.useApp();
  const savedKind = sessionStorage.getItem(KIND_KEY);
  const [activeKind, setActiveKind] = useState(
    REPORT_KINDS.includes(kind) ? kind
      : REPORT_KINDS.includes(savedKind) ? savedKind : 'weekly');
  const [activePeriod, setActivePeriod] = useState(period || null);
  const [archives, setArchives] = useState(null);
  const [counts, setCounts] = useState({});
  const [projects, setProjects] = useState([]);
  const [view, setView] = useState(null);
  const [viewLoading, setViewLoading] = useState(false);
  const [viewSettled, setViewSettled] = useState('');
  usePagePending(archives === null || !activePeriod || viewSettled !== `${activeKind}:${activePeriod}`);
  const [scope, setScope] = useState({ mode: 'work', project_ids: [] });
  const [scopeDirty, setScopeDirty] = useState(false);
  const [libraryOpen, setLibraryOpen] = useState(() => localStorage.getItem(LIB_KEY) !== '0');
  const [refineOpen, setRefineOpen] = useState(!!refine);
  const [q, setQ] = useState(qProp || '');
  const [hits, setHits] = useState(null);
  const [hitBusy, setHitBusy] = useState(false);
  const [hlTerm, setHlTerm] = useState(hl || '');
  const viewSeq = useRef(0);
  const previewSeq = useRef(0);
  const previewTimer = useRef(null);
  const searchTimer = useRef(null);

  useEffect(() => { sessionStorage.setItem(KIND_KEY, activeKind); }, [activeKind]);
  useEffect(() => { localStorage.setItem(LIB_KEY, libraryOpen ? '1' : '0'); }, [libraryOpen]);
  // 已经在报告页时再走 #/generate?refine=1 / 启动器精修入口，state 不会重跑初始值
  useEffect(() => { if (refine) setRefineOpen(true); }, [refine]);

  const loadArchives = useCallback(async () => {
    try {
      const d = await api('GET', '/api/report/list?limit=1000');
      setArchives(d.reports || []);
      setCounts(d.counts || {});
    } catch (e) {
      setArchives([]);
      message.error(e.message);
    }
  }, [message]);

  const loadProjects = useCallback(async () => {
    try {
      const d = await api('GET', '/api/report/projects');
      setProjects(d.projects || []);
    } catch { /* 项目列表失败不挡报告查看；范围选择器会显示空态 */ }
  }, []);

  usePageInitialLoads(loadArchives, loadProjects);

  // 外部深链：kind/period 变化时同步内部状态
  useEffect(() => {
    if (kind && REPORT_KINDS.includes(kind)) {
      setActiveKind(kind);
      if (period) setActivePeriod(period);
      else if (kind !== activeKind) {
        setActivePeriod(latestOf(archives, kind)?.period || currentPeriod(kind));
      }
    } else if (period) {
      setActivePeriod(period);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [kind, period]);

  useEffect(() => {
    if (current && !period) setActivePeriod(currentPeriod(activeKind));
  }, [current, period, activeKind]);

  // 无深链时：优先最近一份存档，其次本期
  useEffect(() => {
    if (activePeriod || !archives) return;
    if (period) { setActivePeriod(period); return; }
    if (current) { setActivePeriod(currentPeriod(activeKind)); return; }
    const latest = latestOf(archives, activeKind);
    setActivePeriod(latest?.period || currentPeriod(activeKind));
  }, [archives, activePeriod, activeKind, period, current]);

  const loadView = useCallback(async () => {
    if (!activeKind || !activePeriod) return;
    const seq = ++viewSeq.current;
    setViewLoading(true);
    try {
      const d = await api('GET',
        `/api/report/view?kind=${encodeURIComponent(activeKind)}&period=${encodeURIComponent(activePeriod)}`);
      if (seq !== viewSeq.current) return;
      setView(d);
      if (d.exists && d.meta?.scope) {
        setScope({
          mode: d.meta.scope.mode || 'work',
          project_ids: d.meta.scope.project_ids || [],
        });
      } else {
        setScope({ mode: 'work', project_ids: [] });
      }
      setScopeDirty(false);
    } catch (e) {
      if (seq === viewSeq.current) message.error(e.message);
    } finally {
      if (seq === viewSeq.current) {
        setViewSettled(`${activeKind}:${activePeriod}`);
        setViewLoading(false);
      }
    }
  }, [activeKind, activePeriod, message]);

  useEffect(() => { loadView(); }, [loadView]);

  // 切周期后，上一期还没返回的范围预览不能落到新周期上。
  // 范围胶囊不在这里清空——等 loadView 拿到新数据一起换，
  // 否则切换瞬间会闪一下「全部工作项目」默认值（2026-10-23 反馈）。
  useEffect(() => {
    previewSeq.current += 1;
    if (previewTimer.current) clearTimeout(previewTimer.current);
  }, [activeKind, activePeriod]);

  useEffect(() => {
    if (!activePeriod) return;
    const sp = new URLSearchParams({ kind: activeKind, period: activePeriod });
    const hash = `#/reports?${sp.toString()}`;
    if (location.hash !== hash) location.replace(hash);
  }, [activeKind, activePeriod]);

  const reloadAll = useCallback(async () => {
    if (previewTimer.current) clearTimeout(previewTimer.current);
    previewSeq.current += 1;
    await Promise.all([loadArchives(), loadView()]);
  }, [loadArchives, loadView]);

  const pickKind = useCallback((next) => {
    if (next === activeKind) return;
    setActiveKind(next);
    const latest = latestOf(archives, next);
    setActivePeriod(latest?.period || currentPeriod(next));
    setScope({ mode: 'work', project_ids: [] });
    setScopeDirty(false);
    setRefineOpen(false);
  }, [activeKind, archives]);

  const changeScope = useCallback((next) => {
    setScope(next);
    previewSeq.current += 1;
    if (previewTimer.current) clearTimeout(previewTimer.current);
    if (view?.exists) {
      setScopeDirty(true);
      return;
    }
    setScopeDirty(false);
    const seq = previewSeq.current;
    previewTimer.current = setTimeout(async () => {
      try {
        const r = await api('POST', '/api/report/generate', {
          kind: activeKind,
          period: activePeriod,
          preview: true,
          use_llm: false,
          scope: next.mode || 'work',
          project_ids: next.project_ids || [],
        });
        if (seq !== previewSeq.current) return;
        setView((v) => ({
          ...(v || {}), kind: activeKind, period: activePeriod,
          md: r.md, exists: false, source: r.source, meta: r.meta || {},
        }));
      } catch (e) {
        if (seq === previewSeq.current) message.error(e.message);
      }
    }, 280);
  }, [activeKind, activePeriod, view?.exists, message]);

  useEffect(() => () => {
    if (previewTimer.current) clearTimeout(previewTimer.current);
    if (searchTimer.current) clearTimeout(searchTimer.current);
  }, []);

  const runSearch = useCallback((term) => {
    const t = String(term || '').trim();
    if (searchTimer.current) clearTimeout(searchTimer.current);
    if (!t) { setHits(null); setHitBusy(false); return; }
    setHitBusy(true);
    searchTimer.current = setTimeout(async () => {
      searchTimer.current = null;
      try {
        const d = await api('GET', `/api/report/list?limit=50&q=${encodeURIComponent(t)}`);
        setHits((d.reports || []).map((r) => ({
          key: `${r.kind}-${r.period}`,
          kind: r.kind,
          period: r.period,
          day: r.label || r.period,
          title: `${kindLabel(r.kind)} · ${r.label || r.period}`,
          sub: r.excerpt,
          tag: r.kind_label,
        })));
      } catch (e) { message.error(e.message); setHits([]); }
      setHitBusy(false);
    }, 300);
  }, [message]);

  useEffect(() => { if (qProp) { setQ(qProp); runSearch(qProp); } /* eslint-disable-next-line */ }, [qProp]);

  const pickHit = (it) => {
    setHlTerm(q.trim());
    setQ('');
    setHits(null);
    setActiveKind(it.kind);
    setActivePeriod(it.period);
  };

  const currentView = view && view.kind === activeKind && view.period === activePeriod
    ? view : null;
  // 切类型/周期时上一份正文先顶着，避免出现一帧空白或加载占位（「屏闪」）。
  // 不能等 viewLoading：那是 effect 里才置 true 的，中间会先渲染一帧空正文。
  const staleView = !currentView ? view : null;

  return (
    <div className="page-screen reports-page">
      <PageHead
        icon={<FundProjectionScreenOutlined />}
        title="报告"
        sub="周报 / 月报 / 季报 / 年报"
        stats={(
          <span>
            共 <b>{archives?.length || 0}</b> 份报告
            {archives?.length ? <span className="report-head-hint"> · 周/月/季/年归档</span> : null}
          </span>
        )}
        tools={(
          <TabSearch
            q={q}
            onQ={(v) => { setQ(v); runSearch(v); }}
            onSearch={runSearch}
            items={hits}
            busy={hitBusy}
            align="right"
            placeholder="搜索报告（正文 / 周期）"
            hint={hits ? ' · 点一条打开报告' : ''}
            renderItem={(it) => (
              <>
                <span className="tss-day">{it.day}</span>
                <span className="tss-main">
                  <span className="tss-t"><Hi text={it.title} q={q} /></span>
                  <span className="tss-sub"><Hi text={searchSnippet(it.sub, q, 80)} q={q} /></span>
                </span>
                <span className="tss-tag">{it.tag}</span>
              </>
            )}
            onPick={pickHit}
          />
        )}
      />

      <div className={`reports-workspace${libraryOpen ? '' : ' lib-collapsed'}${refineOpen ? ' ai-open' : ''}`}>
        <ReportLibrary
          reports={archives || []}
          counts={counts}
          kind={activeKind}
          period={activePeriod}
          loading={archives === null}
          open={libraryOpen}
          onToggleOpen={() => setLibraryOpen((v) => !v)}
          onKind={pickKind}
          onSelect={setActivePeriod}
        />
        {!activePeriod ? (
          <div className="reports-boot" aria-label="正在加载报告工作台">
            <div className="reports-boot-head card">
              <span className="rds-bar title" />
              <span className="rds-bar w-60" />
            </div>
            <div className="reports-boot-doc card">
              <span className="rds-bar title" />
              <span className="rds-bar w-85" />
              <span className="rds-bar w-70" />
              <span className="rds-bar w-92" />
              <div style={{ height: 10 }} />
              <span className="rds-bar sub" />
              <span className="rds-bar w-80" />
              <span className="rds-bar w-60" />
            </div>
          </div>
        ) : (
          <ReportWorkbench
            kind={activeKind}
            period={activePeriod}
            view={currentView}
            staleView={staleView}
            loading={viewLoading}
            projects={projects}
            scope={scope}
            scopeDirty={scopeDirty}
            onScopeChange={changeScope}
            onNavigate={setActivePeriod}
            onKind={pickKind}
            onRefresh={reloadAll}
            onSaved={reloadAll}
            refineOpen={refineOpen}
            onRefineToggle={() => setRefineOpen((v) => !v)}
            hl={hlTerm}
          />
        )}
      </div>
    </div>
  );
}
