/* 空间分析弹窗：重复文件（扫描 job）/ 大文件（索引）/ 目录占用（索引）三个页签。

   查重结果里的「保留 1 个，其余回收站」走既有删除接口（进回收站可还原），
   删完就地修剪结果列表，不用重扫。 */
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { App as AntApp, Button, Input, InputNumber, Modal, Radio, Select, Tag } from 'antd';
import { FolderOpenOutlined } from '@ant-design/icons';
import { api } from '../../lib/api.js';
import { fmtBytes } from '../../pages/upload/constants.jsx';
import { baseName, joinPath } from './fmShared.jsx';

function pickKeptPath(group, policy, overrides) {
  const manual = overrides?.[group.hash];
  if (manual && group.paths.includes(manual)) return manual;
  const items = Array.isArray(group.items) && group.items.length === group.paths.length
    ? group.items
    : group.paths.map((p) => ({ path: p, mtime: 0 }));
  if (policy === 'shortest') {
    return [...items].sort((a, b) => a.path.length - b.path.length || a.path.localeCompare(b.path))[0].path;
  }
  if (policy === 'oldest') {
    return [...items].sort((a, b) => (a.mtime || 0) - (b.mtime || 0) || a.path.localeCompare(b.path))[0].path;
  }
  // newest (default)
  return [...items].sort((a, b) => (b.mtime || 0) - (a.mtime || 0) || a.path.length - b.path.length)[0].path;
}

