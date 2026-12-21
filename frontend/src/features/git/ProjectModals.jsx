import React, { useEffect, useMemo, useState } from 'react';
import {
  App as AntApp, Button, Checkbox, Input, Modal, Segmented, Space, Tag, Typography,
} from 'antd';
import {
  BranchesOutlined, FolderOpenOutlined, SearchOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../../lib/api.js';
import AuthorFilterSelect from './AuthorFilterSelect.jsx';
import { mergeAuthors, splitAuthorFilter } from './gitUtils.js';

export function AddProjectModal({ open, onClose, onAdded }) {
  const { message } = AntApp.useApp();
  const [name, setName] = useState('');
  const [path, setPath] = useState('');
  const [category, setCategory] = useState('work');
  const [authorFilter, setAuthorFilter] = useState([]);
  const [globalAuthors, setGlobalAuthors] = useState([]);
  const [repoAuthors, setRepoAuthors] = useState([]);
  const [busy, setBusy] = useState(false);
  const hasPicker = typeof window !== 'undefined' && !!window.pywebview?.api?.pick_folder;
  const authors = useMemo(() => mergeAuthors(globalAuthors, repoAuthors), [globalAuthors, repoAuthors]);

  useEffect(() => {
    if (open) { setName(''); setPath(''); setAuthorFilter([]); setRepoAuthors([]); }
  }, [open]);

  useEffect(() => {
    if (!open) return;
    api('GET', '/api/report/authors').then((d) => setGlobalAuthors(d.authors || [])).catch(() => {});
  }, [open]);

  useEffect(() => {
    if (!open || !path.trim()) { setRepoAuthors([]); return; }
    let cancelled = false;
    const t = setTimeout(() => {
      const p = path.trim();
      api('GET', `/api/report/authors?path=${encodeURIComponent(p)}`)
        .then((d) => { if (!cancelled) setRepoAuthors(d.authors || []); })
        .catch(() => { if (!cancelled) setRepoAuthors([]); });
    }, 300);
    return () => { cancelled = true; clearTimeout(t); };
  }, [open, path]);

  const pick = async () => {
    try {
      const p = await window.pywebview.api.pick_folder();
      if (p) {
        setPath(p);
        if (!name.trim()) setName(p.split(/[\\/]/).filter(Boolean).pop() || '');
      }
    } catch { message.error('打开文件夹选择器失败'); }
  };

  const submit = async () => {
    if (!path.trim()) { message.warning('请先选择或输入仓库路径'); return; }
    setBusy(true);
    try {
      const picked = splitAuthorFilter(authorFilter);
      const d = await api('POST', '/api/report/projects', {
        path: path.trim(),
        name: name.trim() || undefined,
        category,
        author_filter: picked.length ? picked : undefined,
      });
      const s = await api('POST', `/api/report/projects/${d.project.id}/sync`);
      if (s.error) message.warning(`已添加，但首次同步失败：${s.error}`);
      else {
        message.success(picked.length
          ? `已添加，仅收集上传人「${picked.join('、')}」的 ${s.added} 条提交`
          : `已添加，同步到 ${s.added} 条历史提交`);
      }
      onAdded?.();
      onClose();
    } catch (e) { message.error(e.message); }
    setBusy(false);
  };

  return (
    <Modal
      open={open} onCancel={onClose} width={560} title="添加 Git 项目"
      footer={
        <Space>
          <Button onClick={onClose}>取消</Button>
          <Button type="primary" onClick={submit} loading={busy} disabled={!path.trim()}>添加并同步</Button>
        </Space>
      }
    >
      <Space direction="vertical" size={14} style={{ width: '100%', marginTop: 10 }}>
        <div>
          <div className="set-field-lbl">项目名</div>
          <Input placeholder="可留空，默认取文件夹名" value={name} onChange={(e) => setName(e.target.value)} maxLength={50} />
        </div>
        <div>
          <div className="set-field-lbl">
            <span style={{ color: 'var(--red)' }}>* </span>仓库路径
            {hasPicker && (
              <Button size="small" style={{ marginLeft: 8 }} icon={<FolderOpenOutlined />} onClick={pick}>选择文件夹</Button>
            )}
          </div>
          <Input
            placeholder={hasPicker ? '点击「选择文件夹」，或直接粘贴路径' : '本地 git 仓库绝对路径'}
            value={path}
            onChange={(e) => setPath(e.target.value)}
            onPressEnter={submit}
          />
        </div>
        <div>
          <div className="set-field-lbl">项目类型</div>
          <Segmented
            value={category}
            onChange={setCategory}
            options={[
              { label: '工作项目', value: 'work' },
              { label: '个人项目', value: 'personal' },
            ]}
          />
          <div className="sf-note" style={{ marginTop: 6 }}>
            个人项目不进自动周报 / 月报 / 季报 / 年报；手动生成报告时仍可勾选。
          </div>
        </div>
        <div>
          <div className="set-field-lbl">只同步上传人（可多选）</div>
          <AuthorFilterSelect
            value={authorFilter}
            onChange={setAuthorFilter}
            authors={authors}
          />
          <div className="sf-note" style={{ marginTop: 6 }}>
            只收集所选作者的提交进日报；留空 = 所有作者。选定仓库后会列出该仓库作者，之后可在项目面板修改。
          </div>
        </div>
        <div className="sf-note">添加后立即同步历史提交，之后每 5 分钟自动收集。</div>
      </Space>
    </Modal>
  );
}

export function BatchScanModal({ open, onClose, onAdded }) {
  const { message } = AntApp.useApp();
  const [rootDir, setRootDir] = useState('');
  const [depth, setDepth] = useState(2);
  const [scanning, setScanning] = useState(false);
  const [repos, setRepos] = useState([]);
  const [selected, setSelected] = useState([]);
  const [category, setCategory] = useState('work');
  const [authorFilter, setAuthorFilter] = useState([]);
  const [globalAuthors, setGlobalAuthors] = useState([]);
  const [importing, setImporting] = useState(false);
  const hasPicker = typeof window !== 'undefined' && !!window.pywebview?.api?.pick_folder;

  useEffect(() => {
    if (!open) return;
    setRepos([]);
    setSelected([]);
    api('GET', '/api/report/authors').then((d) => setGlobalAuthors(d.authors || [])).catch(() => {});
  }, [open]);

  const doScan = async (dir, d = depth) => {
    const target = (dir ?? rootDir).trim();
    if (!target) { message.warning('请先选择或输入工作区目录'); return; }
    setScanning(true);
    try {
      const res = await api('POST', '/api/git/scan', { root_dir: target, max_depth: d });
      const list = res.repos || [];
      setRepos(list);
      setSelected(list.filter((r) => !r.exists).map((r) => r.path));
      if (!list.length) message.info('该目录下未发现 Git 仓库');
    } catch (e) { message.error(e.message); }
    setScanning(false);
  };

  const pick = async () => {
    try {
      const p = await window.pywebview.api.pick_folder();
      if (p) {
        setRootDir(p);
        doScan(p, depth);
      }
    } catch { message.error('打开文件夹选择器失败'); }
  };

  const selectable = repos.filter((r) => !r.exists);
  const allChecked = selectable.length > 0 && selected.length === selectable.length;

  const toggleAll = () => {
    setSelected(allChecked ? [] : selectable.map((r) => r.path));
  };

  const toggleOne = (p) => {
    setSelected((prev) => (prev.includes(p) ? prev.filter((x) => x !== p) : [...prev, p]));
  };

  const submit = async () => {
    if (!selected.length) { message.warning('请至少勾选一个未添加的仓库'); return; }
    setImporting(true);
    try {
      const items = repos
        .filter((r) => selected.includes(r.path))
        .map((r) => ({ path: r.path, name: r.name }));
      const pickedAuthors = splitAuthorFilter(authorFilter);
      const res = await api('POST', '/api/git/projects/batch', {
        items,
        category,
        author_filter: pickedAuthors.length ? pickedAuthors : undefined,
        sync: true,
      });
      message.success(`已导入 ${res.added} 个仓库，收集 ${res.synced_commits} 条提交`);
      onAdded?.();
      onClose();
    } catch (e) { message.error(e.message); }
    setImporting(false);
  };

  return (
    <Modal
      open={open} onCancel={onClose} width={660} title="批量扫描导入本地 Git 仓库"
      footer={
        <Space>
          <Button onClick={onClose}>取消</Button>
          <Button
            type="primary"
            onClick={submit}
            loading={importing}
            disabled={!selected.length}
          >
            导入所选 {selected.length > 0 ? `(${selected.length})` : ''} 并同步
          </Button>
        </Space>
      }
    >
      <Space direction="vertical" size={12} style={{ width: '100%', marginTop: 8 }}>
        <div className="gt-scan-bar">
          <Input
            placeholder="输入工作区根目录，例如 D:\project"
            value={rootDir}
            onChange={(e) => setRootDir(e.target.value)}
            onPressEnter={() => doScan()}
          />
          {hasPicker && (
            <Button icon={<FolderOpenOutlined />} onClick={pick}>选择目录</Button>
          )}
          <Segmented
            size="small"
            value={depth}
            onChange={(v) => { setDepth(v); if (rootDir.trim()) doScan(rootDir, v); }}
            options={[
              { label: '1 层', value: 1 },
              { label: '2 层', value: 2 },
              { label: '3 层', value: 3 },
            ]}
          />
          <Button type="primary" ghost icon={<SearchOutlined />} loading={scanning} onClick={() => doScan()}>
            扫描
          </Button>
        </div>

        {repos.length > 0 && (
          <>
            <div className="gt-scan-head">
              <Checkbox
                checked={allChecked}
                indeterminate={selected.length > 0 && !allChecked}
                disabled={!selectable.length}
                onChange={toggleAll}
              >
                发现 <b>{repos.length}</b> 个仓库（可导入 <b>{selectable.length}</b> 个，已存在 {repos.length - selectable.length} 个）
              </Checkbox>
              <Segmented
                size="small"
                value={category}
                onChange={setCategory}
                options={[
                  { label: '工作项目', value: 'work' },
                  { label: '个人项目', value: 'personal' },
                ]}
              />
            </div>

            <div className="gt-scan-list">
              {repos.map((r) => {
                const checked = selected.includes(r.path);
                return (
                  <label
                    key={r.path}
                    className={`gt-scan-item${r.exists ? ' exists' : ''}${checked ? ' on' : ''}`}
                  >
                    <Checkbox
                      checked={checked}
                      disabled={r.exists}
                      onChange={() => toggleOne(r.path)}
                    />
                    <div className="gt-scan-info">
                      <div className="gt-scan-top">
                        <span className="gt-scan-name">{r.name}</span>
                        {r.branch && (
                          <span className="gt-branch-pill"><BranchesOutlined /> {r.branch}</span>
                        )}
                        {r.exists && <Tag style={{ marginInlineEnd: 0 }}>已添加</Tag>}
                        {r.last_commit_at && (
                          <span className="gt-scan-time">{dayjs(r.last_commit_at).format('YYYY-MM-DD')}</span>
                        )}
                      </div>
                      <div className="gt-scan-path" title={r.path}>
                        {r.last_subject ? `${r.last_subject} · ` : ''}{r.path}
                      </div>
                    </div>
                  </label>
                );
              })}
            </div>

            <div>
              <div className="set-field-lbl">统一只同步上传人（可选）</div>
              <AuthorFilterSelect
                value={authorFilter}
                onChange={setAuthorFilter}
                authors={globalAuthors}
              />
            </div>
          </>
        )}
      </Space>
    </Modal>
  );
}

export function EditProjectModal({ open, project, onClose, onSaved }) {
  const { message } = AntApp.useApp();
  const [name, setName] = useState('');
  const [path, setPath] = useState('');
  const [category, setCategory] = useState('work');
  const [busy, setBusy] = useState(false);
  const hasPicker = typeof window !== 'undefined' && !!window.pywebview?.api?.pick_folder;

  useEffect(() => {
    if (!open || !project) return;
    setName(project.name || '');
    setPath(project.path || '');
    setCategory(project.category || 'work');
  }, [open, project]);

  const pick = async () => {
    try {
      const p = await window.pywebview.api.pick_folder();
      if (p) setPath(p);
    } catch { message.error('打开文件夹选择器失败'); }
  };

  const submit = async () => {
    if (!project) return;
    if (!path.trim()) { message.warning('仓库路径不能为空'); return; }
    setBusy(true);
    try {
      await api('PUT', `/api/report/projects/${project.id}`, {
        name: name.trim() || undefined,
        path: path.trim(),
        category,
      });
      message.success('项目已更新');
      onSaved?.();
      onClose();
    } catch (e) { message.error(e.message); }
    setBusy(false);
  };

  return (
    <Modal
      open={open} onCancel={onClose} width={560} title="编辑项目"
      footer={(
        <Space>
          <Button onClick={onClose}>取消</Button>
          <Button type="primary" onClick={submit} loading={busy}>保存</Button>
        </Space>
      )}
    >
      <Space direction="vertical" size={14} style={{ width: '100%', marginTop: 10 }}>
        <div>
          <div className="set-field-lbl">项目名</div>
          <Input value={name} onChange={(e) => setName(e.target.value)}
                 placeholder="留空则保留原名称" maxLength={50} />
        </div>
        <div>
          <div className="set-field-lbl">
            仓库路径
            {hasPicker && (
              <Button size="small" style={{ marginLeft: 8 }} icon={<FolderOpenOutlined />} onClick={pick}>
                选择文件夹
              </Button>
            )}
          </div>
          <Input value={path} onChange={(e) => setPath(e.target.value)}
                 placeholder="本地 git 仓库绝对路径" onPressEnter={submit} />
          <div className="sf-note" style={{ marginTop: 6 }}>
            改路径后建议点一次「同步」，按新仓库重新收集提交。
          </div>
        </div>
        <div>
          <div className="set-field-lbl">项目类型</div>
          <Segmented
            value={category}
            onChange={setCategory}
            options={[
              { label: '工作项目', value: 'work' },
              { label: '个人项目', value: 'personal' },
            ]}
          />
          <div className="sf-note" style={{ marginTop: 6 }}>
            个人项目不进自动周报 / 月报 / 季报 / 年报；手动生成报告时仍可勾选。
          </div>
        </div>
      </Space>
    </Modal>
  );
}

export function AuthorFilterModal({ open, project, onClose, onSaved }) {
  const { message } = AntApp.useApp();
  const [val, setVal] = useState([]);
  const [authors, setAuthors] = useState([]);
  const [pruneOld, setPruneOld] = useState(false);
  const [pruneMerges, setPruneMerges] = useState(false);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!open || !project) return;
    setVal(splitAuthorFilter(project.author_filter));
    setPruneOld(false);
    setPruneMerges(false);
    setAuthors([]);
    Promise.all([
      api('GET', '/api/report/authors'),
      api('GET', `/api/report/authors?path=${encodeURIComponent(project.path || '')}`),
    ])
      .then(([g, r]) => setAuthors(mergeAuthors(g.authors || [], r.authors || [])))
      .catch(() => {});
  }, [open, project]);

  const save = async (alsoSync) => {
    if (!project) return;
    setBusy(true);
    try {
      const picked = splitAuthorFilter(val);
      await api('PUT', `/api/report/projects/${project.id}`, { author_filter: picked });

      let pruned = 0;
      if ((pruneOld && picked.length > 0) || pruneMerges) {
        const pr = await api('POST', `/api/git/projects/${project.id}/prune`, {
          author_filter: pruneOld ? picked : [],
          remove_merges: pruneMerges,
        });
        pruned = pr.deleted || 0;
      }

      if (alsoSync) {
        const r = await api('POST', `/api/report/projects/${project.id}/sync`);
        if (r.error) message.warning(`已保存过滤，同步失败：${r.error}`);
        else {
          const extra = pruned > 0 ? `，已清理 ${pruned} 条历史记录` : '';
          message.success(`已保存并同步（新增 ${r.added} 条${extra}）`);
        }
      } else {
        const extra = pruned > 0 ? `，已清理 ${pruned} 条历史记录` : '';
        message.success(picked.length
          ? `已保存上传人「${picked.join('、')}」${extra}`
          : `已清除上传人过滤（收集全部作者）${extra}`);
      }
      onSaved?.();
      onClose();
    } catch (e) { message.error(e.message); }
    setBusy(false);
  };

  return (
    <Modal
      open={open}
      onCancel={onClose}
      width={500}
      title={`上传人过滤与历史清理 · ${project?.name ?? ''}`}
      footer={
        <Space>
          <Button onClick={onClose}>取消</Button>
          <Button loading={busy} onClick={() => save(false)}>保存</Button>
          <Button type="primary" loading={busy} onClick={() => save(true)}>保存并同步</Button>
        </Space>
      }
    >
      <Space direction="vertical" size={12} style={{ width: '100%', marginTop: 10 }}>
        <div>
          <div className="set-field-lbl">只同步上传人（可多选）</div>
          <AuthorFilterSelect value={val} onChange={setVal} authors={authors} />
        </div>
        <div className="gt-prune-box">
          <Checkbox
            checked={pruneOld}
            disabled={val.length === 0}
            onChange={(e) => setPruneOld(e.target.checked)}
          >
            同时清理该仓库中<strong>非所选上传人</strong>的历史提交记录
          </Checkbox>
          <Checkbox
            checked={pruneMerges}
            onChange={(e) => setPruneMerges(e.target.checked)}
          >
            同时清理历史 <code>Merge ...</code> 合并提交噪音
          </Checkbox>
        </div>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          留空 = 收集全部作者；清理仅移除已收录的日报提交条目，不影响本地 Git 仓库本身。
        </Typography.Text>
      </Space>
    </Modal>
  );
}

