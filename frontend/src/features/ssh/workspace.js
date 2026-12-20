import { belongsToHost } from './session.js';

export const initialLayout = { active: '', panes: [], direction: 'columns', zoom: false };

export function workspace(state, action) {
  const { active, panes } = state;
  const { id } = action;
  switch (action.type) {
    case 'select': {
      if (!id || id === active) return state;
      // 选择第三个标签时只替换当前格，另一格保持原位。
      const next = panes.includes(id) ? panes : panes.map(sid => sid === active ? id : sid);
      return { ...state, active: id, panes: next };
    }
    case 'restore': {
      const ids = action.ids;
      if (active || !ids.length) return state;
      const saved = action.saved;
      const selected = ids.includes(saved?.active) ? saved.active : ids[0];
      const pair = saved?.panes;
      if (saved?.active !== selected || !Array.isArray(pair) || pair.length !== 2 || new Set(pair).size !== 2
        || !pair.includes(selected) || !pair.every(sid => ids.includes(sid))) {
        return { ...initialLayout, active: selected };
      }
      return { ...initialLayout, active: selected, panes: pair,
        direction: saved.direction === 'rows' ? 'rows' : 'columns' };
    }
    case 'split':
      if (!active || !id || active === id) return state;
      return { active, panes: [active, id], direction: action.direction, zoom: false };
    case 'rotate':
      return { ...state, direction: state.direction === 'columns' ? 'rows' : 'columns', zoom: false };
    case 'swap':
      return { ...state, panes: [...panes].reverse(), zoom: false };
    case 'zoom':
      return panes.length ? { ...state, zoom: !state.zoom } : state;
    case 'single':
      return { ...initialLayout, active };
    case 'drop':
      if (panes.includes(id)) return { ...initialLayout, active: panes.find(sid => sid !== id) };
      return active === id ? { ...initialLayout, active: action.next } : state;
    default: return state;
  }
}

export function sessionTitle(s, sessions) {
  if (s.alias) return s.alias;
  const same = sessions.filter(item => item.label === s.label);
  return same.length < 2 ? s.label : `${s.label} · ${same.findIndex(item => item.id === s.id) + 1}`;
}

export const groupOf = host => host.group_name?.trim() || '未分组';

export function hostRows(hosts, sessions, favorites, filter, query, sort) {
  const words = query.trim().toLowerCase().split(/\s+/);
  return hosts.filter(h => {
    if (filter === 'favorites' && !favorites.includes(h.id)) return false;
    if (filter === 'connected' && !sessions.some(s => belongsToHost(s, h))) return false;
    if (filter.startsWith('group:') && groupOf(h) !== filter.slice(6)) return false;
    const text = [h.name, h.host, h.username, h.port, groupOf(h), h.username + '@' + h.host + ':' + h.port]
      .join(' ').toLowerCase();
    return words.every(word => text.includes(word));
  }).sort((a, b) => {
    const byName = (a.name || a.host).localeCompare(b.name || b.host, 'zh', { numeric: true });
    return sort === 'name' ? byName : (b.last_connected_at || 0) - (a.last_connected_at || 0) || byName;
  });
}

export function readPref(key, fallback, storage = 'localStorage') {
  try { return JSON.parse(window[storage].getItem('vigil_ssh_' + key)) ?? fallback; }
  catch { return fallback; }
}

export function writePref(key, value, storage = 'localStorage') {
  try { window[storage].setItem('vigil_ssh_' + key, JSON.stringify(value)); } catch { /* 存储不可用时仅本次有效 */ }
}
