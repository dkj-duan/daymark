import { useEffect, useState } from 'react';
import { api } from '../../lib/api.js';

/**
 * 媒体页面统一的输出目录偏好：localStorage 记忆 + 设置域持久化 + 默认数据目录。
 */
export function useMediaOutputDir(domain) {
  const storageKey = `vigil_${domain}_outdir`;
  const [targetDir, setTargetDir] = useState('');
  const [dataDir, setDataDir] = useState('');
  const [preferencesReady, setPreferencesReady] = useState(false);

  useEffect(() => {
    let alive = true;
    const remembered = (() => {
      try { return localStorage.getItem(storageKey) || ''; } catch { return ''; }
    })();
    if (remembered) setTargetDir(remembered);
    api('GET', '/api/settings')
      .then((d) => {
        const saved = d?.[domain]?.output_dir;
        if (alive && saved && !remembered) setTargetDir(saved);
        return api('GET', '/api/data-dir');
      })
      .then((dd) => {
        const base = dd?.data_dir || '';
        if (alive && base) {
          setDataDir(base);
          setTargetDir((prev) => prev || `${base}/${domain}`);
        }
      })
      .catch(() => { /* 稍后手动填 */ })
      .finally(() => { if (alive) setPreferencesReady(true); });
    return () => { alive = false; };
  }, [domain, storageKey]);

  useEffect(() => {
    const dir = (targetDir || '').trim();
    if (!dir) return undefined;
    try { localStorage.setItem(storageKey, dir); } catch { /* ignore */ }
    const t = setTimeout(() => {
      api('POST', '/api/settings', { [domain]: { output_dir: dir } }).catch(() => { /* ignore */ });
    }, 400);
    return () => clearTimeout(t);
  }, [domain, storageKey, targetDir]);

  return { targetDir, setTargetDir, dataDir, preferencesReady };
}
