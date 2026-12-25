import React, { useState } from 'react';
import { Alert, App as AntApp, Button, Empty, Form, Input, Modal, Select, Space, Tag } from 'antd';
import {
  BranchesOutlined, DeleteOutlined, HistoryOutlined, PlusOutlined,
  PullRequestOutlined, ReloadOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { parsePatchLines } from '../git/gitUtils.js';
import { RepoListSkeleton, WorkspacePages, WorkspaceState } from './RepoWorkspaceParts.jsx';
import { useRepo, useRepoData } from './repoWorkspace.js';
import '../../styles/git.css';

function CommitDetailModal({ sha, onClose }) {
  const detail = useRepoData('commit', { sha }, Boolean(sha));
  return (
    <Modal open={Boolean(sha)} title={<span>提交详情 <code>{sha?.slice(0, 7)}</code></span>}
      footer={null} width={780} onCancel={onClose}>
      <WorkspaceState request={detail} skeleton={<RepoListSkeleton rows={4} />}>{(data) => (
        <div className="repo-work-stack">
          <div className="repo-work-box">
            <strong>{data.message.split('\n')[0]}</strong>
            {data.message.includes('\n') && (
              <pre className="repo-work-commit-body">{data.message.split('\n').slice(1).join('\n').trim()}</pre>
            )}
            <div className="repo-work-muted" style={{ marginTop: 6 }}>
              {data.author || '未知作者'} · {data.date ? dayjs(data.date).format('YYYY-MM-DD HH:mm') : ''}
              {' · '}变更 {data.files?.length || 0} 个文件（+{data.stats?.additions || 0} / −{data.stats?.deletions || 0}）
            </div>
          </div>
          <div className="repo-work-commit-diff-list">
            {(data.files || []).map((file, idx) => (
              <details className="gt-diff-file" key={file.path} open={idx === 0 || undefined}>
                <summary className="gt-diff-file-head">
                  <span className="gt-diff-path">{file.path}</span>
                  <Tag>{file.status}</Tag>
                  <span className="gt-diff-stat">+{file.added} / −{file.deleted}</span>
                </summary>
                <div className="gt-diff-body">
                  {file.patch ? (
                    <div className="gt-diff-code">
                      {parsePatchLines(file.patch).map((line, i) => (
                        <div key={i} className={`gt-dl gt-dl-${line.kind}`}>
                          <span className="gt-dl-no">{line.oldNo}</span>
                          <span className="gt-dl-no">{line.newNo}</span>
                          <span className="gt-dl-sign">{line.kind === 'add' ? '+' : line.kind === 'del' ? '−' : ''}</span>
                          <span className="gt-dl-txt">{line.text}</span>
                        </div>
                      ))}
                    </div>
                  ) : <div className="gt-diff-note">无文本 Diff</div>}
                </div>
              </details>
            ))}
          </div>
        </div>
      )}</WorkspaceState>
    </Modal>
  );
}

export default function RepoCommits({ onOpenNewPr }) {
  const { repo, writable, action } = useRepo();
  const { message, modal } = AntApp.useApp();
  const [branch, setBranch] = useState(repo.default_branch || 'main');
  const [page, setPage] = useState(1);
  const [activeSha, setActiveSha] = useState('');
  const [newBranchOpen, setNewBranchOpen] = useState(false);
  const [branchBusy, setBranchBusy] = useState(false);
  const [branchErr, setBranchErr] = useState('');
  const [form] = Form.useForm();

  const refs = useRepoData('refs');
  const commits = useRepoData('commits', { ref: branch, page });
  const branchList = refs.data?.branches || [branch].filter(Boolean);

  const createBranch = async (values) => {
    setBranchBusy(true);
    setBranchErr('');
    try {
      await action('branch-create', { branch: values.name.trim(), base: values.base });
      setNewBranchOpen(false);
      refs.reload();
      setBranch(values.name.trim());
      setPage(1);
      message.success(`已创建分支 ${values.name.trim()}`);
    } catch (e) {
      setBranchErr(e.message || '创建分支失败');
    } finally {
      setBranchBusy(false);
    }
  };

  const deleteBranch = () => {
    modal.confirm({
      title: `删除分支 ${branch}？`,
      content: '删除后该分支指针将从 GitHub 移除，请确认无未合并的重要提交。',
      okText: '确认删除',
      okButtonProps: { danger: true },
      cancelText: '取消',
      onOk: async () => {
        try {
          await action('branch-delete', { branch });
          message.success(`已删除分支 ${branch}`);
          setBranch(repo.default_branch || branchList[0] || 'main');
          refs.reload();
        } catch (e) {
          message.error(e.message || '删除分支失败');
          throw e;
        }
      },
    });
  };

  return (
    <div className="repo-work-stack">
      <div className="repo-work-view-bar">
        <div className="repo-work-toolbar">
          <Select
            size="small"
            value={branch}
            onChange={(b) => { setBranch(b); setPage(1); }}
            style={{ minWidth: 145 }}
            suffixIcon={<BranchesOutlined />}
            options={branchList.map((b) => ({ value: b, label: b }))}
            aria-label="切换分支"
          />
          {writable && (
            <Button size="small" icon={<PlusOutlined />}
              onClick={() => { form.setFieldsValue({ name: '', base: branch }); setBranchErr(''); setNewBranchOpen(true); }}>
              新建分支
            </Button>
          )}
          {writable && branch !== repo.default_branch && (
            <>
              <Button size="small" type="primary" ghost icon={<PullRequestOutlined />}
                onClick={() => onOpenNewPr?.(branch)}>
                发起 PR
              </Button>
              <Button size="small" danger type="text" icon={<DeleteOutlined />} onClick={deleteBranch}>
                删除分支
              </Button>
            </>
          )}
        </div>
        <Button size="small" type="text" icon={<ReloadOutlined />} onClick={() => { refs.reload(); commits.reload(); }}>
          刷新
        </Button>
      </div>

      <WorkspaceState request={commits} skeleton={<RepoListSkeleton rows={7} />}>{(data) => (
        <>
          {data.items?.length ? (
            <section className="repo-work-section">
              <div className="repo-work-section-head">
                <h3><HistoryOutlined />提交历史 · {branch}</h3>
                <span className="repo-work-muted">点击任意提交查看 Diff</span>
              </div>
              <div className="repo-work-list is-borderless">
                {data.items.map((c) => {
                  const subject = c.message.split('\n')[0];
                  return (
                    <button type="button" key={c.sha} className="repo-work-link-row"
                      onClick={() => setActiveSha(c.sha)}>
                      <span className="repo-work-record-main">
                        <span className="repo-work-record-title">
                          <strong>{subject}</strong>
                        </span>
                        <span className="repo-work-record-meta">
                          {[c.author, c.date ? dayjs(c.date).format('YYYY-MM-DD HH:mm') : ''].filter(Boolean).join(' · ')}
                        </span>
                      </span>
                      <span className="repo-work-record-end">
                        <code className="repo-work-commit-sha">{c.sha.slice(0, 7)}</code>
                      </span>
                    </button>
                  );
                })}
              </div>
            </section>
          ) : (
            <div className="repo-work-box"><Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无提交记录" /></div>
          )}
          <WorkspacePages page={page} next={data.has_next} change={setPage} />
        </>
      )}</WorkspaceState>

      <CommitDetailModal sha={activeSha} onClose={() => setActiveSha('')} />

      <Modal open={newBranchOpen} title="新建分支" okText="创建" cancelText="取消"
        confirmLoading={branchBusy} onCancel={() => setNewBranchOpen(false)} onOk={() => form.submit()}>
        {branchErr && <Alert type="error" showIcon message={branchErr} style={{ marginBottom: 10 }} />}
        <Form form={form} layout="vertical" onFinish={createBranch}>
          <Form.Item name="base" label="基于分支">
            <Select options={branchList.map((b) => ({ value: b, label: b }))} />
          </Form.Item>
          <Form.Item name="name" label="新分支名"
            rules={[{ required: true, whitespace: true, message: '请输入分支名，如 feat/new-ui' }]}>
            <Input placeholder="feat/new-ui" maxLength={120} />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  );
}
