import React, { useEffect, useState } from 'react';
import {
  Alert, App as AntApp, Button, Checkbox, Empty, Form, Input, Modal, Popconfirm,
  Segmented, Select, Space, Tag, Tooltip,
} from 'antd';
import {
  ArrowLeftOutlined, CheckSquareOutlined, DeleteOutlined, EditOutlined,
  PlusOutlined, ReloadOutlined, RobotOutlined, SyncOutlined, TagsOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../../lib/api.js';
import { parsePatchLines } from '../git/gitUtils.js';
import SearchInput from '../../components/SearchInput.jsx';
import { TaxonomyModal, TodoToIssueModal } from './RepoTaxonomyModals.jsx';
import { RepoDetailSkeleton, RepoListSkeleton, RepoMarkdown, WorkspacePages, WorkspaceRecord, WorkspaceState } from './RepoWorkspaceParts.jsx';
import { WORKSPACE_API, useRepo, useRepoData } from './repoWorkspace.js';
import '../../styles/git.css';

const FILTERS = [{ value: 'open', label: '打开' }, { value: 'closed', label: '已关闭' }, { value: 'all', label: '全部' }];
const SUBTABS = [
  { value: 'discussion', label: '讨论' }, { value: 'files', label: '改动文件' },
  { value: 'checks', label: '检查' }, { value: 'reviews', label: '审阅' },
];
const MERGE_METHODS = [{ value: 'squash', label: 'Squash 合并' },
  { value: 'merge', label: '创建合并提交' }, { value: 'rebase', label: 'Rebase 合并' }];
const REVIEW_EVENTS = [
  { value: 'COMMENT', label: '评论' }, { value: 'APPROVE', label: '批准' },
  { value: 'REQUEST_CHANGES', label: '请求修改' },
];
const REACTION_ITEMS = [
  { key: '+1', emoji: '👍' },
  { key: 'heart', emoji: '❤️' },
  { key: 'hooray', emoji: '🎉' },
  { key: 'rocket', emoji: '🚀' },
  { key: 'eyes', emoji: '👀' },
];

function parseTitleBody(raw) {
  const txt = String(raw || '').trim();
  const match = txt.match(/^TITLE:\s*(.+?)\r?\n+([\s\S]*)$/i);
  if (match) return { title: match[1].trim().slice(0, 256), body: match[2].trim() };
  return { title: '', body: txt };
}

function dateLabel(value) {
  return value ? dayjs(value).format('YYYY-MM-DD HH:mm') : '';
}

function Status({ item }) {
  if (item.merged) return <Tag color="purple">已合并</Tag>;
  if (item.draft) return <Tag>草稿</Tag>;
  return item.state === 'open' ? <Tag color="green">打开</Tag> : <Tag>已关闭</Tag>;
}

function IssueEditor({ item, close, saved }) {
  const { action, repo } = useRepo();
  const { message, modal } = AntApp.useApp();
  const [busy, setBusy] = useState(false);
  const [aiBusy, setAiBusy] = useState(false);
  const [labelAiBusy, setLabelAiBusy] = useState(false);
  const [idea, setIdea] = useState('');
  const [error, setError] = useState('');
  const [form] = Form.useForm();
  const labels = useRepoData('labels');
  const availableLabels = labels.data?.items || [];

  const draftWithAi = () => {
    const prompt = idea.trim() || form.getFieldValue('title') || '';
    if (!prompt) { message.info('请先输入一句想法或标题'); return; }
    const run = async (confirmPrivate) => {
      setAiBusy(true);
      try {
        const res = await action('ai', {
          mode: 'issue_draft',
          context: `仓库：${repo.full_name || repo.name}\n想法：${prompt}`,
          confirm_private: confirmPrivate,
        });
        const parsed = parseTitleBody(res.markdown);
        if (parsed.title) form.setFieldValue('title', parsed.title);
        if (parsed.body) form.setFieldValue('body', parsed.body);
        message.success('AI 已起草 Issue，请检查后提交');
      } catch (e) {
        setError(e.message || 'AI 起草失败');
      } finally {
        setAiBusy(false);
      }
    };
    if (repo.private) {
      modal.confirm({
        title: '私有仓库确认', content: '确认将此想法与仓库名发送给 AI 模型起草 Issue？',
        okText: '确认', cancelText: '取消', onOk: () => run(true),
      });
    } else run(false);
  };

  const suggestLabels = () => {
    const title = form.getFieldValue('title') || '';
    const body = form.getFieldValue('body') || '';
    if (!availableLabels.length) { message.info('仓库暂无可用标签'); return; }
    if (!title.trim() && !body.trim()) { message.info('请先填写标题或正文'); return; }
    const run = async (confirmPrivate) => {
      setLabelAiBusy(true);
      try {
        const res = await action('ai', {
          mode: 'labels_suggest',
          context: `可选标签：${availableLabels.join(', ')}\n标题：${title}\n正文：${body.slice(0, 4000)}`,
          confirm_private: confirmPrivate,
        });
        const picked = String(res.markdown || '').split(/[,，\n]+/)
          .map((s) => s.trim()).filter((s) => availableLabels.includes(s));
        if (picked.length) {
          form.setFieldValue('labels', [...new Set([...(form.getFieldValue('labels') || []), ...picked])]);
          message.success(`已推荐 ${picked.length} 个标签`);
        } else {
          message.info('未找到高度匹配的已有标签');
        }
      } catch (e) {
        setError(e.message || 'AI 推荐标签失败');
      } finally {
        setLabelAiBusy(false);
      }
    };
    if (repo.private) {
      modal.confirm({
        title: '私有仓库确认', content: '确认将此 Issue 标题正文发送给 AI 推荐标签？',
        okText: '确认', cancelText: '取消', onOk: () => run(true),
      });
    } else run(false);
  };

  const save = async (values) => {
    setBusy(true);
    setError('');
    try {
      const result = await action(item ? 'issue-update' : 'issue-create', {
        ...values, number: item?.number,
        labels: (values.labels || []).map((label) => label.trim()).filter(Boolean),
      });
      saved(result);
    } catch (err) {
      setError(err.message || '保存失败');
    } finally {
      setBusy(false);
    }
  };
  return <Modal open title={item ? `编辑 Issue #${item.number}` : '新建 Issue'} onCancel={close}
    width={620} maskClosable={!busy} closable={!busy} keyboard={!busy} confirmLoading={busy}
    cancelButtonProps={{ disabled: busy }} okText={item ? '保存修改' : '创建 Issue'} cancelText="取消"
    onOk={() => form.submit()}>
    {error && <Alert showIcon type="error" message={error} style={{ marginBottom: 8 }} />}
    {!item && (
      <div className="repo-work-ai-draft-strip">
        <Input size="small" placeholder="一句话描述想法，让 AI 帮你扩写成结构化 Issue…"
          value={idea} onChange={(e) => setIdea(e.target.value)} onPressEnter={draftWithAi} />
        <Button size="small" icon={<RobotOutlined />} loading={aiBusy} onClick={draftWithAi}>AI 起草</Button>
      </div>
    )}
    <Form form={form} layout="vertical" onFinish={save}
      initialValues={{ title: item?.title || '', body: item?.body || '', labels: item?.labels || [] }}>
      <Form.Item name="title" label="标题" rules={[{ required: true, whitespace: true, message: '请输入标题' }]}>
        <Input maxLength={256} />
      </Form.Item>
      <Form.Item name="body" label="正文"><Input.TextArea rows={7} maxLength={65000} /></Form.Item>
      <Form.Item name="labels" label={(
        <span className="repo-work-form-label-row">
          <span>标签</span>
          <Button size="small" type="link" icon={<RobotOutlined />} loading={labelAiBusy}
            style={{ height: 'auto', padding: 0 }} onClick={suggestLabels}>AI 推荐</Button>
        </span>
      )}>
        <Select mode="tags" tokenSeparators={[',', '，']} loading={labels.pending} placeholder="选择或输入已有标签名称"
          options={availableLabels.map((value) => ({ value }))} />
      </Form.Item>
    </Form>
  </Modal>;
}

function PullEditor({ item, initialHead = '', close, saved }) {
  const { action, identity, repo } = useRepo();
  const { message, modal } = AntApp.useApp();
  const refs = useRepoData('refs', {}, !item);
  const [form] = Form.useForm();
  const [busy, setBusy] = useState(false);
  const [aiBusy, setAiBusy] = useState(false);
  const [error, setError] = useState('');
  const branches = refs.data?.branches || [];

  const draftPrWithAi = () => {
    const head = form.getFieldValue('head');
    const base = form.getFieldValue('base');
    if (!head || !base || head === base) { message.info('请选择不同的来源分支与目标分支'); return; }
    const run = async (confirmPrivate) => {
      setAiBusy(true);
      setError('');
      try {
        const q = new URLSearchParams({ ...identity, base, head }).toString();
        const cmp = await api('GET', `${WORKSPACE_API}/compare?${q}`);
        const commitsText = (cmp.commits || []).slice(0, 40)
          .map((c) => `${c.sha.slice(0, 7)} ${c.message.split('\n')[0]}`).join('\n');
        const filesText = (cmp.files || []).slice(0, 30)
          .map((f) => `${f.path} (+${f.added}/-${f.deleted})${f.patch ? `\n${f.patch.slice(0, 1200)}` : ''}`)
          .join('\n\n');
        const ctxParts = [
          `仓库：${repo.full_name || repo.name}`,
          `分支比较：${head} → ${base}（共 ${cmp.total ?? 0} 个提交，变更 ${cmp.files?.length ?? 0} 个文件）`,
          form.getFieldValue('title') ? `当前标题草稿：${form.getFieldValue('title')}` : '',
          commitsText ? `提交记录：\n${commitsText}` : '提交记录：（无）',
          filesText ? `改动文件与部分 Diff：\n${filesText}` : '',
        ].filter(Boolean).join('\n\n').slice(0, 22000);
        const res = await action('ai', {
          mode: 'pull_draft',
          context: ctxParts,
          confirm_private: confirmPrivate,
        });
        const parsed = parseTitleBody(res.markdown);
        if (parsed.title) form.setFieldValue('title', parsed.title);
        if (parsed.body) form.setFieldValue('body', parsed.body);
        message.success(`AI 已基于 ${cmp.commits?.length || 0} 条真实提交起草 PR`);
      } catch (e) {
        setError(e.message || 'AI 起草失败');
      } finally {
        setAiBusy(false);
      }
    };
    if (repo.private) {
      modal.confirm({
        title: '私有仓库确认', content: `将读取 ${head} → ${base} 的真实提交与改动 Diff 发送给 AI 起草 PR，确认继续？`,
        okText: '确认', cancelText: '取消', onOk: () => run(true),
      });
    } else run(false);
  };

  const save = async (values) => {
    setBusy(true);
    setError('');
    try {
      const result = item
        ? await action('pull-update', { number: item.number, title: values.title, body: values.body, labels: values.labels })
        : await action('pull-create', {
          title: values.title, body: values.body || '', head: values.head, base: values.base, draft: Boolean(values.draft),
        });
      saved(result);
    } catch (e) {
      setError(e.message || '保存 PR 失败');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Modal open title={item ? `编辑 PR #${item.number}` : '新建 Pull Request'} width={640}
      okText={item ? '保存修改' : '创建 PR'} cancelText="取消" confirmLoading={busy}
      onCancel={close} onOk={() => form.submit()}>
      {error && <Alert type="error" showIcon message={error} style={{ marginBottom: 8 }} />}
      <Form form={form} layout="vertical" onFinish={save}
        initialValues={{
          head: initialHead || undefined,
          base: repo.default_branch || 'main',
          title: item?.title || '',
          body: item?.body || '',
          labels: item?.labels || [],
          draft: false,
        }}>
        {!item && (
          <div className="repo-work-form-grid">
            <Form.Item name="base" label="目标分支 (base)" rules={[{ required: true, message: '请选择目标分支' }]}>
              <Select showSearch options={branches.map((b) => ({ value: b, label: b }))} />
            </Form.Item>
            <Form.Item name="head" label="来源分支 (head)" rules={[{ required: true, message: '请选择来源分支' }]}>
              <Select showSearch options={branches.map((b) => ({ value: b, label: b }))} />
            </Form.Item>
          </div>
        )}
        <Form.Item name="title" label={(
          <span className="repo-work-form-label-row">
            <span>标题</span>
            {!item && (
              <Button size="small" type="link" icon={<RobotOutlined />} loading={aiBusy}
                style={{ height: 'auto', padding: 0 }} onClick={draftPrWithAi}>AI 起草</Button>
            )}
          </span>
        )} rules={[{ required: true, whitespace: true, message: '请输入 PR 标题' }]}>
          <Input maxLength={256} />
        </Form.Item>
        <Form.Item name="body" label="描述 (Markdown)"><Input.TextArea rows={7} maxLength={65000} /></Form.Item>
        {item ? (
          <Form.Item name="labels" label="标签">
            <Select mode="tags" tokenSeparators={[',', '，']} placeholder="添加或移除标签" />
          </Form.Item>
        ) : (
          <Form.Item name="draft" valuePropName="checked"><Checkbox>创建为草稿 PR (Draft)</Checkbox></Form.Item>
        )}
      </Form>
    </Modal>
  );
}

function CommentList({ comments, editable = false, onChanged }) {
  const { action } = useRepo();
  const { message } = AntApp.useApp();
  const [editingId, setEditingId] = useState(null);
  const [draft, setDraft] = useState('');
  const [busy, setBusy] = useState(false);

  const saveEdit = async (cid) => {
    if (!draft.trim() || busy) return;
    setBusy(true);
    try {
      await action('comment-update', { comment_id: cid, body: draft });
      setEditingId(null);
      message.success('评论已更新');
      onChanged?.();
    } catch (e) {
      message.error(e.message || '更新失败');
    } finally {
      setBusy(false);
    }
  };

  const removeComment = async (cid) => {
    try {
      await action('comment-delete', { comment_id: cid });
      message.success('评论已删除');
      onChanged?.();
    } catch (e) {
      message.error(e.message || '删除失败');
    }
  };

  const react = async (cid, content) => {
    try {
      await action('reaction', { comment_id: cid, content });
      message.success('已添加回应');
    } catch (e) {
      message.error(e.message || '添加回应失败');
    }
  };

  return comments?.length ? comments.map((comment) => (
    <article className="repo-work-box" key={comment.id}>
      <div className="repo-work-comment-head">
        <strong>{comment.author || 'GitHub 用户'}</strong>
        {comment.state && <Tag>{comment.state}</Tag>}
        <span className="repo-work-muted">{dateLabel(comment.created_at)}</span>
        {editable && editingId !== comment.id && (
          <Space size={2} style={{ marginLeft: 'auto' }}>
            <Button size="small" type="text" icon={<EditOutlined />}
              onClick={() => { setEditingId(comment.id); setDraft(comment.body || ''); }} />
            <Popconfirm title="删除此条评论？" okText="删除" cancelText="取消"
              onConfirm={() => removeComment(comment.id)}>
              <Button size="small" type="text" danger icon={<DeleteOutlined />} />
            </Popconfirm>
          </Space>
        )}
      </div>
      {comment.path && <p><code>{comment.path}{comment.line && `:${comment.line}`}</code></p>}
      {editingId === comment.id ? (
        <div className="repo-work-stack" style={{ marginTop: 8 }}>
          <Input.TextArea rows={4} value={draft} onChange={(e) => setDraft(e.target.value)} />
          <Space>
            <Button size="small" type="primary" loading={busy} onClick={() => saveEdit(comment.id)}>保存</Button>
            <Button size="small" onClick={() => setEditingId(null)}>取消</Button>
          </Space>
        </div>
      ) : (
        <>
          {comment.body && <RepoMarkdown text={comment.body} />}
          {editable && (
            <div className="repo-work-reactions">
              {REACTION_ITEMS.map((r) => (
                <button type="button" key={r.key} className="repo-work-react-btn"
                  onClick={() => react(comment.id, r.key)} title={`回应 ${r.emoji}`}>
                  {r.emoji}
                </button>
              ))}
            </div>
          )}
        </>
      )}
    </article>
  )) : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无评论" />;
}

function CommentComposer({ number, kind, value, change, onPosted }) {
  const { action } = useRepo();
  const { message } = AntApp.useApp();
  const [busy, setBusy] = useState(false);
  const post = async () => {
    if (!value.trim() || busy) return;
    setBusy(true);
    try {
      await action('comment', { number, kind, body: value });
      change('');
      message.success('已发到 GitHub');
      onPosted();
    } catch (err) {
      message.error(err.message || '评论发送失败');
    } finally {
      setBusy(false);
    }
  };
  return <div className="repo-work-stack repo-work-box">
    <Input.TextArea aria-label="评论草稿" rows={4} maxLength={65000} value={value}
      onChange={(event) => change(event.target.value)} placeholder="写评论，支持 Markdown" />
    <Button type="primary" className="repo-work-align-start" disabled={!value.trim()}
      loading={busy} onClick={post}>发送评论</Button>
  </div>;
}

function DiffFile({ file, first, item, writable }) {
  const { action } = useRepo();
  const { message } = AntApp.useApp();
  const [inlineTarget, setInlineTarget] = useState(null); // { line, side }
  const [inlineBody, setInlineBody] = useState('');
  const [busy, setBusy] = useState(false);

  const sendInline = async () => {
    if (!inlineTarget || !inlineBody.trim() || busy || !item?.sha) return;
    setBusy(true);
    try {
      await action('pull-inline-comment', {
        number: item.number,
        sha: item.sha,
        path: file.path,
        line: inlineTarget.line,
        side: inlineTarget.side,
        body: inlineBody,
      });
      setInlineTarget(null);
      setInlineBody('');
      message.success('行内评论已发送到 GitHub');
    } catch (e) {
      message.error(e.message || '行内评论发送失败');
    } finally {
      setBusy(false);
    }
  };

  return <details className="gt-diff-file" open={first || undefined}>
    <summary className="gt-diff-file-head">
      <span className="gt-diff-path">{file.path}</span>
      <Tag>{file.status}</Tag><span className="gt-diff-stat">+{file.added} / −{file.deleted}</span>
    </summary>
    <div className="gt-diff-body">
      {file.previous_path && <div className="gt-diff-note">原路径 {file.previous_path}</div>}
      {file.patch ? <div className="gt-diff-code">
        {parsePatchLines(file.patch).map((line, i) => {
          const canComment = writable && item?.sha && line.kind !== 'hunk' && (line.newNo || line.oldNo);
          const lineNo = line.kind === 'del' ? Number(line.oldNo) : Number(line.newNo);
          const side = line.kind === 'del' ? 'LEFT' : 'RIGHT';
          const isOpen = inlineTarget && inlineTarget.line === lineNo && inlineTarget.side === side;
          return (
            <React.Fragment key={i}>
              <div className={`gt-dl gt-dl-${line.kind}${canComment ? ' has-inline-act' : ''}`}>
                <span className="gt-dl-no">{line.oldNo}</span><span className="gt-dl-no">{line.newNo}</span>
                <span className="gt-dl-sign">
                  {canComment && (
                    <button type="button" className="repo-work-diff-add-btn" title="在此行添加审阅评论"
                      onClick={() => { setInlineTarget(isOpen ? null : { line: lineNo, side }); setInlineBody(''); }}>
                      +
                    </button>
                  )}
                  {line.kind === 'add' ? '+' : line.kind === 'del' ? '−' : ''}
                </span>
                <span className="gt-dl-txt">{line.text}</span>
              </div>
              {isOpen && (
                <div className="repo-work-inline-comment-box">
                  <Input.TextArea rows={2} placeholder={`评论 ${file.path}:${lineNo}（Markdown）…`}
                    value={inlineBody} onChange={(e) => setInlineBody(e.target.value)} />
                  <Space size={6}>
                    <Button size="small" type="primary" loading={busy} disabled={!inlineBody.trim()} onClick={sendInline}>
                      发送行内评论
                    </Button>
                    <Button size="small" onClick={() => setInlineTarget(null)}>取消</Button>
                  </Space>
                </div>
              )}
            </React.Fragment>
          );
        })}
      </div> : <div className="gt-diff-note">GitHub 没有提供此文件的文本 Diff。</div>}
      {file.truncated && <div className="gt-diff-note">此 Diff 超出展示上限，已截取部分内容。</div>}
    </div>
  </details>;
}

function DraftButton({ item, comments, mode, apply, files }) {
  const { ask, identity, repo } = useRepo();
  const { message } = AntApp.useApp();
  const [includeComments, setIncludeComments] = useState(false);
  const [includePatch, setIncludePatch] = useState(true);
  const [loadingFiles, setLoadingFiles] = useState(false);

  const start = async () => {
    let loadedFiles = files;
    if (mode === 'pull' && !loadedFiles) {
      setLoadingFiles(true);
      try {
        const q = new URLSearchParams({ ...identity, number: item.number, page: 1 });
        loadedFiles = await api('GET', `${WORKSPACE_API}/files?${q}`);
      } catch (err) {
        message.error(err.message || '加载 PR 改动文件失败');
        setLoadingFiles(false);
        return;
      } finally {
        setLoadingFiles(false);
      }
    }
    const material = [`#${item.number} ${item.title}\n${item.body}`];
    if (mode === 'pull') {
      material.push(`分支 ${item.head} → ${item.base}，提交 ${item.sha || '未知'}`);
      if (loadedFiles?.items?.length) material.push(loadedFiles.items.map((f) =>
        `${f.path} (+${f.added}/-${f.deleted})${includePatch && f.patch ? `\n${f.patch}` : ''}`).join('\n\n'));
    }
    if (includeComments && comments?.length) {
      material.push(`当前页评论\n${comments.map((c) => `${c.author}: ${c.body}`).join('\n\n')}`);
    }
    ask({
      mode, sections: material, apply, applyLabel: '放入评论草稿',
      title: mode === 'pull' ? 'AI 审阅 PR' : 'AI 整理 Issue',
      note: loadedFiles ? '只分析当前页的文件。发送前可检查下面的完整文本。' : undefined,
      autoStart: !repo.private,
    });
  };
  return <div className="repo-work-toolbar">
    <Button icon={<RobotOutlined />} loading={loadingFiles} onClick={start}>
      {mode === 'pull' ? 'AI 审阅 PR' : 'AI 整理 Issue'}
    </Button>
    {!!comments?.length && <label className="repo-work-check"><input type="checkbox" checked={includeComments}
      onChange={(event) => setIncludeComments(event.target.checked)} /> 包含当前页评论</label>}
    {(!files || !!files?.items?.length) && mode === 'pull' && (
      <label className="repo-work-check"><input type="checkbox" checked={includePatch}
        onChange={(event) => setIncludePatch(event.target.checked)} /> 包含当前页 Diff</label>
    )}
  </div>;
}

function PullFiles({ item, useDraft, writable }) {
  const [page, setPage] = useState(1);
  const files = useRepoData('files', { number: item.number, page });
  return <WorkspaceState request={files}>{(data) => (
    <div className="repo-work-stack">
      <DraftButton mode="pull" item={item} files={data} apply={useDraft} />
      {data.items.length ? data.items.map((file, index) => (
        <DiffFile key={file.path} file={file} first={index === 0} item={item} writable={writable} />
      )) : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无文件改动" />}
      <WorkspacePages page={page} next={data.has_next} change={setPage} />
    </div>
  )}</WorkspaceState>;
}

function PullChecks({ number }) {
  const [page, setPage] = useState(1);
  const checks = useRepoData('checks', { number, page });
  return <WorkspaceState request={checks}>{(data) => (
    <div className="repo-work-box">
      <div className="repo-work-box-head"><h3>提交检查 <code>{data.sha.slice(0, 7)}</code></h3>
        <Button size="small" onClick={checks.reload}>刷新检查</Button></div>
      {[...data.checks, ...data.statuses].map((check, index) => (
        <div className="repo-work-row" key={`${check.name}:${index}`}>
          <span>{check.name}</span><Tag color={check.state === 'success' ? 'green' : undefined}>{check.state}</Tag>
        </div>
      ))}
      {!data.checks.length && !data.statuses.length && <span className="repo-work-muted">此提交没有返回检查记录。</span>}
      <WorkspacePages page={page} next={data.has_next} change={setPage} />
    </div>
  )}</WorkspaceState>;
}

function PullReviews({ number }) {
  const [page, setPage] = useState(1);
  const reviews = useRepoData('reviews', { number, page });
  return <WorkspaceState request={reviews}>{(data) => (
    <div className="repo-work-stack">
      <h3>审阅记录</h3><CommentList comments={data.items} />
      <h3>行内评论</h3><CommentList comments={data.inline} />
      <WorkspacePages page={page} next={data.has_next} change={setPage} />
    </div>
  )}</WorkspaceState>;
}

function MergeDialog({ item, close, merged }) {
  const { action, repo } = useRepo();
  const [method, setMethod] = useState('squash');
  const [deleteBranch, setDeleteBranch] = useState(item.head && item.head !== repo.default_branch);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const merge = async () => {
    setBusy(true);
    setError('');
    try {
      const res = await action('merge', {
        number: item.number, sha: item.sha, method, delete_branch: Boolean(deleteBranch),
      });
      merged(res);
    } catch (err) {
      setError(err.message || '合并失败');
    } finally {
      setBusy(false);
    }
  };
  return <Modal open title={`合并 PR #${item.number}`} okText="确认合并" cancelText="取消"
    maskClosable={!busy} closable={!busy} keyboard={!busy} cancelButtonProps={{ disabled: busy }}
    confirmLoading={busy} onCancel={close} onOk={merge}>
    <div className="repo-work-stack">
      <div><strong>{item.title}</strong></div>
      <div>{item.head} → {item.base} · <code>{item.sha?.slice(0, 7)}</code></div>
      <Select aria-label="合并方式" value={method} options={MERGE_METHODS} onChange={setMethod} />
      {item.head && item.head !== repo.default_branch && (
        <Checkbox checked={deleteBranch} onChange={(e) => setDeleteBranch(e.target.checked)}>
          合并后同时删除源分支 <code>{item.head}</code>
        </Checkbox>
      )}
      {error && <Alert type="error" showIcon message={error} />}
    </div>
  </Modal>;
}

function ReviewDialog({ item, initialText, close, reviewed }) {
  const { action, identity } = useRepo();
  const [event, setEvent] = useState('COMMENT');
  const [body, setBody] = useState(initialText);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const submit = async () => {
    setBusy(true);
    setError('');
    try {
      await action('review', { number: item.number, sha: item.sha, event, body });
      reviewed();
    } catch (err) {
      setError(err.message || '审阅提交失败');
    } finally {
      setBusy(false);
    }
  };
  return <Modal open title={`提交 PR #${item.number} 审阅`} okText="发送到 GitHub" cancelText="取消"
    confirmLoading={busy} maskClosable={!busy} closable={!busy} keyboard={!busy} onCancel={close}
    cancelButtonProps={{ disabled: busy }} okButtonProps={{ disabled: event !== 'APPROVE' && !body.trim() }}
    onOk={submit}>
    <div className="repo-work-stack">
      <Select aria-label="审阅结果" value={event} onChange={setEvent}
        options={REVIEW_EVENTS.map((option) => ({
          ...option, disabled: item.author === identity.login && option.value !== 'COMMENT',
        }))} />
      <Input.TextArea aria-label="审阅意见" rows={6} value={body} maxLength={65000}
        onChange={(event) => setBody(event.target.value)} />
      {error && <Alert type="error" showIcon message={error} />}
    </div>
  </Modal>;
}

function DiscussionDetail({ kind, number, go, back }) {
  const { message, modal } = AntApp.useApp();
  const { action, ask, repo } = useRepo();
  const [page, setPage] = useState(1);
  const [tab, setTab] = useState('discussion');
  const [editing, setEditing] = useState(false);
  const [editingPr, setEditingPr] = useState(false);
  const [merging, setMerging] = useState(false);
  const [reviewing, setReviewing] = useState(false);
  const [syncingBranch, setSyncingBranch] = useState(false);
  const [todoId, setTodoId] = useState(null);
  const [todoBusy, setTodoBusy] = useState(false);
  const [comment, setComment] = useState('');
  const detail = useRepoData(kind, { number, page });
  const useDraft = (text) => { setComment(text); setTab('discussion'); };
  const toTodo = async () => {
    setTodoBusy(true);
    try {
      const result = await action('todo', { number });
      setTodoId(result.id);
      message.success('已添加到日迹待办');
    } catch (err) {
      message.error(err.message || '创建待办失败');
    } finally {
      setTodoBusy(false);
    }
  };
  const changeState = (item) => {
    const state = item.state === 'open' ? 'closed' : 'open';
    const label = state === 'open' ? '重新打开' : '关闭';
    const isPr = kind === 'pull';
    modal.confirm({
      title: `${label} ${isPr ? 'PR' : 'Issue'} #${number}`, content: item.title, okText: label, cancelText: '取消',
      onOk: async () => {
        try {
          await action(isPr ? 'pull-update' : 'issue-update', { number, state });
          detail.reload();
        } catch (err) {
          message.error(err.message || '状态修改失败');
          throw err;
        }
      },
    });
  };
  const syncBranch = async () => {
    setSyncingBranch(true);
    try {
      await action('pull-update-branch', { number });
      message.success('已同步目标分支更新');
      detail.reload();
    } catch (err) {
      message.error(err.message || '同步分支失败');
    } finally {
      setSyncingBranch(false);
    }
  };
  const summarizeThread = (item, comments) => {
    ask({
      mode: 'thread_summary',
      title: `AI 总结讨论 #${item.number}`,
      sections: [
        `#${item.number} ${item.title}\n${item.body}`,
        comments.map((c) => `${c.author} (${dateLabel(c.created_at)}): ${c.body}`).join('\n\n'),
      ],
      apply: useDraft,
      applyLabel: '放入评论草稿',
      autoStart: !repo.private,
    });
  };
  return <div className="repo-work-stack">
    <Button type="text" size="small" icon={<ArrowLeftOutlined />} className="repo-work-align-start" onClick={back}>返回列表</Button>
    <WorkspaceState request={detail} skeleton={<RepoDetailSkeleton />}>{({ item, comments, has_next: hasNext, writable }) => (
      <>
        <div className="repo-work-box">
          <div className="repo-work-box-head"><h3>#{item.number} {item.title}</h3><Status item={item} /></div>
          <div className="repo-work-muted">{[item.author, item.updated_at && `更新于 ${dateLabel(item.updated_at)}`].filter(Boolean).join(' · ')}</div>
          <Space wrap className="repo-work-toolbar">
            {item.labels.map((label) => <Tag key={label}>{label}</Tag>)}
            {kind === 'issue' && <>
              <Button size="small" loading={todoBusy} onClick={todoId ? () => go(`#/todo?focus=${todoId}`) : toTodo}>
                {todoId ? '打开待办' : '转待办'}
              </Button>
              {writable && <>
                <Button size="small" onClick={() => setEditing(true)}>编辑 Issue</Button>
                <Button size="small" onClick={() => changeState(item)}>{item.state === 'open' ? '关闭' : '重新打开'}</Button>
              </>}
            </>}
            {kind === 'pull' && <span className="repo-work-muted">{item.head} → {item.base}</span>}
            {kind === 'pull' && writable && !item.merged && (
              <>
                <Button size="small" onClick={() => setEditingPr(true)}>编辑 PR</Button>
                <Button size="small" onClick={() => changeState(item)}>{item.state === 'open' ? '关闭 PR' : '重开 PR'}</Button>
              </>
            )}
            {kind === 'pull' && item.state === 'open' && writable && (
              <Tooltip title="将目标分支的最新提交合并进此 PR 分支">
                <Button size="small" icon={<SyncOutlined />} loading={syncingBranch} onClick={syncBranch}>同步分支</Button>
              </Tooltip>
            )}
            {kind === 'pull' && item.state === 'open' && writable && !item.draft && (
              <>
                <Button size="small" disabled={!item.sha} onClick={() => setReviewing(true)}>提交审阅</Button>
                <Button size="small" type="primary" disabled={!item.sha || item.mergeable === false} onClick={() => setMerging(true)}>合并 PR</Button>
              </>
            )}
          </Space>
          {item.body && <RepoMarkdown text={item.body} />}
        </div>
        {kind === 'pull' && <Segmented aria-label="PR 内容" options={SUBTABS} value={tab} onChange={setTab} />}
        {tab === 'discussion' && <>
          <div className="repo-work-toolbar">
            <DraftButton item={item} comments={comments} mode={kind === 'issue' ? 'issue' : 'pull'} apply={useDraft} />
            {comments.length >= 2 && (
              <Button icon={<RobotOutlined />} onClick={() => summarizeThread(item, comments)}>AI 总结讨论</Button>
            )}
          </div>
          <CommentList comments={comments} editable={writable} onChanged={detail.reload} />
          <WorkspacePages page={page} next={hasNext} change={setPage} />
          {writable && <CommentComposer kind={kind} number={number} value={comment} change={setComment}
            onPosted={detail.reload} />}
          {!writable && comment && <Input.TextArea readOnly value={comment} aria-label="AI 评论草稿" rows={6} />}
        </>}
        {tab === 'files' && <PullFiles item={item} useDraft={useDraft} writable={writable} />}
        {tab === 'checks' && <PullChecks number={number} />}
        {tab === 'reviews' && <PullReviews number={number} />}
        {editing && <IssueEditor item={item} close={() => setEditing(false)} saved={() => {
          setEditing(false); detail.reload(); message.success('Issue 已更新');
        }} />}
        {editingPr && <PullEditor item={item} close={() => setEditingPr(false)} saved={() => {
          setEditingPr(false); detail.reload(); message.success('PR 已更新');
        }} />}
        {merging && <MergeDialog item={item} close={() => setMerging(false)} merged={(res) => {
          setMerging(false); detail.reload();
          message.success(res?.branch_deleted ? 'PR 已合并并删除源分支' : 'PR 已合并');
        }} />}
        {reviewing && <ReviewDialog item={item} initialText={comment} close={() => setReviewing(false)} reviewed={() => {
          setReviewing(false); setComment(''); setTab('reviews'); detail.reload(); message.success('审阅已提交');
        }} />}
      </>
    )}</WorkspaceState>
  </div>;
}

export default function RepoDiscussions({ kind, number, initialNewPrHead = '', onConsumedNewPr, onSelect, go }) {
  const { repo, writable } = useRepo();
  const { message } = AntApp.useApp();
  const [state, setState] = useState('open');
  const [labelFilter, setLabelFilter] = useState('');
  const [milestoneFilter, setMilestoneFilter] = useState('');
  const [assigneeFilter, setAssigneeFilter] = useState('');
  const [searchQ, setSearchQ] = useState('');
  const [page, setPage] = useState(1);
  const [editing, setEditing] = useState(false);
  const [creatingPr, setCreatingPr] = useState(false);
  const [newPrHead, setNewPrHead] = useState('');
  const [taxonomyOpen, setTaxonomyOpen] = useState(false);
  const [todoModalOpen, setTodoModalOpen] = useState(false);
  const issues = kind === 'issues';

  useEffect(() => {
    if (!issues && initialNewPrHead && writable) {
      setNewPrHead(initialNewPrHead);
      setCreatingPr(true);
      onConsumedNewPr?.();
    }
  }, [issues, initialNewPrHead, writable, onConsumedNewPr]);

  const labels = useRepoData('labels', {}, issues && !number && repo.has_issues);
  const milestones = useRepoData('milestones', { state: 'open' }, issues && !number && repo.has_issues);
  const queryParams = { state, page };
  if (issues && labelFilter) queryParams.labels = labelFilter;
  if (issues && milestoneFilter) {
    const matched = (milestones.data?.items || []).find((m) => String(m.number) === milestoneFilter);
    queryParams.milestone = (searchQ.trim() || assigneeFilter.trim()) && matched ? matched.title : milestoneFilter;
  }
  if (assigneeFilter.trim()) queryParams.assignee = assigneeFilter.trim();
  if (searchQ.trim()) queryParams.q = searchQ.trim();
  const list = useRepoData(kind, queryParams, !number && (!issues || repo.has_issues));
  if (number) return <DiscussionDetail key={number} kind={issues ? 'issue' : 'pull'} number={number}
    go={go} back={() => { onSelect(null); list.reload(); }} />;
  if (issues && !repo.has_issues) return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="此仓库未开启 Issues" />;
  return <div className="repo-work-stack">
    <div className="repo-work-view-bar">
      <Space wrap size={8}>
        <Segmented aria-label="筛选状态" options={FILTERS} value={state}
          size="small" onChange={(value) => { setState(value); setPage(1); }} />
        <SearchInput size="small" placeholder="全库搜索…" style={{ width: 165 }}
          value={searchQ} onChange={(e) => { setSearchQ(e.target.value); setPage(1); }} />
        {issues && (
          <>
            <Select size="small" allowClear placeholder="标签" style={{ minWidth: 108 }}
              value={labelFilter || undefined} onChange={(v) => { setLabelFilter(v || ''); setPage(1); }}
              options={(labels.data?.items || []).map((lb) => ({ value: lb, label: lb }))} />
            <Select size="small" allowClear placeholder="里程碑" style={{ minWidth: 112 }}
              value={milestoneFilter || undefined} onChange={(v) => { setMilestoneFilter(v || ''); setPage(1); }}
              options={(milestones.data?.items || []).map((m) => ({ value: String(m.number), label: m.title }))} />
          </>
        )}
        <Input size="small" allowClear placeholder="指派人" style={{ width: 100 }}
          value={assigneeFilter} onChange={(e) => { setAssigneeFilter(e.target.value); setPage(1); }} />
      </Space>
      <Space wrap size={6}>
        {issues && (
          <Button size="small" icon={<TagsOutlined />} onClick={() => setTaxonomyOpen(true)}>标签/里程碑</Button>
        )}
        {issues && writable && (
          <Button size="small" icon={<CheckSquareOutlined />} onClick={() => setTodoModalOpen(true)}>从待办导入</Button>
        )}
        <Button size="small" type="text" icon={<ReloadOutlined />} onClick={list.reload}>刷新</Button>
        {issues && writable && (
          <Button size="small" type="primary" icon={<PlusOutlined />} onClick={() => setEditing(true)}>新建 Issue</Button>
        )}
        {!issues && writable && (
          <Button size="small" type="primary" icon={<PlusOutlined />} onClick={() => { setNewPrHead(''); setCreatingPr(true); }}>新建 PR</Button>
        )}
      </Space>
    </div>
    <WorkspaceState request={list} skeleton={<RepoListSkeleton />}>{(data) => (
      <>
        {data.items.length ? <div className="repo-work-list">
          {data.items.map((item) => <WorkspaceRecord key={item.number} reference={`#${item.number}`} title={item.title}
            meta={[item.author, dateLabel(item.updated_at), ...item.labels.slice(0, 3)].filter(Boolean).join(' · ')}
            status={<Status item={item} />} onClick={() => onSelect(item.number)} />)}
        </div> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="当前页没有符合条件的记录" />}
        <WorkspacePages page={page} next={data.has_next} change={setPage} />
      </>
    )}</WorkspaceState>
    {editing && <IssueEditor close={() => setEditing(false)} saved={(item) => {
      setEditing(false); list.reload(); onSelect(item.number); message.success('Issue 已创建');
    }} />}
    {creatingPr && <PullEditor initialHead={newPrHead} close={() => setCreatingPr(false)} saved={(item) => {
      setCreatingPr(false); list.reload(); onSelect(item.number); message.success(`PR #${item.number} 已创建`);
    }} />}
    <TaxonomyModal open={taxonomyOpen} onClose={() => { setTaxonomyOpen(false); labels.reload(); }} />
    <TodoToIssueModal open={todoModalOpen} onClose={() => setTodoModalOpen(false)}
      onCreated={(item) => { setTodoModalOpen(false); list.reload(); onSelect(item.number); }} />
  </div>;
}
