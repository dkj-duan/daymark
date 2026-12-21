const PREF_KEY = 'vigil_fm_prefs_v1';

export const DEFAULT_PREFS = {
  viewMode: 'list',       // 'list' | 'detail' | 'grid'
  sortKey: 'name',        // 'name' | 'size' | 'mtime' | 'kind'
  sortDir: 1,
  showHidden: false,
  inspectorOpen: false,
};

export function loadFmPrefs() {
  try {
    const raw = localStorage.getItem(PREF_KEY);
    if (!raw) return { ...DEFAULT_PREFS };
    const parsed = JSON.parse(raw);
    return {
      viewMode: ['list', 'detail', 'grid'].includes(parsed?.viewMode) ? parsed.viewMode : 'list',
      sortKey: ['name', 'size', 'mtime', 'kind'].includes(parsed?.sortKey) ? parsed.sortKey : 'name',
      sortDir: parsed?.sortDir === -1 ? -1 : 1,
      showHidden: !!parsed?.showHidden,
      inspectorOpen: !!parsed?.inspectorOpen,
    };
  } catch {
    return { ...DEFAULT_PREFS };
  }
}

export function saveFmPrefs(prefs) {
  try {
    localStorage.setItem(PREF_KEY, JSON.stringify({
      viewMode: prefs.viewMode,
      sortKey: prefs.sortKey,
      sortDir: prefs.sortDir,
      showHidden: !!prefs.showHidden,
      inspectorOpen: !!prefs.inspectorOpen,
    }));
  } catch { /* ignore */ }
}

export const TYPE_FILTERS = [
  { key: 'all', label: '全部' },
  { key: 'dir', label: '文件夹' },
  { key: 'image', label: '图片' },
  { key: 'doc', label: '文档' },
  { key: 'media', label: '音视频' },
  { key: 'archive', label: '压缩包' },
];

export function matchesTypeFilter(entry, filterKey) {
  if (!filterKey || filterKey === 'all') return true;
  if (filterKey === 'dir') return !!entry.is_dir;
  if (entry.is_dir) return false;
  if (filterKey === 'image') return entry.kind === 'image';
  if (filterKey === 'doc') {
    return ['pdf', 'office', 'markdown', 'text', 'table'].includes(entry.kind);
  }
  if (filterKey === 'media') return entry.kind === 'video' || entry.kind === 'audio';
  if (filterKey === 'archive') return entry.kind === 'archive' || entry.kind === 'zip';
  return true;
}

export const EXTRACTABLE_RE = /\.(zip|tar|tar\.gz|tgz|tar\.bz2|tbz2|tar\.xz|txz|7z)$/i;
export const isExtractable = (name) => EXTRACTABLE_RE.test(String(name || ''));

export const samePath = (a, b) => String(a || '').toLowerCase().replace(/[\\/]+$/, '')
  === String(b || '').toLowerCase().replace(/[\\/]+$/, '');

export const SORT_LABELS = { name: '名称', size: '大小', mtime: '修改时间', kind: '类型' };
export const sortArrow = (dir) => (dir > 0 ? '↑' : '↓');
