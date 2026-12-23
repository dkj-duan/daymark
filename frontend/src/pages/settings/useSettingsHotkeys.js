import { useState } from 'react';
import { api } from '../../lib/api.js';

export function useSettingsHotkeys({
  s, setS, setBaseline, appCfg, setAppCfg, mergeHotkeyFields, onSaved, message,
}) {
  const [hotkeySaving, setHotkeySaving] = useState(false);

  const applyHotkeyChange = async (kind, patch) => {
    const payload = {};
    if (kind === 'app') {
      const next = { ...appCfg, ...patch };
      setAppCfg(next);
      payload.app = {
        hotkey_enabled: next.hotkey_enabled !== false,
        hotkey: next.hotkey || 'ctrl+alt+h',
        palette_hotkey_enabled: next.palette_hotkey_enabled !== false,
        palette_hotkey: next.palette_hotkey || 'ctrl+k',
        snip_hotkey_enabled: next.snip_hotkey_enabled !== false,
        snip_hotkey: next.snip_hotkey || 'ctrl+shift+s',
      };
    } else if (kind === 'report') {
      const next = { ...(s.report || {}), ...patch };
      setS((old) => ({ ...old, report: { ...old.report, ...patch } }));
      payload.report = {
        hotkey_enabled: next.hotkey_enabled !== false,
        hotkey: next.hotkey || 'ctrl+alt+d',
      };
    } else if (kind === 'clipboard') {
      const next = { ...(s.clipboard || {}), ...patch };
      setS((old) => ({ ...old, clipboard: { ...old.clipboard, ...patch } }));
      payload.clipboard = {
        hotkey_enabled: next.hotkey_enabled !== false,
        hotkey: next.hotkey || 'ctrl+alt+v',
      };
    } else if (kind === 'todo') {
      const next = { ...(s.todo || {}), ...patch };
      setS((old) => ({ ...old, todo: { ...old.todo, ...patch } }));
      payload.todo = {
        hotkey_enabled: next.hotkey_enabled !== false,
        hotkey: next.hotkey || 'ctrl+alt+t',
      };
    } else if (kind === 'record') {
      const next = { ...(s.record || {}), ...patch };
      setS((old) => ({ ...old, record: { ...old.record, ...patch } }));
      payload.record = {
        record_hotkey_enabled: next.record_hotkey_enabled !== false,
        record_hotkey: next.record_hotkey || 'ctrl+alt+r',
      };
    } else if (kind === 'ssh') {
      const next = { ...(s.ssh || {}), ...patch };
      setS((old) => ({ ...old, ssh: { ...old.ssh, ...patch } }));
      payload.ssh = {
        quick_hotkey_enabled: next.quick_hotkey_enabled !== false,
        quick_hotkey: next.quick_hotkey || 'ctrl+alt+s',
      };
    } else if (kind === 'ip') {
      const next = { ...(s.ip || {}), ...patch };
      setS((old) => ({ ...old, ip: { ...old.ip, ...patch } }));
      payload.ip = {
        hotkey_enabled: next.hotkey_enabled !== false,
        hotkey: next.hotkey || 'ctrl+alt+i',
      };
    } else if (kind === 'files') {
      const next = { ...(s.files || {}), ...patch };
      setS((old) => ({ ...old, files: { ...old.files, ...patch } }));
      payload.files = {
        hotkey_enabled: next.hotkey_enabled !== false,
        hotkey: next.hotkey || 'ctrl+alt+f',
      };
    }
    try {
      setHotkeySaving(true);
      await api('POST', '/api/settings', payload);
      message.success('热键已保存并生效');
      onSaved?.();
      const d = await api('GET', '/api/settings').catch(() => null);
      if (d) {
        setAppCfg({
          hotkey_enabled: d.app?.hotkey_enabled !== false,
          hotkey: d.app?.hotkey || 'ctrl+alt+h',
          palette_hotkey_enabled: d.app?.palette_hotkey_enabled !== false,
          palette_hotkey: d.app?.palette_hotkey || 'ctrl+k',
          snip_hotkey_enabled: d.app?.snip_hotkey_enabled !== false,
          snip_hotkey: d.app?.snip_hotkey || 'ctrl+shift+s',
        });
        setS((old) => (old ? mergeHotkeyFields(old, d) : old));
        setBaseline((b) => {
          if (!b) return b;
          try {
            return { ...b, data: JSON.stringify(mergeHotkeyFields(JSON.parse(b.data), d)) };
          } catch {
            return b;
          }
        });
      }
    } catch (e) {
      message.error(e.message || '热键保存失败');
    } finally {
      setHotkeySaving(false);
    }
  };

  return { hotkeySaving, applyHotkeyChange };
}
