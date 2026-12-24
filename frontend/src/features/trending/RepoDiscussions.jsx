import React, { useState } from 'react';
import { Alert, App as AntApp, Button, Empty, Form, Input, Modal, Segmented, Select, Space, Tag } from 'antd';
import { ArrowLeftOutlined, PlusOutlined, ReloadOutlined, RobotOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../../lib/api.js';
import { parsePatchLines } from '../git/gitUtils.js';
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

function dateLabel(value) {
  return value ? dayjs(value).format('YYYY-MM-DD HH:mm') : '';
}

function Status({ item }) {
  if (item.merged) return <Tag color="purple">已合并</Tag>;
  if (item.draft) return <Tag>草稿</Tag>;
  return item.state === 'open' ? <Tag color="green">打开</Tag> : <Tag>已关闭</Tag>;
}

function IssueEditor({ item, close, saved }) {
  const { action } = useRepo();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const [form] = Form.useForm();
  const labels = useRepoData('labels');
  const save = async (values) => {
    setBusy(true);
    setError('');
    try {
      const result = await action(item ? 'issue-update' : 'issue-create', {
        ...values, number: item?.number,
        labels: values.labels.map((label) => label.trim()).filter(Boolean),
      });
      saved(result);
    } catch (err) {
      setError(err.message || '保存失败');
    } finally {
      setBusy(false);
    }
  };
  return <Modal open title={item ? `编辑 Issue #${item.number}` : '新建 Issue'} onCancel={close}
    maskClosable={!busy} closable={!busy} keyboard={!busy} confirmLoading={busy}
    cancelButtonProps={{ disabled: busy }} okText={item ? '保存修改' : '创建 Issue'} cancelText="取消"
    onOk={() => form.submit()}>
    {error && <Alert showIcon type="error" message={error} />}
    <Form form={form} layout="vertical" onFinish={save}
      initialValues={{ title: item?.title || '', body: item?.body || '', labels: item?.labels || [] }}>
      <Form.Item name="title" label="标题" rules={[{ required: true, whitespace: true, message: '请输入标题' }]}>
        <Input maxLength={256} />
      </Form.Item>
      <Form.Item name="body" label="正文"><Input.TextArea rows={7} maxLength={65000} /></Form.Item>
      <Form.Item name="labels" label="标签">
        <Select mode="tags" tokenSeparators={[',', '，']} loading={labels.pending} placeholder="选择或输入已有标签名称"
          options={(labels.data?.items || []).map((value) => ({ value }))} />
      </Form.Item>
    </Form>
  </Modal>;
}

function CommentList({ comments }) {
  return comments?.length ? comments.map((comment) => (
    <article className="repo-work-box" key={comment.id}>
      <div className="repo-work-comment-head">
        <strong>{comment.author || 'GitHub 用户'}</strong>
        {comment.state && <Tag>{comment.state}</Tag>}
        <span className="repo-work-muted">{dateLabel(comment.created_at)}</span>
      </div>
      {comment.path && <p><code>{comment.path}{comment.line && `:${comment.line}`}</code></p>}
      {comment.body && <RepoMarkdown text={comment.body} />}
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

function DiffFile({ file, first }) {
  return <details className="gt-diff-file" open={first || undefined}>
    <summary className="gt-diff-file-head">
      <span className="gt-diff-path">{file.path}</span>
      <Tag>{file.status}</Tag><span className="gt-diff-stat">+{file.added} / −{file.deleted}</span>
    </summary>
    <div className="gt-diff-body">
      {file.previous_path && <div className="gt-diff-note">原路径 {file.previous_path}</div>}
      {file.patch ? <div className="gt-diff-code">
        {parsePatchLines(file.patch).map((line, i) => (
          <div key={i} className={`gt-dl gt-dl-${line.kind}`}>
            <span className="gt-dl-no">{line.oldNo}</span><span className="gt-dl-no">{line.newNo}</span>
            <span className="gt-dl-sign">{line.kind === 'add' ? '+' : line.kind === 'del' ? '−' : ''}</span>
            <span className="gt-dl-txt">{line.text}</span>
          </div>
        ))}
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

function PullFiles({ item, useDraft }) {
  const [page, setPage] = useState(1);
  const files = useRepoData('files', { number: item.number, page });
  return <WorkspaceState request={files}>{(data) => (
    <div className="repo-work-stack">
      <DraftButton mode="pull" item={item} files={data} apply={useDraft} />
      {data.items.length ? data.items.map((file, index) => <DiffFile key={file.path} file={file} first={index === 0} />)
        : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无文件改动" />}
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
  const { action } = useRepo();
  const [method, setMethod] = useState('squash');
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const merge = async () => {
    setBusy(true);
    setError('');
    try {
      await action('merge', { number: item.number, sha: item.sha, method });
      merged();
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
  const { action } = useRepo();
  const [page, setPage] = useState(1);
  const [tab, setTab] = useState('discussion');
  const [editing, setEditing] = useState(false);
  const [merging, setMerging] = useState(false);
  const [reviewing, setReviewing] = useState(false);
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
    modal.confirm({
      title: `${label} Issue #${number}`, content: item.title, okText: label, cancelText: '取消',
      onOk: async () => {
        try {
          await action('issue-update', { number, state });
          detail.reload();
        } catch (err) {
          message.error(err.message || 'Issue 状态修改失败');
          throw err;
        }
      },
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
            {kind === 'pull' && item.state === 'open' && writable && !item.draft && (
              <>
                <Button size="small" disabled={!item.sha} onClick={() => setReviewing(true)}>提交审阅</Button>
                <Button size="small" disabled={!item.sha || item.mergeable === false} onClick={() => setMerging(true)}>合并 PR</Button>
              </>
            )}
          </Space>
          {item.body && <RepoMarkdown text={item.body} />}
        </div>
        {kind === 'pull' && <Segmented aria-label="PR 内容" options={SUBTABS} value={tab} onChange={setTab} />}
        {tab === 'discussion' && <>
          <DraftButton item={item} comments={comments} mode={kind === 'issue' ? 'issue' : 'pull'} apply={useDraft} />
          <CommentList comments={comments} />
          <WorkspacePages page={page} next={hasNext} change={setPage} />
          {writable && <CommentComposer kind={kind} number={number} value={comment} change={setComment}
            onPosted={detail.reload} />}
          {!writable && comment && <Input.TextArea readOnly value={comment} aria-label="AI 评论草稿" rows={6} />}
        </>}
        {tab === 'files' && <PullFiles item={item} useDraft={useDraft} />}
        {tab === 'checks' && <PullChecks number={number} />}
        {tab === 'reviews' && <PullReviews number={number} />}
        {editing && <IssueEditor item={item} close={() => setEditing(false)} saved={() => {
          setEditing(false); detail.reload(); message.success('Issue 已更新');
        }} />}
        {merging && <MergeDialog item={item} close={() => setMerging(false)} merged={() => {
          setMerging(false); detail.reload(); message.success('PR 已合并');
        }} />}
        {reviewing && <ReviewDialog item={item} initialText={comment} close={() => setReviewing(false)} reviewed={() => {
          setReviewing(false); setComment(''); setTab('reviews'); detail.reload(); message.success('审阅已提交');
        }} />}
      </>
    )}</WorkspaceState>
  </div>;
}

export default function RepoDiscussions({ kind, number, onSelect, go }) {
  const { repo, writable } = useRepo();
  const { message } = AntApp.useApp();
  const [state, setState] = useState('open');
  const [page, setPage] = useState(1);
  const [editing, setEditing] = useState(false);
  const issues = kind === 'issues';
  const list = useRepoData(kind, { state, page }, !number && (!issues || repo.has_issues));
  if (number) return <DiscussionDetail key={number} kind={issues ? 'issue' : 'pull'} number={number}
    go={go} back={() => { onSelect(null); list.reload(); }} />;
  if (issues && !repo.has_issues) return <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="此仓库未开启 Issues" />;
  return <div className="repo-work-stack">
    <div className="repo-work-view-bar">
      <Segmented aria-label="筛选状态" options={FILTERS} value={state}
        size="small" onChange={(value) => { setState(value); setPage(1); }} />
      <Space wrap>
        <Button size="small" type="text" icon={<ReloadOutlined />} onClick={list.reload}>刷新列表</Button>
        {issues && writable && <Button size="small" type="primary" icon={<PlusOutlined />} onClick={() => setEditing(true)}>新建 Issue</Button>}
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
  </div>;
}
