const priority = { down: 0, stale: 1, retrying: 1, degraded: 1, pending: 2, up: 3, paused: 4 };

export function health(m) {
  if (!m.active || m.state === 'paused') return 'paused';
  if (m.state === 'stale') return 'stale';
  // 故障确认期内，保留探测失败信号，避免误报正常。
  if (m.fails > 0 && m.state !== 'down') return 'retrying';
  return m.state || 'pending';
}

export function expiryText(days) {
  if (!Number.isFinite(days)) return '待验证';
  if (days <= 0) return '已过期';
  return days < 1 ? '不足 1 天' : `剩余 ${Math.floor(days)} 天`;
}

export function describe(m) {
  const state = health(m);
  const domain = m.type === 'domain';
  const tls = (m.type === 'http' && (!!m.cert || !!m.tls_error_host || /^https:\/\//i.test(m.target)))
    || (m.type === 'tcp' && !!m.config?.tls);
  const ignored = tls && m.config?.ignore_tls;
  const info = ignored ? null : (domain ? m.domain : m.cert);
  const warn = m.config?.warn_days ?? 30;
  const due = Number.isFinite(info?.days) && info.days <= warn;
  const unknown = !info || info.stale || ignored;
  const invalid = !ignored && !!m.tls_error_host && unknown;
  const problem = ['down', 'degraded', 'retrying', 'stale'].includes(state);
  const label = ignored ? '校验已关' : invalid ? '校验失败' : info?.stale ? '上次记录' : expiryText(info?.days);
  return { m, state, domain, tls, info, warn, due, unknown, invalid, problem, label,
    rank: priority[state] };
}

export function visibleRows(rows, view, filter, search) {
  const query = search.trim().toLowerCase();
  const expiry = view === 'expiry';
  return rows.filter(({ m, domain, tls, state, due, unknown, problem, info }) => {
    if (expiry && !domain && !tls) return false;
    if (![m.name, m.target, info?.host, info?.issuer, info?.registrar].some(v => v?.toLowerCase().includes(query))) return false;
    if (filter === 'all') return true;
    if (filter === 'problem') return problem;
    if (filter === 'due') return due;
    if (filter === 'unknown') return unknown;
    if (filter === 'domain') return domain;
    if (filter === 'tls') return tls;
    return state === filter;
  }).sort((a, b) => expiry
    ? (a.info?.expire_at ?? Infinity) - (b.info?.expire_at ?? Infinity) || a.m.id - b.m.id
    : a.rank - b.rank || Number(b.due) - Number(a.due) || a.m.id - b.m.id);
}

export function hostOf(target) {
  try { return new URL(target).hostname; } catch { return ''; }
}

// 只允许单一文件名。绝不将 URL、查询参数或任意终端输入拼入命令。
export function renewalPlan(name, server) {
  if (typeof name !== 'string' || !/^[a-zA-Z0-9][a-zA-Z0-9._-]{0,159}$/.test(name)) return null;
  const test = { nginx: 'nginx -t', apache2: 'apache2ctl configtest', httpd: 'apachectl configtest' };
  if (!Object.hasOwn(test, server)) return null;
  const renew = 'certbot renew --cert-name ' + name;
  const hook = '/etc/letsencrypt/renewal-hooks/deploy/vigil-' + name;
  const path = 'PATH=/usr/sbin:/usr/bin:/sbin:/bin:/snap/bin';
  return {
    dryRun: 'sudo ' + renew + ' --dry-run',
    check: 'sudo ' + test[server],
    // noclobber 防止重复接入覆盖已有文件。仅重载指定证书对应的服务。
    deploy: [
      'sudo mkdir -p /etc/letsencrypt/renewal-hooks/deploy &&',
      "sudo sh -C -c 'cat > " + hook + " && chmod 755 " + hook + "' <<'VIGIL_HOOK'",
      '#!/bin/sh', path,
      '[ "$RENEWED_LINEAGE" = "/etc/letsencrypt/live/' + name + '" ] || exit 0',
      test[server] + ' && systemctl reload ' + server,
      'VIGIL_HOOK',
    ].join('\n'),
    cron: [
      "sudo sh -C -c 'umask 022 && cat > /etc/cron.d/vigil-" + name.replaceAll('.', '_') + "' <<'VIGIL_CRON'",
      path,
      '17 3,15 * * * root ' + renew + ' --non-interactive --quiet',
      'VIGIL_CRON',
    ].join('\n'),
  };
}
