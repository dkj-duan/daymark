import React, { useEffect, useState } from 'react';
import {
  Alert, App as AntApp, Button, Empty, Form, Input, Modal, Segmented, Select, Space, Tag,
} from 'antd';
import {
  BranchesOutlined, DeleteOutlined, EditOutlined, FileAddOutlined, FileImageOutlined,
  FileMarkdownOutlined, FileOutlined, FileTextOutlined, FolderOutlined, HomeOutlined,
  ReloadOutlined, RobotOutlined, SaveOutlined, SearchOutlined,
} from '@ant-design/icons';
import { api } from '../../lib/api.js';
import SearchInput from '../../components/SearchInput.jsx';
import { RepoListSkeleton, RepoMarkdown, WorkspaceState } from './RepoWorkspaceParts.jsx';
import { useRepo, useRepoData } from './repoWorkspace.js';

function formatBytes(bytes) {
  if (!bytes) return '0 B';
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / 1024 / 1024).toFixed(2)} MB`;
}

function isMarkdownPath(p) {
  return /\.(md|markdown|mdx)$/i.test(p || '');
}

function isImagePath(p) {
  return /\.(png|jpg|jpeg|gif|webp|svg|ico|bmp)$/i.test(p || '');
}

function computeSimpleDiff(beforeText, afterText) {
  const a = String(beforeText || '').split('\n');
  const b = String(afterText || '').split('\n');
  if (a.length === b.length && a.every((v, i) => v === b[i])) return [];
  // Keep diff fast for large files using common prefix/suffix trim
  let start = 0;
  while (start < a.length && start < b.length && a[start] === b[start]) start += 1;
  let endA = a.length - 1;
  let endB = b.length - 1;
  while (endA >= start && endB >= start && a[endA] === b[endB]) { endA -= 1; endB -= 1; }
  const out = [];
  const ctxStart = Math.max(0, start - 2);
  for (let i = ctxStart; i < start; i += 1) out.push({ kind: 'ctx', oldNo: i + 1, newNo: i + 1, text: a[i] });
  const delSlice = a.slice(start, endA + 1);
  const addSlice = b.slice(start, endB + 1);
  const maxLines = 180;
  for (let i = 0; i < Math.min(delSlice.length, maxLines); i += 1) {
    out.push({ kind: 'del', oldNo: start + i + 1, newNo: '', text: delSlice[i] });
  }
  for (let i = 0; i < Math.min(addSlice.length, maxLines); i += 1) {
    out.push({ kind: 'add', oldNo: '', newNo: start + i + 1, text: addSlice[i] });
  }
  const ctxEnd = Math.min(a.length, endA + 3);
  for (let i = endA + 1; i < ctxEnd; i += 1) {
    out.push({ kind: 'ctx', oldNo: i + 1, newNo: (i - endA) + endB + 1, text: a[i] });
  }
  if (delSlice.length > maxLines || addSlice.length > maxLines) {
    out.push({ kind: 'note', oldNo: '', newNo: '', text: `……改动超过 ${maxLines} 行，仅展示前 ${maxLines} 行` });
  }
  return out;
}

function QuickSearchModal({ open, branch, onClose, onPick }) {
  const tree = useRepoData('tree', { ref: branch }, open);
  const [query, setQuery] = useState('');

  useEffect(() => { if (open) setQuery(''); }, [open]);

  const matches = (() => {
    const paths = tree.data?.paths || [];
    const q = query.trim().toLowerCase();
    if (!q) return paths.slice(0, 60);
    return paths.filter((p) => p.toLowerCase().includes(q)).slice(0, 80);
  })();

  return (
    <Modal open={open} title={`快速搜索文件 · ${branch}`} footer={null} width={600} onCancel={onClose}>
      <div className="repo-work-stack">
        <SearchInput autoFocus placeholder="输入文件名或路径关键字模糊匹配…" value={query} onChange={(e) => setQuery(e.target.value)} />
        {tree.pending ? (
          <RepoListSkeleton rows={5} />
        ) : tree.error ? (
          <Alert type="error" showIcon message={tree.error} />
        ) : matches.length ? (
          <div className="repo-work-tree-results">
            {matches.map((p) => (
              <button type="button" key={p} className="repo-work-link-row repo-work-file-row"
                onClick={() => { onPick(p); onClose(); }}>
                {isImagePath(p)
                  ? <FileImageOutlined className="repo-work-file-ico" />
                  : isMarkdownPath(p)
                    ? <FileMarkdownOutlined className="repo-work-file-ico is-md" />
                    : <FileOutlined className="repo-work-file-ico" />}
                <span className="repo-work-tree-path">{p}</span>
              </button>
            ))}
            {tree.data?.truncated && <div className="repo-work-muted" style={{ padding: '6px 10px' }}>仓库文件过多，仅索引前 5000 项。</div>}
          </div>
        ) : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="没有匹配的文件" />}
      </div>
    </Modal>
  );
}

function NewFileModal({ open, basePath, branch, onClose, onCreated }) {
  const { action } = useRepo();
  const [form] = Form.useForm();
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');

  useEffect(() => {
    if (!open) return;
    form.setFieldsValue({
      path: basePath ? `${basePath}/` : '',
      content: '',
      message: 'docs: add new file',
    });
    setErr('');
  }, [open, basePath, form]);

  const submit = async (values) => {
    setBusy(true);
    setErr('');
    try {
      const res = await action('file-save', {
        path: values.path.trim(),
        content: values.content || '',
        message: values.message.trim(),
        branch,
      });
      onCreated(res.path);
    } catch (e) {
      setErr(e.message || '创建文件失败');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal open={open} title="新建并提交文件" okText="提交到 GitHub" cancelText="取消"
      width={680} confirmLoading={busy} onCancel={onClose} onOk={() => form.submit()}>
      {err && <Alert type="error" showIcon message={err} style={{ marginBottom: 10 }} />}
      <Form form={form} layout="vertical" onFinish={submit}>
        <Form.Item name="path" label="文件路径（相对于仓库根目录）"
          rules={[{ required: true, whitespace: true, message: '请输入文件路径，如 docs/guide.md' }]}>
          <Input placeholder="docs/guide.md" maxLength={255} />
        </Form.Item>
        <Form.Item name="content" label="文件内容">
          <Input.TextArea rows={10} style={{ fontFamily: 'var(--font-mono, ui-monospace, monospace)', fontSize: 12.5 }} />
        </Form.Item>
        <Form.Item name="message" label="Commit 提交说明"
          rules={[{ required: true, whitespace: true, message: '请填写提交说明' }]}>
          <Input maxLength={500} />
        </Form.Item>
      </Form>
    </Modal>
  );
}

function ImportNoteModal({ open, basePath, branch, onClose, onImported }) {
  const { action } = useRepo();
  const [notes, setNotes] = useState([]);
  const [loading, setLoading] = useState(false);
  const [noteUid, setNoteUid] = useState('');
  const [path, setPath] = useState('');
  const [commitMsg, setCommitMsg] = useState('');
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState('');

  useEffect(() => {
    if (!open) return;
    setLoading(true);
    setErr('');
    setNoteUid('');
    setPath(basePath ? `${basePath}/` : 'docs/');
    setCommitMsg('');
    api('GET', '/api/notes?page=1&page_size=50').then(
      (res) => setNotes(res.items || []),
      (e) => setErr(e.message || '读取笔记列表失败'),
    ).finally(() => setLoading(false));
  }, [open, basePath]);

  const onSelectNote = (uid) => {
    setNoteUid(uid);
    const n = notes.find((x) => x.uid === uid);
    if (n) {
      const safe = (n.title || 'note').replace(/[\\/:*?"<>|\s]+/g, '-').slice(0, 60);
      setPath(`${basePath ? `${basePath}/` : 'docs/'}${safe}.md`);
      setCommitMsg(`docs: sync note "${n.title || safe}"`);
    }
  };

  const submit = async () => {
    if (!noteUid || !path.trim()) return;
    setBusy(true);
    setErr('');
    try {
      const res = await action('note-to-file', {
        note_uid: noteUid,
        path: path.trim(),
        message: commitMsg.trim() || 'docs: sync from Daymark note',
        branch,
      });
      onImported(res.path);
    } catch (e) {
      setErr(e.message || '同步笔记失败');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal open={open} title="从日迹笔记提交到仓库" okText="提交笔记" cancelText="取消"
      confirmLoading={busy} okButtonProps={{ disabled: !noteUid || !path.trim() }}
      onCancel={onClose} onOk={submit}>
      <div className="repo-work-stack">
        {err && <Alert type="error" showIcon message={err} />}
        <label className="repo-work-field">
          <span>选择笔记</span>
          <Select
            showSearch
            optionFilterProp="label"
            loading={loading}
            placeholder="搜索并选择要提交的笔记"
            value={noteUid || undefined}
            onChange={onSelectNote}
            options={notes.map((n) => ({
              value: n.uid,
              label: `${n.title || '无标题'}${n.folder ? ` (${n.folder})` : ''}`,
            }))}
          />
        </label>
        <label className="repo-work-field">
          <span>目标路径</span>
          <Input value={path} onChange={(e) => setPath(e.target.value)} placeholder="docs/notes.md 或 README.md" />
        </label>
        <label className="repo-work-field">
          <span>Commit 提交说明</span>
          <Input value={commitMsg} onChange={(e) => setCommitMsg(e.target.value)} placeholder="docs: update from note" />
        </label>
      </div>
    </Modal>
  );
}

export default function RepoFiles({ initialPath = '', onConsumedPath }) {
  const { repo, writable, action, ask } = useRepo();
  const { message, modal } = AntApp.useApp();
  const [branch, setBranch] = useState(repo.default_branch || 'main');
  const [currentPath, setCurrentPath] = useState(initialPath || '');
  const [editing, setEditing] = useState(false);
  const [editTab, setEditTab] = useState('edit'); // edit | diff
  const [viewMode, setViewMode] = useState('preview');
  const [draft, setDraft] = useState('');
  const [commitMsg, setCommitMsg] = useState('');
  const [saving, setSaving] = useState(false);
  const [newFileOpen, setNewFileOpen] = useState(false);
  const [noteOpen, setNoteOpen] = useState(false);
  const [searchOpen, setSearchOpen] = useState(false);

  const refs = useRepoData('refs');
  const contents = useRepoData('contents', { path: currentPath, ref: branch });

  useEffect(() => {
    const onKey = (e) => {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'p') {
        e.preventDefault();
        setSearchOpen(true);
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, []);

  useEffect(() => {
    if (initialPath) {
      setCurrentPath(initialPath);
      setEditing(false);
      onConsumedPath?.();
    }
  }, [initialPath, onConsumedPath]);

  const data = contents.data;
  const isFile = data?.kind === 'file';
  const dirBase = isFile
    ? currentPath.split('/').slice(0, -1).join('/')
    : currentPath;
  const crumbs = currentPath ? currentPath.split('/') : [];

  const startEdit = (initialText) => {
    setDraft(initialText ?? data?.content ?? '');
    setCommitMsg(`chore: update ${data?.path || currentPath}`);
    setEditTab('edit');
    setEditing(true);
  };

  const handleSaveFile = async () => {
    if (!commitMsg.trim() || saving) return;
    setSaving(true);
    try {
      await action('file-save', {
        path: data.path,
        sha: data.sha,
        branch,
        content: draft,
        message: commitMsg.trim(),
      });
      setEditing(false);
      contents.reload();
      message.success(`已提交 ${data.path}`);
    } catch (e) {
      message.error(e.message || '提交失败');
    } finally {
      setSaving(false);
    }
  };

  const handleDeleteFile = () => {
    modal.confirm({
      title: `删除文件 ${data.path}？`,
      content: `将从分支 ${branch} 中删除此文件并创建一次删除提交。`,
      okText: '确认删除',
      okButtonProps: { danger: true },
      cancelText: '取消',
      onOk: async () => {
        try {
          await action('file-delete', {
            path: data.path,
            sha: data.sha,
            branch,
            message: `chore: delete ${data.path}`,
          });
          message.success('文件已删除');
          setCurrentPath(dirBase);
        } catch (e) {
          message.error(e.message || '删除失败');
          throw e;
        }
      },
    });
  };

  const handleAiImproveReadme = () => {
    if (!data?.content) return;
    ask({
      mode: 'readme_patch',
      title: `AI 改进 ${data.name}`,
      sections: [
        `仓库：${repo.full_name || repo.name}（${repo.language || '未知语言'}）`,
        `简介：${repo.description || '无'}`,
        `当前文件（${data.path}）：\n${data.content}`,
      ],
      apply: (text) => {
        setDraft(text);
        setCommitMsg(`docs: improve ${data.name}`);
        setEditing(true);
      },
      applyLabel: '填入编辑器',
      autoStart: !repo.private,
    });
  };

  const branchOptions = (refs.data?.branches || [branch]).filter(Boolean).map((b) => ({ value: b, label: b }));

  return (
    <div className="repo-work-stack">
      <div className="repo-work-view-bar">
        <div className="repo-work-toolbar">
          <Select
            size="small"
            value={branch}
            onChange={(b) => { setBranch(b); setEditing(false); }}
            style={{ minWidth: 130 }}
            suffixIcon={<BranchesOutlined />}
            options={branchOptions}
            aria-label="选择分支"
          />
          <nav className="repo-work-breadcrumbs" aria-label="文件路径">
            <button type="button" onClick={() => { setCurrentPath(''); setEditing(false); }}>
              <HomeOutlined /> 根目录
            </button>
            {crumbs.map((seg, idx) => {
              const target = crumbs.slice(0, idx + 1).join('/');
              const last = idx === crumbs.length - 1;
              return (
                <React.Fragment key={target}>
                  <span className="repo-work-crumb-sep">/</span>
                  <button
                    type="button"
                    className={last ? 'is-current' : ''}
                    onClick={() => { if (!last) { setCurrentPath(target); setEditing(false); } }}
                  >
                    {seg}
                  </button>
                </React.Fragment>
              );
            })}
          </nav>
        </div>
        <Space size={6} wrap>
          <Button size="small" icon={<SearchOutlined />} onClick={() => setSearchOpen(true)}>快搜</Button>
          <Button size="small" type="text" icon={<ReloadOutlined />} onClick={contents.reload}>刷新</Button>
          {writable && (
            <>
              <Button size="small" icon={<FileTextOutlined />} onClick={() => setNoteOpen(true)}>从笔记导入</Button>
              <Button size="small" type="primary" icon={<FileAddOutlined />} onClick={() => setNewFileOpen(true)}>新建文件</Button>
            </>
          )}
        </Space>
      </div>

      <WorkspaceState request={contents} skeleton={<RepoListSkeleton rows={7} />}>{(res) => {
        if (res.kind === 'dir') {
          return res.items?.length ? (
            <div className="repo-work-list repo-work-files">
              {currentPath && (
                <button type="button" className="repo-work-link-row repo-work-file-row"
                  onClick={() => setCurrentPath(crumbs.slice(0, -1).join('/'))}>
                  <FolderOutlined className="repo-work-file-ico is-dir" />
                  <strong>..</strong>
                </button>
              )}
              {res.items.map((item) => (
                <button
                  type="button"
                  key={item.path}
                  className="repo-work-link-row repo-work-file-row"
                  onClick={() => { setCurrentPath(item.path); setEditing(false); }}
                >
                  {item.type === 'dir'
                    ? <FolderOutlined className="repo-work-file-ico is-dir" />
                    : isImagePath(item.name)
                      ? <FileImageOutlined className="repo-work-file-ico" />
                      : isMarkdownPath(item.name)
                        ? <FileMarkdownOutlined className="repo-work-file-ico is-md" />
                        : <FileOutlined className="repo-work-file-ico" />}
                  <strong className="repo-work-file-name">{item.name}</strong>
                  <span className="repo-work-muted">{item.type === 'dir' ? '' : formatBytes(item.size)}</span>
                </button>
              ))}
            </div>
          ) : (
            <div className="repo-work-box">
              <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="此目录暂无文件" />
            </div>
          );
        }

        const isMd = isMarkdownPath(res.name);
        return (
          <section className="repo-work-section">
            <div className="repo-work-section-head">
              <h3>
                {isMd ? <FileMarkdownOutlined /> : <FileOutlined />}
                <span>{res.name}</span>
                <Tag>{formatBytes(res.size)}</Tag>
              </h3>
              <Space size={6} wrap>
                {!editing && isMd && !res.binary && (
                  <Segmented
                    size="small"
                    value={viewMode}
                    onChange={setViewMode}
                    options={[{ value: 'preview', label: '预览' }, { value: 'raw', label: '源码' }]}
                  />
                )}
                {!editing && isMd && writable && res.editable && (
                  <Button size="small" type="text" className="repo-work-head-ai-btn"
                    icon={<RobotOutlined />} onClick={handleAiImproveReadme}>
                    AI 优化
                  </Button>
                )}
                {!editing && writable && res.editable && (
                  <Button size="small" icon={<EditOutlined />} onClick={() => startEdit()}>编辑</Button>
                )}
                {!editing && writable && (
                  <Button size="small" danger type="text" icon={<DeleteOutlined />}
                    onClick={handleDeleteFile} aria-label="删除文件" />
                )}
              </Space>
            </div>

            {res.is_image && res.image_url && !editing ? (
              <div className="repo-work-image-preview">
                <img src={res.image_url} alt={res.name} />
              </div>
            ) : res.binary ? (
              <div className="repo-work-box">
                <p className="repo-work-muted">二进制文件不支持在线预览，请前往 GitHub 查看或下载。</p>
                {res.html_url && <Button size="small" href={res.html_url} target="_blank" rel="noreferrer">在 GitHub 打开</Button>}
              </div>
            ) : editing ? (
              <div className="repo-work-file-editor">
                <Segmented size="small" value={editTab} onChange={setEditTab}
                  options={[{ value: 'edit', label: '编辑内容' }, { value: 'diff', label: '改动 Diff 预览' }]}
                  style={{ alignSelf: 'flex-start' }} />
                {editTab === 'edit' ? (
                  <Input.TextArea
                    value={draft}
                    onChange={(e) => setDraft(e.target.value)}
                    autoSize={{ minRows: 12, maxRows: 28 }}
                    style={{ fontFamily: 'var(--font-mono, ui-monospace, monospace)', fontSize: 12.5 }}
                  />
                ) : (
                  (() => {
                    const rows = computeSimpleDiff(res.content || '', draft);
                    if (!rows.length) {
                      return <div className="repo-work-box"><span className="repo-work-muted">内容未发生变化</span></div>;
                    }
                    return (
                      <div className="gt-diff-code repo-work-precommit-diff">
                        {rows.map((r, i) => (
                          <div key={i} className={`gt-dl gt-dl-${r.kind === 'add' ? 'add' : r.kind === 'del' ? 'del' : 'ctx'}`}>
                            <span className="gt-dl-no">{r.oldNo}</span>
                            <span className="gt-dl-no">{r.newNo}</span>
                            <span className="gt-dl-sign">{r.kind === 'add' ? '+' : r.kind === 'del' ? '−' : ''}</span>
                            <span className="gt-dl-txt">{r.text}</span>
                          </div>
                        ))}
                      </div>
                    );
                  })()
                )}
                <div className="repo-work-file-commit-bar">
                  <Input
                    value={commitMsg}
                    onChange={(e) => setCommitMsg(e.target.value)}
                    placeholder="填写 Commit 提交说明…"
                    maxLength={500}
                  />
                  <Button onClick={() => setEditing(false)} disabled={saving}>取消</Button>
                  <Button type="primary" icon={<SaveOutlined />} loading={saving}
                    disabled={!commitMsg.trim() || draft === (res.content || '')} onClick={handleSaveFile}>
                    提交到 {branch}
                  </Button>
                </div>
              </div>
            ) : (
              <div className="repo-work-file-view">
                {res.truncated && (
                  <Alert type="info" showIcon message="文件超过 512KB，仅显示前 512KB 内容（只读）。" style={{ marginBottom: 10 }} />
                )}
                {isMd && viewMode === 'preview' ? (
                  <div className="repo-work-readme"><RepoMarkdown text={res.content || ''} /></div>
                ) : (
                  <pre className="repo-work-code-block">{res.content || ''}</pre>
                )}
              </div>
            )}
          </section>
        );
      }}</WorkspaceState>

      <NewFileModal
        open={newFileOpen}
        basePath={dirBase}
        branch={branch}
        onClose={() => setNewFileOpen(false)}
        onCreated={(p) => {
          setNewFileOpen(false);
          setCurrentPath(p);
          setEditing(false);
          message.success(`已创建并提交 ${p}`);
        }}
      />
      <ImportNoteModal
        open={noteOpen}
        basePath={dirBase}
        branch={branch}
        onClose={() => setNoteOpen(false)}
        onImported={(p) => {
          setNoteOpen(false);
          setCurrentPath(p);
          setEditing(false);
          message.success(`已将笔记同步至 ${p}`);
        }}
      />
      <QuickSearchModal
        open={searchOpen}
        branch={branch}
        onClose={() => setSearchOpen(false)}
        onPick={(p) => { setCurrentPath(p); setEditing(false); }}
      />
    </div>
  );
}