export default function FmAnalysisModal({ open, initialDir, onClose, onNavigate }) {
  const { message, modal } = AntApp.useApp();
  const [tab, setTab] = useState('dupes');
  const [dir, setDir] = useState('');
  const [minKb, setMinKb] = useState(16);
  const [dupes, setDupes] = useState(null);
  const [large, setLarge] = useState(null);
  const [sizes, setSizes] = useState(null);
  const [busy, setBusy] = useState(false);
  const [stopping, setStopping] = useState(false);  // 停止请求已发出、线程还没退
  const stopNoticeRef = useRef(false);
  const [barsIn, setBarsIn] = useState(false);
  const [keepPolicy, setKeepPolicy] = useState('newest');
  const [keepOverrides, setKeepOverrides] = useState({});

  /* 占比条入场：先 0 宽、挂载后再放到目标宽，过渡才能真正播出来
     （切到目录占用页签时重放一次；减动效偏好由 base.css 全局兜底） */
  useEffect(() => {
    if (tab !== 'dirsize' || !sizes) {
      setBarsIn(false);
      return undefined;
    }
    const t = setTimeout(() => setBarsIn(true), 40);
    return () => clearTimeout(t);
  }, [tab, sizes]);

  useEffect(() => {
    if (!open) return;
    setTab('dupes');
    setDir(initialDir || '');
    setDupes(null);
    setLarge(null);
    setSizes(null);
    setStopping(false);
    stopNoticeRef.current = false;
    // 先取一次残留状态（比如上次没关就退出，任务其实还在跑）
    api('GET', '/api/files/dupes/status').then(setDupes).catch(() => {});
  }, [open, initialDir]);

  /* 查重运行中轮询；连续失败 3 次收尾（后端重启后别永久转圈） */
  useEffect(() => {
    if (!dupes?.running) return undefined;
    let fails = 0;
    const t = setInterval(async () => {
      try {
        const d = await api('GET', '/api/files/dupes/status');
        fails = 0;
        setDupes(d);
      } catch {
        fails += 1;
        if (fails >= 3) {
          clearInterval(t);
          setDupes((s) => ({
            ...(s || {}), running: false,
            error: '状态查询失败（后端可能重启过）',
          }));
        }
      }
    }, 1200);
    return () => clearInterval(t);
  }, [dupes?.running]);

  /* 停止请求发出后等轮询确认收尾：线程真正退出（phase=stopped）才给回执 */
  useEffect(() => {
    if (dupes?.running) return;
    if (stopping) setStopping(false);
    if (stopNoticeRef.current) {
      stopNoticeRef.current = false;
      if (dupes?.phase === 'stopped') message.success('查重已停止，已找到的结果会保留');
    }
  }, [dupes?.running, dupes?.phase, stopping, message]);

  /* 大文件 / 目录占用：切到页签时惰性拉取一次 */
  useEffect(() => {
    if (!open) return;
    if (tab === 'large' && large === null) {
      api('GET', '/api/files/large?limit=100')
        .then(setLarge)
        .catch((e) => message.error(e.message || '读取失败'));
    }
    if (tab === 'dirsize' && sizes === null && initialDir) {
      api('POST', '/api/files/dirsize', { dir: initialDir })
        .then(setSizes)
        .catch((e) => message.error(e.message || '读取失败'));
    }
  }, [open, tab, large, sizes, initialDir, message]);

  const startDupes = async () => {
    if (!dir.trim()) {
      message.warning('先选择要扫描的目录');
      return;
    }
    setBusy(true);
    try {
      await api('POST', '/api/files/dupes/scan', { dir: dir.trim(), min_kb: minKb });
      setDupes(await api('GET', '/api/files/dupes/status'));
    } catch (e) {
      message.error(e.message || '启动失败');
    } finally {
      setBusy(false);
    }
  };

  const stopDupes = () => {
    if (stopping) return;
    setStopping(true);
    stopNoticeRef.current = true;
    api('POST', '/api/files/dupes/stop', {})
      .then(() => message.info('正在停止：当前目录 / 文件收尾后退出，已找到的结果会保留'))
      .catch(() => {
        setStopping(false);
        stopNoticeRef.current = false;
        message.warning('停止请求失败，可稍后再试');
      });
  };

  const pickDupesDir = async () => {
    const apiObj = window.pywebview?.api;
    if (apiObj?.pick_folder) {
      const p = await apiObj.pick_folder(dir || initialDir || '');
      if (p) setDir(p);
      return;
    }
    message.info('浏览器模式请粘贴绝对路径');
  };

  const revealPath = (p) => api('POST', '/api/files/reveal', { path: p })
    .catch((e) => message.error(e.message || '定位失败'));

  const applyDeleted = (deletedPaths) => {
    const gone = new Set(deletedPaths || []);
    setDupes((s) => {
      if (!s) return s;
      const groups = s.groups
        .map((g) => ({
          ...g,
          paths: g.paths.filter((p) => !gone.has(p)),
          items: g.items ? g.items.filter((it) => !gone.has(it.path)) : undefined,
        }))
        .filter((g) => g.paths.length > 1);
      return {
        ...s, groups, group_total: groups.length,
        wasted: groups.reduce((acc, g) => acc + g.size * (g.paths.length - 1), 0),
      };
    });
  };

  const purgeGroup = (group) => {
    const keep = pickKeptPath(group, keepPolicy, keepOverrides);
    const drop = group.paths.filter((p) => p !== keep);
    if (!drop.length) return;
    modal.confirm({
      title: `保留「${baseName(keep)}」，其余 ${drop.length} 个删入回收站？`,
      content: (
        <div className="fm-confirm">
          <div className="fm-confirm-row">保留：{keep}</div>
          {drop.slice(0, 6).map((p) => <div className="fm-confirm-row" key={p}>{p}</div>)}
          <div className="fm-confirm-note">删除进回收站，之后可以从回收站还原</div>
        </div>
      ),
      okText: '移入回收站',
      okButtonProps: { danger: true },
      onOk: async () => {
        let d;
        try {
          d = await api('POST', '/api/files/delete', { paths: drop });
        } catch (e) {
          message.error(e.message || '删除失败');
          return;
        }
        if (d.blocked?.length) {
          message.warning(`${d.blocked.length} 项无法移入回收站，本组未删除`);
          return;
        }
        message.success(`已移入回收站 ${d.deleted?.length || 0} 项`);
        applyDeleted(d.deleted);
      },
    });
  };

  const purgeAllGroups = () => {
    const groups = dupes?.groups || [];
    if (!groups.length) return;
    const allDrop = [];
    let reclaim = 0;
    for (const g of groups) {
      const keep = pickKeptPath(g, keepPolicy, keepOverrides);
      const drop = g.paths.filter((p) => p !== keep);
      allDrop.push(...drop);
      reclaim += g.size * drop.length;
    }
    if (!allDrop.length) return;
    modal.confirm({
      title: `清理全部 ${groups.length} 组重复文件？`,
      content: (
        <div className="fm-confirm">
          <div className="fm-confirm-row">将把 {allDrop.length} 个重复副本移入回收站，预计可回收 {fmtBytes(reclaim)}</div>
          <div className="fm-confirm-note">每组按当前保留策略保留 1 份原件，其余移入回收站可随时还原</div>
        </div>
      ),
      okText: `移入回收站 (${allDrop.length})`,
      okButtonProps: { danger: true },
      onOk: async () => {
        const deleted = [];
        for (let i = 0; i < allDrop.length; i += 400) {
          const chunk = allDrop.slice(i, i + 400);
          try {
            const d = await api('POST', '/api/files/delete', { paths: chunk });
            if (d.deleted?.length) deleted.push(...d.deleted);
            if (d.blocked?.length) message.warning(`有 ${d.blocked.length} 项不支持回收站，已跳过`);
          } catch (e) {
            message.error(e.message || '批量清理部分失败');
            break;
          }
        }
        if (deleted.length) {
          message.success(`已移入回收站 ${deleted.length} 项`);
          applyDeleted(deleted);
        }
      },
    });
  };

  const dupGroups = dupes?.groups || [];
  const totalDropCount = useMemo(
    () => dupGroups.reduce((acc, g) => acc + Math.max(0, g.paths.length - 1), 0),
    [dupGroups],
  );
  const sizeItems = sizes?.items || [];
  const maxSize = Math.max(1, ...sizeItems.map((x) => x.size || 0));

  return (
    <Modal title="空间分析" open={open} width={780} onCancel={onClose}
      footer={null} className="fm-an-modal">
      <Radio.Group
        className="fm-an-tabs"
        value={tab}
        optionType="button"
        buttonStyle="solid"
        options={[
          { value: 'dupes', label: '重复文件' },
          { value: 'large', label: '大文件' },
          { value: 'dirsize', label: '目录占用' },
        ]}
        onChange={(e) => setTab(e.target.value)}
      />

      {tab === 'dupes' ? (
        <div className="fm-an-body">
          <div className="fm-batch-line">
            <Input value={dir} placeholder="要扫描的目录绝对路径"
              onChange={(e) => setDir(e.target.value)} />
            <Button size="small" icon={<FolderOpenOutlined />} onClick={pickDupesDir}>
              选择
            </Button>
            <span className="fm-muted">≥</span>
            <InputNumber size="small" min={1} max={102400} value={minKb}
              onChange={(v) => setMinKb(v ?? 16)} />
            <span className="fm-muted">KB</span>
            {dupes?.running ? (
              <Button size="small" danger onClick={stopDupes}
                loading={stopping || dupes.stopping}
                disabled={stopping || dupes.stopping}>
                {stopping || dupes.stopping ? '停止中' : '停止'}
              </Button>
            ) : (
              <Button size="small" type="primary" loading={busy} onClick={startDupes}>
                开始查重
              </Button>
            )}
          </div>
          {dupes?.running ? <div className="fm-an-pulse" aria-hidden="true" /> : null}
          <div className="fm-status">
            {dupes?.running ? (
              (stopping || dupes.stopping) ? (
                <span>正在停止查重：当前目录 / 文件收尾后退出（已找到的结果会保留）…</span>
              ) : (
                <span>
                  扫描中：已检查 {dupes.scanned} 个文件、哈希 {dupes.hashed} 个
                  {dupes.current ? `（${dupes.current}）` : ''}
                </span>
              )
            ) : dupes?.phase === 'stopped' ? (
              <span className="fm-warn">
                扫描已停止（结果不完整） · 已找到 {dupes.group_total || 0} 组
                {dupes.group_total ? ` · 可回收 ${fmtBytes(dupes.wasted || 0)}` : ''}
              </span>
            ) : (dupes?.phase === 'done' || dupes?.group_total) ? (
              <span>
                共 {dupes.group_total} 组重复 · 可回收 {fmtBytes(dupes.wasted || 0)}
                {dupes.groups?.length < dupes.group_total
                  ? `（列表按可回收空间显示前 ${dupes.groups.length} 组）` : ''}
              </span>
            ) : (
              <span>按大小分组 → 头尾哈希 → 全量哈希；默认跳过 node_modules 等目录</span>
            )}
            {dupes?.error ? <span className="fm-warn"> · {dupes.error}</span> : null}
          </div>
          {dupGroups.length > 0 && !dupes?.running && (
            <div className="fm-batch-line fm-dupe-policy-bar">
              <span className="fm-muted">保留策略</span>
              <Select
                size="small"
                value={keepPolicy}
                onChange={(v) => { setKeepPolicy(v); setKeepOverrides({}); }}
                style={{ width: 150 }}
                options={[
                  { value: 'newest', label: '保留最新修改' },
                  { value: 'oldest', label: '保留最早修改' },
                  { value: 'shortest', label: '保留路径最短' },
                ]}
              />
              <span className="fm-spacer" />
              <Button size="small" danger onClick={purgeAllGroups}>
                一键清理全部 ({totalDropCount} 个副本)
              </Button>
            </div>
          )}
          <div className="fm-an-list fm-scroll switch-enter"
            key={`dz-${dupes?.group_total ?? 0}-${dupes?.wasted ?? 0}`}>
            {dupGroups.map((g, gi) => {
              const kept = pickKeptPath(g, keepPolicy, keepOverrides);
              return (
                <div className="fm-an-group" key={`${g.hash}-${gi}`}>
                  <div className="fm-an-head">
                    <span className="fm-an-size">{fmtBytes(g.size)}</span>
                    <span className="fm-muted">{g.paths.length} 个内容相同</span>
                    <span className="fm-spacer" />
                    <Button size="small" danger onClick={() => purgeGroup(g)}>
                      保留所选，其余回收站
                    </Button>
                  </div>
                  {g.paths.slice(0, 20).map((p) => {
                    const isKeep = p === kept;
                    return (
                      <div className={`fm-an-row${isKeep ? ' is-keep' : ''}`} key={p}>
                        {isKeep ? (
                          <Tag color="green" style={{ marginInlineEnd: 0 }}>保留</Tag>
                        ) : (
                          <button
                            type="button"
                            className="fm-locate"
                            onClick={() => setKeepOverrides((prev) => ({ ...prev, [g.hash]: p }))}
                          >
                            保留此项
                          </button>
                        )}
                        <span className="fm-an-path" title={p}>{p}</span>
                        <button type="button" className="fm-locate"
                          onClick={() => revealPath(p)}>定位</button>
                      </div>
                    );
                  })}
                  {g.paths.length > 20 ? (
                    <div className="fm-an-more">
                      …还有 {g.paths.length - 20} 个同类未列出
                      （「保留所选，其余回收站」仍会处理全部）
                    </div>
                  ) : null}
                </div>
              );
            })}
            {dupes && !dupGroups.length && !dupes.running ? (
              <div className="fm-empty">
                {dupes.phase === 'done' ? '没有发现重复文件'
                  : dupes.phase === 'stopped' ? '扫描已停止，未找到重复文件'
                    : '选择目录后点「开始查重」'}
              </div>
            ) : null}
          </div>
        </div>
      ) : null}

      {tab === 'large' ? (
        <div className="fm-an-body">
          <div className="fm-status">
            <span>按索引大小降序（没索引过的文件不在其中）</span>
          </div>
          <div className="fm-an-list fm-scroll switch-enter"
            key={`lg-${large?.count ?? 0}`}>
            {(large?.results || []).map((r) => (
              <div className="fm-an-row" key={r.path}>
                <span className="fm-an-size">{fmtBytes(r.size)}</span>
                <span className="fm-an-path" title={r.path}>{r.name}</span>
                <span className="fm-an-dir" title={r.dir}>{r.dir}</span>
                <button type="button" className="fm-locate"
                  onClick={() => revealPath(r.path)}>定位</button>
              </div>
            ))}
            {large && !(large.results || []).length ? (
              <div className="fm-empty">索引里还没有文件——先在文件页建立索引</div>
            ) : null}
          </div>
        </div>
      ) : null}

      {tab === 'dirsize' ? (
        <div className="fm-an-body">
          <div className="fm-status">
            <span>当前目录：{initialDir || '（先进入一个目录）'} · 大小 = 已索引文件之和</span>
          </div>
          <div className="fm-an-list fm-scroll switch-enter"
            key={`ds-${sizes?.total ?? 0}`}>
            {(sizes?.items || []).map((it) => {
              const pct = sizes.total ? Math.round((it.size / sizes.total) * 100) : 0;
              return (
                <div className="fm-an-row" key={it.name}>
                  <span className="fm-an-size">{fmtBytes(it.size)}</span>
                  <span className="fm-an-bar" aria-hidden="true">
                    <i style={{
                      width: barsIn
                        ? `${Math.max(1, Math.round((it.size / maxSize) * 100))}%` : 0,
                    }} />
                  </span>
                  <span className="fm-an-path" title={it.name}>{it.name}</span>
                  <span className="fm-an-meta">{pct}% · {it.files} 个文件</span>
                  <span className="fm-spacer" />
                  {it.is_dir ? (
                    <button type="button" className="fm-locate"
                      onClick={() => { onNavigate?.(joinPath(initialDir, it.name)); onClose?.(); }}>
                      进入
                    </button>
                  ) : (
                    <button type="button" className="fm-locate"
                      onClick={() => revealPath(joinPath(initialDir, it.name))}>定位</button>
                  )}
                </div>
              );
            })}
            {sizes && !(sizes.items || []).length ? (
              <div className="fm-empty">没有数据——该目录可能还没进索引</div>
            ) : null}
          </div>
        </div>
      ) : null}
    </Modal>
  );
}
