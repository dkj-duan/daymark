import { createContext, useContext, useEffect, useState } from 'react';
import { api } from '../../lib/api.js';

export const REPOS_API = '/api/trending/github/my-repos';
export const WORKSPACE_API = `${REPOS_API}/workspace`;
export const RepoContext = createContext(null);
export const useRepo = () => useContext(RepoContext);

// 一次工作台读取可能串行查询账号、仓库和栏目。总时限只约束读取，
// 不打断写操作或 Release 上传。换页取消与超时分开，前者不用报错。
export async function readRepo(path, signal) {
  const controller = new AbortController();
  const cancel = () => controller.abort();
  if (signal?.aborted) cancel();
  signal?.addEventListener('abort', cancel, { once: true });
  const timer = setTimeout(cancel, 10_000);
  try {
    const result = await api('GET', path, undefined, { signal: controller.signal });
    controller.signal.throwIfAborted();
    return result;
  } catch (error) {
    if (controller.signal.aborted && !signal?.aborted) {
      throw new Error('GitHub 工作台读取超时（10 秒），请检查网络或代理后重试。');
    }
    throw error;
  } finally {
    clearTimeout(timer);
    signal?.removeEventListener('abort', cancel);
  }
}

export function useRepoData(view, params = {}, enabled = true) {
  const { identity } = useRepo();
  const path = `${WORKSPACE_API}/${view}?${new URLSearchParams({ ...identity, ...params })}`;
  const [revision, setRevision] = useState(0);
  const key = `${path}:${revision}`;
  const [result, setResult] = useState(null);

  useEffect(() => {
    if (!enabled) return undefined;
    const controller = new AbortController();
    readRepo(path, controller.signal).then(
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

export function buildRepoContext(overview, opts = {}) {
  if (!overview) return [];
  const { includeReadme = true, includeCommits = true, includeDiscussions = true, maxReadme = 9000 } = opts;
  const repo = overview.repo || {};
  const sections = [];
  const metaLines = [
    `仓库：${repo.url || repo.name || ''}`,
    `可见性：${repo.private ? '私有' : '公开'}${repo.archived ? ' · 已归档' : ''}`,
    repo.default_branch ? `默认分支：${repo.default_branch}` : '',
    repo.language ? `主语言：${repo.language}` : '',
    repo.description ? `当前描述：${repo.description}` : '当前描述：（空）',
    `Stars：${repo.stars ?? 0} · Forks：${repo.forks ?? 0}`,
  ].filter(Boolean);
  sections.push(metaLines.join('\n'));

  if (overview.local?.length) {
    const localText = overview.local.map(({ name, status }) => (
      status?.ok
        ? `${name}：分支 ${status.branch}，未提交改动 ${status.dirty} 项，领先 ${status.ahead} / 落后 ${status.behind}`
        : `${name}：状态读取失败（${status?.error || '未知'}）`
    )).join('\n');
    sections.push(`本地 Git 关联项目：\n${localText}`);
  }

  if (includeDiscussions) {
    const issues = overview.issues || [];
    const pulls = overview.pulls || [];
    const issueLine = `待处理 Issues（${overview.issues_count ?? issues.length}${overview.issues_has_next ? '+' : ''}）：`
      + (issues.length ? issues.map((i) => `#${i.number} ${i.title}`).join('；') : '无');
    const pullLine = `开放 PR（${overview.pulls_count ?? pulls.length}${overview.pulls_has_next ? '+' : ''}）：`
      + (pulls.length ? pulls.map((p) => `#${p.number} ${p.title}`).join('；') : '无');
    const relLine = overview.release
      ? `最新发布：${overview.release.tag}（${overview.release.name}，${overview.release.published_at || '未发布'}）`
      : '最新发布：暂无正式发布';
    sections.push([issueLine, pullLine, relLine].join('\n'));
  }

  if (includeCommits && overview.commits?.length) {
    const commitLines = overview.commits.map((c) => (
      `${c.sha.slice(0, 7)} ${c.author || ''} ${c.date ? c.date.slice(0, 10) : ''} ${c.message.split('\n')[0]}`
    )).join('\n');
    sections.push(`最近提交（共 ${overview.commits.length} 条）：\n${commitLines}`);
  }

  if (includeReadme && overview.readme?.text) {
    const text = overview.readme.text;
    const clipped = text.length > maxReadme ? `${text.slice(0, maxReadme)}\n[README 已截断]` : text;
    sections.push(`README 内容：\n${clipped}`);
  }
  return sections;
}