export function DeleteProjectModal({ open, project, onClose, onDeleted }) {
  const { message } = AntApp.useApp();
  const [delEntries, setDelEntries] = useState(false);
  const [deleting, setDeleting] = useState(false);

  useEffect(() => {
    if (open) setDelEntries(false);
  }, [open]);

  const confirm = async () => {
    if (!project) return;
    setDeleting(true);
    try {
      await api('DELETE', `/api/report/projects/${project.id}`, { delete_entries: delEntries });
      message.success(delEntries ? '已删除项目及其 Git 提交记录' : '已删除项目（历史提交保留）');
      onDeleted?.(project);
      onClose();
    } catch (e) { message.error(e.message); }
    setDeleting(false);
  };

  return (
    <Modal
      open={open} onCancel={onClose} width={460}
      title={`删除项目「${project?.name ?? ''}」`}
      okText="删除" okButtonProps={{ danger: true, loading: deleting }} onOk={confirm}
    >
      <Space direction="vertical" size={10} style={{ marginTop: 10, width: '100%' }}>
        <Checkbox checked={delEntries} onChange={(e) => setDelEntries(e.target.checked)}>
          同时删除该项目的 Git 提交记录
        </Checkbox>
        <Typography.Text type="secondary" style={{ fontSize: 12 }}>
          {delEntries ? '提交将永久删除；日报已生成文字不受影响。' : '默认保留历史，条目显示为「已删除项目」。'}
        </Typography.Text>
      </Space>
    </Modal>
  );
}
