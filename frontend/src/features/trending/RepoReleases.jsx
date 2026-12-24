import React, { useEffect, useState } from 'react';
import { Alert, App as AntApp, AutoComplete, Button, Checkbox, Empty, Form, Input, Space, Tag } from 'antd';
import { ArrowLeftOutlined, DiffOutlined, PlusOutlined, ReloadOutlined, RobotOutlined, TagOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import { RepoDetailSkeleton, RepoListSkeleton, RepoMarkdown, WorkspacePages, WorkspaceRecord, WorkspaceState } from './RepoWorkspaceParts.jsx';
import { useRepo, useRepoData } from './repoWorkspace.js';

function ReleaseState({ release }) {
  if (release.draft) return <Tag color="orange">草稿</Tag>;
  return release.prerelease ? <Tag color="blue">预发布</Tag> : <Tag color="green">已发布</Tag>;
}

function CompareCommits({ initialBase, initialHead, apply }) {
  const { ask, repo } = useRepo();
  const [base, setBase] = useState(initialBase);
  const [head, setHead] = useState(initialHead);
  const [comparison, setComparison] = useState(null);
  const refs = useRepoData('refs');
  const compare = useRepoData('compare', comparison || {}, Boolean(comparison));
  const matches = comparison?.base === base.trim() && comparison?.head === head.trim();
  const options = [...new Set([...(refs.data?.tags || []), ...(refs.data?.branches || [])])]
    .map((value) => ({ value }));
  const startCompare = () => {
    if (matches) compare.reload();
    else setComparison({ base: base.trim(), head: head.trim() });
  };
  const writeNotes = (data) => ask({
    mode: 'release', title: 'AI 起草发布说明', apply, applyLabel: '填入发布说明',
    sections: [
      `比较范围 ${data.base} → ${data.head}，GitHub 共返回 ${data.total} 个提交，本次读取 ${data.commits.length} 条。`,
      data.commits.map((c) => `${c.sha} ${c.message}`).join('\n\n'),
    ],
    note: data.total > data.commits.length ? '此次比较只显示前 100 条提交。可缩小范围再生成。' : undefined,
    autoStart: !repo.private,
  });
  return <section className="repo-work-box repo-work-stack">
    <div className="repo-work-box-head"><h3>比较提交</h3></div>
    <div className="repo-work-toolbar">
      <AutoComplete aria-label="比较起点" placeholder="起点标签、分支或提交" value={base}
        options={options} onChange={setBase} filterOption className="repo-work-ref-input" />
      <span aria-hidden="true">→</span>
      <AutoComplete aria-label="比较终点" placeholder="终点标签、分支或提交" value={head}
        options={options} onChange={setHead} filterOption className="repo-work-ref-input" />
      <Button icon={<DiffOutlined />} disabled={!base.trim() || !head.trim() || base.trim() === head.trim()}
        loading={compare.pending} onClick={startCompare}>比较</Button>
    </div>
    {matches && <WorkspaceState request={compare}>{(data) => (
      <div className="repo-work-stack">
        <div className="repo-work-toolbar">
          <span>{data.commits.length} / {data.total} 条提交</span>
          <Button icon={<RobotOutlined />} disabled={!data.commits.length} onClick={() => writeNotes(data)}>AI 生成发布说明</Button>
        </div>
        {data.commits.length ? <details>
          <summary>查看本次比较的提交</summary>
          <div className="repo-work-commit-preview">
            {data.commits.map((commit) => <div className="repo-work-row" key={commit.sha}>
              <span>{commit.message.split('\n')[0]}</span><code>{commit.sha.slice(0, 7)}</code>
            </div>)}
          </div>
        </details> : <span className="repo-work-muted">这个范围没有可用提交，请检查比较方向。</span>}
      </div>
    )}</WorkspaceState>}
  </section>;
}

function ReleaseEditor({ release, baseTag, initialBody, cancel, saved }) {
  const { repo, action } = useRepo();
  const [form] = Form.useForm();
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState('');
  const save = async (values) => {
    if (busy) return;
    setBusy(true);
    setError('');
    try {
      saved(await action('release-save', { ...values, number: release?.id, revision: release?.revision }));
    } catch (err) {
      setError(err.message || '草稿保存失败');
    } finally {
      setBusy(false);
    }
  };
  return <div className="repo-work-stack">
    <Button type="text" size="small" icon={<ArrowLeftOutlined />} className="repo-work-align-start"
      disabled={busy} onClick={cancel}>返回发布列表</Button>
    <CompareCommits initialBase={baseTag || ''} initialHead={release?.target || repo.default_branch || ''}
      apply={(text) => form.setFieldValue('body', text)} />
    <section className="repo-work-box">
      <h3>{release ? '编辑发布草稿' : '新建发布草稿'}</h3>
      {error && <Alert showIcon type="error" message={error} />}
      <Form form={form} layout="vertical" onFinish={save} disabled={busy}
        initialValues={{ tag: release?.tag || '', target: release?.target || repo.default_branch || '',
          title: release?.name || '', body: release?.body || initialBody || '', prerelease: release?.prerelease || false }}>
        <div className="repo-work-form-grid">
          <Form.Item label="版本标签" name="tag" rules={[{ required: true, whitespace: true, message: '请输入版本标签' }]}>
            <Input placeholder="例如 v2.5.0" maxLength={255} />
          </Form.Item>
          <Form.Item label="目标分支或提交" name="target" rules={[{ required: true, whitespace: true, message: '请输入目标分支或提交' }]}>
            <Input maxLength={255} />
          </Form.Item>
        </div>
        <Form.Item label="发布标题" name="title" rules={[{ required: true, whitespace: true, message: '请输入发布标题' }]}>
          <Input maxLength={256} />
        </Form.Item>
        <Form.Item label="发布说明" name="body"><Input.TextArea rows={9} maxLength={65000} /></Form.Item>
        <Form.Item name="prerelease" valuePropName="checked"><Checkbox>标记为预发布</Checkbox></Form.Item>
        <Button type="primary" htmlType="submit" loading={busy}>保存 GitHub 草稿</Button>
      </Form>
    </section>
  </div>;
}

function ReleaseDetail({ number, back, edit, invalidate }) {
  const { action, writable } = useRepo();
  const { message, modal } = AntApp.useApp();
  const release = useRepoData('release', { number });
  const publish = (data) => modal.confirm({
    title: `发布 ${data.tag}`,
    content: `将 ${data.name} 发布到 GitHub。目标 ${data.target || '默认分支'}${data.prerelease ? '，标记为预发布' : ''}。`,
    okText: '确认发布', cancelText: '取消',
    onOk: async () => {
      try {
        await action('release-publish', { number: data.id, revision: data.revision });
        invalidate();
        release.reload();
        message.success('版本已在 GitHub 发布');
      } catch (err) {
        message.error(err.message || '发布失败');
        throw err;
      }
    },
  });
  return <div className="repo-work-stack">
    <Button type="text" size="small" icon={<ArrowLeftOutlined />} className="repo-work-align-start" onClick={back}>返回发布列表</Button>
    <WorkspaceState request={release} skeleton={<RepoDetailSkeleton />}>{(data) => (
      <div className="repo-work-box">
        <div className="repo-work-box-head"><h3>{data.name}</h3><ReleaseState release={data} /></div>
        <Space wrap><Tag>{data.tag}</Tag><span className="repo-work-muted">{data.target}</span>
          {data.published_at && <span className="repo-work-muted">{dayjs(data.published_at).format('YYYY-MM-DD')}</span>}
        </Space>
        {data.body ? <RepoMarkdown text={data.body} /> : <p className="repo-work-muted">暂无发布说明</p>}
        {writable && data.draft && <Space wrap>
          <Button onClick={() => edit(data)}>编辑草稿</Button>
          <Button type="primary" onClick={() => publish(data)}>发布到 GitHub</Button>
        </Space>}
      </div>
    )}</WorkspaceState>
  </div>;
}

export default function RepoReleases({ initialDraftBody = '', onConsumedDraft }) {
  const { writable } = useRepo();
  const { message } = AntApp.useApp();
  const [page, setPage] = useState(1);
  const [active, setActive] = useState(null);
  const [editing, setEditing] = useState(null);
  const list = useRepoData('releases', { page });
  const baseTag = list.data?.items.find((item) => !item.draft && !item.prerelease)?.tag;

  useEffect(() => {
    if (initialDraftBody && writable) {
      setEditing({ body: initialDraftBody });
      onConsumedDraft?.();
    }
  }, [initialDraftBody, writable, onConsumedDraft]);

  if (editing) return <ReleaseEditor key={editing.id || 'new'} release={editing.id ? editing : null}
    baseTag={baseTag} initialBody={editing.body || ''}
    cancel={() => { setEditing(null); setActive(null); }}
    saved={(item) => {
      setEditing(null); setActive(item.id); list.reload(); message.success('已保存为 GitHub 发布草稿');
    }} />;
  if (active) return <ReleaseDetail key={active} number={active} back={() => setActive(null)}
    edit={setEditing} invalidate={list.reload} />;
  return <div className="repo-work-stack">
    <div className="repo-work-view-bar">
      <span className="repo-work-view-label"><TagOutlined /> 发布记录</span>
      <Space wrap>
        <Button size="small" type="text" icon={<ReloadOutlined />} onClick={list.reload}>刷新发布</Button>
        {writable && <Button size="small" type="primary" icon={<PlusOutlined />} onClick={() => setEditing({})}>新建发布草稿</Button>}
      </Space>
    </div>
    <WorkspaceState request={list} skeleton={<RepoListSkeleton />}>{(data) => (
      <>
        {data.items.length ? <div className="repo-work-list">
          {data.items.map((release) => <WorkspaceRecord key={release.id} title={release.name}
            reference={release.tag !== release.name ? release.tag : undefined}
            meta={release.published_at ? dayjs(release.published_at).format('YYYY-MM-DD') : release.target}
            status={<ReleaseState release={release} />} onClick={() => setActive(release.id)} />)}
        </div> : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="此仓库还没有发布记录" />}
        <WorkspacePages page={page} next={data.has_next} change={setPage} />
      </>
    )}</WorkspaceState>
  </div>;
}
