import { createContext, useContext, useEffect, useState } from 'react';
import { api } from '../../lib/api.js';

export const REPOS_API = '/api/trending/github/my-repos';
export const WORKSPACE_API = `${REPOS_API}/workspace`;
export const RepoContext = createContext(null);
export const useRepo = () => useContext(RepoContext);

export function useRepoData(view, params = {}, enabled = true) {
  const { identity } = useRepo();
  const path = `${WORKSPACE_API}/${view}?${new URLSearchParams({ ...identity, ...params })}`;
  const [revision, setRevision] = useState(0);
  const key = `${path}:${revision}`;
  const [result, setResult] = useState(null);

  useEffect(() => {
    if (!enabled) return undefined;
    const controller = new AbortController();
    api('GET', path, undefined, { signal: controller.signal }).then(
      (data) => { if (!controller.signal.aborted) setResult({ key, data }); },
      (error) => { if (!controller.signal.aborted) setResult({ key, error: error.message }); },
    );
    return () => controller.abort();
  }, [enabled, key, path]);

  const current = enabled && result?.key === key ? result : null;
  return { data: current?.data, error: current?.error, pending: enabled && !current,
    reload: () => setRevision((n) => n + 1) };
}

export function formatContext(sections) {
  const joined = sections.filter(Boolean).join('\n\n');
  const limit = 23600;
  if (joined.length <= limit) return joined;
  return `${joined.slice(0, limit)}\n\n[仅发送前 ${limit} 个字符，其余内容未纳入]`;
}
