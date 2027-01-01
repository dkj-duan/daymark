import { useCallback, useEffect, useRef, useState } from 'react';
import { usePagePending } from '../../components/PagePreparation.jsx';
import { api } from '../../lib/api.js';

export const workspaceTabs = [
  { value: 'overview', label: '概览' },
  { value: 'commits', label: '提交' },
  { value: 'github', label: 'GitHub' },
  { value: 'todos', label: '待办' },
  { value: 'notes', label: '笔记' },
  { value: 'devlogs', label: '开发日志' },
  { value: 'monitors', label: '站点' },
  { value: 'ssh', label: 'SSH' },
];

export function projectWorkspaceHref(id, section = 'overview') {
  const params = new URLSearchParams({ view: 'project' });
  if (id) params.set('project_id', String(id));
  if (section !== 'overview') params.set('section', section);
  return `#/git?${params}`;
}

export function githubWorkspaceHref(slug, section = '') {
  const params = new URLSearchParams({ tab: 'my-repos', repo: slug });
  if (section) params.set('repo_section', section);
  return `#/trending?${params}`;
}

export function workspaceApi(id) {
  return `/api/git/projects/${id}/workspace`;
}

const requestCache = new Map();

function readCachedRequest(url, revision) {
  if (!url || !requestCache.has(url)) return null;
  return { url, revision, data: requestCache.get(url), error: '' };
}

export function useProjectRequest(url, revision = 0, delay = 0) {
  const [snapshot, setSnapshot] = useState(() => readCachedRequest(url, revision));
  useEffect(() => {
    if (!url) return undefined;
    const controller = new AbortController();
    const read = async () => {
      try {
        const data = await api('GET', url, undefined, { signal: controller.signal });
        if (!controller.signal.aborted) {
          requestCache.set(url, data);
          setSnapshot({ url, revision, data, error: '' });
        }
      } catch (e) {
        if (!controller.signal.aborted) setSnapshot({ url, revision, data: null, error: e.message });
      }
    };
    const timer = delay ? window.setTimeout(read, delay) : null;
    if (!delay) read();
    return () => {
      controller.abort();
      if (timer !== null) window.clearTimeout(timer);
    };
  }, [url, revision, delay]);

  const current = snapshot?.url === url ? snapshot : null;
  const effective = current || readCachedRequest(url, revision);
  usePagePending(!!url && !effective);
  return {
    data: effective?.data ?? null,
    error: current?.revision === revision ? current.error : '',
    loading: Boolean(url) && (!effective || effective.revision !== revision),
  };
}

export function appendProjectItems(previous, next) {
  const byId = new Map(previous.map((item) => [item.uid ?? item.day ?? item.id, item]));
  for (const item of next) byId.set(item.uid ?? item.day ?? item.id, item);
  return [...byId.values()];
}

/** 一次只请求一页，查询或项目改变后停止旧页的请求。 */
export function useProjectPages(url, revision = 0, delay = 0) {
  const [snapshot, setSnapshot] = useState(null);
  const active = useRef(null);
  const lastLoaded = useRef(null);
  const key = `${revision}:${url}`;

  useEffect(() => {
    const controller = new AbortController();
    let page = 1;
    let hasMore = true;
    let fetching = false;
    let items = [];
    const previous = lastLoaded.current?.url === url ? lastLoaded.current : null;
    const request = async () => {
      if (!hasMore || fetching || controller.signal.aborted) return;
      fetching = true;
      const refreshing = page === 1 && !!previous;
      const visible = refreshing ? previous : { items, hasMore, pages: page - 1 };
      setSnapshot({ ...visible, key, url, loading: true, refreshing, loaded: visible.pages > 0, error: '' });
      try {
        let nextPage = page;
        let nextItems = items;
        let more;
        do {
          const next = await api('GET', `${url}&page=${nextPage}`, undefined, { signal: controller.signal });
          if (controller.signal.aborted) return;
          nextItems = appendProjectItems(nextItems, next.items);
          more = next.has_more && nextPage < 10000;
          nextPage += 1;
        } while (refreshing && more && nextPage <= previous.pages);
        items = nextItems;
        hasMore = more;
        page = nextPage;
        lastLoaded.current = { url, items, hasMore, pages: page - 1 };
        setSnapshot({ ...lastLoaded.current, key, loading: false, refreshing: false, loaded: true, error: '' });
      } catch (e) {
        if (!controller.signal.aborted) {
          setSnapshot({ ...visible, key, url, loading: false, refreshing: false, loaded: visible.pages > 0,
            error: e.message || '加载失败' });
        }
      } finally {
        fetching = false;
      }
    };
    active.current = { key, request };
    const timer = delay ? window.setTimeout(request, delay) : null;
    if (!delay) request();
    return () => {
      controller.abort();
      if (timer !== null) window.clearTimeout(timer);
      if (active.current?.key === key) active.current = null;
    };
  }, [url, key, delay]);

  const loadMore = useCallback(() => {
    if (active.current?.key === key) return active.current.request();
    return undefined;
  }, [key]);

  const current = snapshot?.key === key ? snapshot : null;
  usePagePending(!!url && !current?.loaded && !current?.error);
  return {
    items: current?.items ?? [],
    hasMore: current?.hasMore ?? false,
    loaded: current?.loaded ?? false,
    loading: !current || current.loading,
    refreshing: current?.refreshing ?? false,
    error: current?.error ?? '',
    loadMore,
  };
}
