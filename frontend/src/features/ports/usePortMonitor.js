import { useCallback, useRef, useState } from 'react';
import { App } from 'antd';
import useSnapshotPoll from './useSnapshotPoll.js';
import { diffSnapshot } from './model.js';

const STORAGE_KEY = 'vigil.portWatches.v1';
const HISTORY_LIMIT = 200;

function readWatches() {
  try {
    const keys = JSON.parse(localStorage.getItem(STORAGE_KEY) || '[]');
    return new Set(keys.filter((k) => /^(tcp|udp):[1-9]\d{0,4}$/.test(k) && +k.split(':')[1] <= 65535));
  } catch { return new Set(); }
}

export default function usePortMonitor(active) {
  const { message } = App.useApp();
  const [watched, setWatched] = useState(readWatches);
  const watches = useRef(watched);
  const [snapshot, setSnapshot] = useState(null);
  const last = useRef(null);
  const [events, setEvents] = useState([]);
  const [added, setAdded] = useState(new Set());

  function toggleWatch(key) {
    const next = new Set(watches.current);
    if (next.has(key)) next.delete(key);
    else next.add(key);
    watches.current = next;
    setWatched(next);
    try { localStorage.setItem(STORAGE_KEY, JSON.stringify([...next])); }
    catch { message.warning('无法保存关注列表，本次页面内仍有效'); }
  }

  const accept = useCallback((data) => {
    if (!Array.isArray(data.ports) || data.count !== data.ports.length || !Number.isFinite(data.at)
      || data.ports.some((r) => !r?.key || !r.addr || !r.name || !['tcp', 'udp'].includes(r.proto))) {
      throw new Error('端口数据不完整');
    }
    const { events: changes, alerts } = diffSnapshot(last.current, data, watches.current);
    last.current = data;
    setSnapshot(data);
    setAdded(new Set(changes.filter((e) => e.added).map((e) => e.row.key)));
    if (changes.length) setEvents((prev) => [...changes, ...prev].slice(0, HISTORY_LIMIT));
    if (alerts.length) {
      const summary = alerts.slice(0, 3).map(({ key, added: appeared }) =>
        key.toUpperCase() + (appeared ? ' 已占用' : ' 已释放')).join('，');
      message.info(alerts.length > 3 ? summary + ' 等 ' + alerts.length + ' 项变化' : summary);
    }
  }, [message]);

  const poll = useSnapshotPoll(active, '/api/ports?proto=all&force=1', accept, 5);
  return {
    snapshot, watched, toggleWatch, added, events, clearEvents: () => setEvents([]), ...poll,
  };
}
