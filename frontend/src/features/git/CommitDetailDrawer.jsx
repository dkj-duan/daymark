import React, { useEffect, useMemo, useState } from 'react';
import { App as AntApp, Button, Drawer, Empty, Skeleton, Space, Tooltip } from 'antd';
import {
  BranchesOutlined, CheckSquareOutlined, CopyOutlined, DownOutlined,
  FileTextOutlined, FolderOpenOutlined, GithubOutlined, RightOutlined,
  WarningOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../../lib/api.js';
import { commitTone, parsePatchLines } from './gitUtils.js';

function DiffFileBlock({ file, defaultOpen }) {
  const [open, setOpen] = useState(defaultOpen);
  const lines = useMemo(() => (open ? parsePatchLines(file.patch) : []), [open, file.patch]);

  return (
    <div className={`gt-diff-file${open ? ' open' : ''}`} id={`diff-f-${encodeURIComponent(file.path)}`}>
      <button
        type="button"
        className="gt-diff-file-head"
        onClick={() => setOpen((v) => !v)}
        aria-expanded={open}
      >
        <span className="gt-diff-caret">{open ? <DownOutlined /> : <RightOutlined />}</span>
        <span className="gt-diff-path" title={file.path}>{file.path}</span>
        {file.binary ? (
          <span className="gt-diff-bin">Binary</span>
        ) : (
          <span className="gt-diff-stat">
            {file.added > 0 && <em className="add">+{file.added}</em>}
            {file.deleted > 0 && <em className="del">-{file.deleted}</em>}
          </span>
        )}
      </button>

      {open && (
        <div className="gt-diff-body">
          {file.binary ? (
            <div className="gt-diff-note">二进制文件变动，跳过文本 Diff 渲染。</div>
          ) : lines.length === 0 ? (
            <div className="gt-diff-note">仅文件权限/空文件变更，或该文件超出体积截断上限。</div>
          ) : (
            <div className="gt-diff-code">
              {lines.map((ln, idx) => (
                <div key={idx} className={`gt-dl gt-dl-${ln.kind}`}>
                  <span className="gt-dl-no">{ln.oldNo}</span>
                  <span className="gt-dl-no">{ln.newNo}</span>
                  <span className="gt-dl-sign">
                    {ln.kind === 'add' ? '+' : ln.kind === 'del' ? '-' : ''}
                  </span>
                  <span className="gt-dl-txt">{ln.text}</span>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}

export default function CommitDetailDrawer({
  commit,
  onClose,
  onCreateTodo,
  onSaveNote,
}) {
  const { message } = AntApp.useApp();
  const [loading, setLoading] = useState(false);
  const [detail, setDetail] = useState(null);

  useEffect(() => {
    if (!commit) {
      setDetail(null);
      return undefined;
    }
    let cancelled = false;
    setLoading(true);
    setDetail(null);
    const qs = commit.id
      ? `entry_id=${encodeURIComponent(commit.id)}`
      : `project_id=${encodeURIComponent(commit.project_id || '')}&ref=${encodeURIComponent(commit.ref || '')}`;
    api('GET', `/api/git/commit?${qs}`)
      .then((d) => { if (!cancelled) setDetail(d); })
      .catch((e) => { if (!cancelled) setDetail({ ok: false, error: e.message }); })
      .finally(() => { if (!cancelled) setLoading(false); });
    return () => { cancelled = true; };
  }, [commit]);

  const copyText = async (text, label) => {
    try {
      await navigator.clipboard.writeText(text);
      message.success(`已复制${label}`);
    } catch {
      message.warning('复制失败，请手动选择');
    }
  };

  const openDir = async () => {
    const pid = detail?.project_id || commit?.project_id;
    if (!pid) return;
    try {
      const r = await api('POST', '/api/git/open', { project_id: pid, target: 'explorer' });
      message.success(r.message || '已打开目录');
    } catch (e) { message.error(e.message); }
  };

  const subject = detail?.subject || commit?.content || '';
  const body = detail?.body || '';
  const fullSha = detail?.ref || commit?.ref || '';
  const shortSha = detail?.short_ref || fullSha.slice(0, 7);
  const tone = commitTone(subject);
  const files = detail?.files || [];
  const fullDiff = files.map((f) => f.patch).filter(Boolean).join('\n\n');
  const timeText = detail?.committed_at
    ? dayjs(detail.committed_at).format('YYYY-MM-DD HH:mm:ss')
    : (commit?.committed_at ? dayjs(commit.committed_at).format('YYYY-MM-DD HH:mm') : commit?.day || '');

  return (
    <Drawer
      open={!!commit}
      onClose={onClose}
      width="min(760px, 92vw)"
      className="gt-detail-drawer"
      title={
        <div className="gt-drawer-title">
          <span className={`commit-dot commit-dot-${tone}`} />
          <span>提交详情</span>
          {shortSha && (
            <Tooltip title="点击复制完整 SHA">
              <code
                className="c-hash-pill"
                role="button"
                tabIndex={0}
                onClick={() => copyText(fullSha, `完整 SHA ${shortSha}`)}
                onKeyDown={(e) => { if (e.key === 'Enter') copyText(fullSha, `完整 SHA ${shortSha}`); }}
              >
                {shortSha}
              </code>
            </Tooltip>
          )}
        </div>
      }
      extra={
        <Space size={6}>
          <Tooltip title="复制完整提交信息">
            <Button
              size="small"
              icon={<CopyOutlined />}
              onClick={() => copyText(body ? `${subject}\n\n${body}` : subject, '提交说明')}
            >
              复制说明
            </Button>
          </Tooltip>
          {fullDiff && (
            <Tooltip title="复制全部文本 Diff">
              <Button size="small" onClick={() => copyText(fullDiff, 'Diff 内容')}>
                复制 Diff
              </Button>
            </Tooltip>
          )}
        </Space>
      }
    >
      {commit && (
        <div className="gt-drawer-content">
          <div className="gt-drawer-hero">
            <h3 className="gt-drawer-subject">{subject}</h3>
            {body && <pre className="gt-drawer-body">{body}</pre>}

            <div className="gt-drawer-meta">
              <span className="commit-repo">
                <GithubOutlined /> {detail?.project_name || commit.project_name || '已删除项目'}
              </span>
              {(detail?.author || commit.author) && (
                <span className="commit-author">
                  ↑ {detail?.author || commit.author}
                  {detail?.email ? ` (${detail.email})` : ''}
                </span>
              )}
              {timeText && <span className="gt-drawer-time">{timeText}</span>}
              {detail?.refs?.length > 0 && (
                <div className="gt-drawer-refs">
                  {detail.refs.slice(0, 4).map((r) => (
                    <span key={r} className="gt-branch-pill"><BranchesOutlined /> {r}</span>
                  ))}
                </div>
              )}
            </div>

            <div className="gt-drawer-actions">
              {onCreateTodo && <Button
                size="small"
                icon={<CheckSquareOutlined />}
                onClick={() => onCreateTodo(commit, detail)}
              >
                转为待办
              </Button>}
              {onSaveNote && <Button
                size="small"
                icon={<FileTextOutlined />}
                onClick={() => onSaveNote(commit, detail)}
              >
                存入笔记
              </Button>}
              {(detail?.project_id || commit.project_id) && !detail?.missing && (
                <Button size="small" icon={<FolderOpenOutlined />} onClick={openDir}>
                  打开仓库目录
                </Button>
              )}
            </div>
          </div>

          {loading ? (
            <div className="gt-drawer-skel">
              <Skeleton active paragraph={{ rows: 5 }} />
            </div>
          ) : !detail?.ok ? (
            <div className="gt-drawer-warn">
              <WarningOutlined />
              <span>{detail?.error || '无法读取本地 Diff'}</span>
            </div>
          ) : (
            <>
              <div className="gt-diff-overview">
                <span>
                  改动 <b>{detail.stats?.files ?? files.length}</b> 个文件
                </span>
                <span className="add">+{detail.stats?.added ?? 0}</span>
                <span className="del">-{detail.stats?.deleted ?? 0}</span>
                {detail.is_merge && <span className="gt-merge-badge">Merge</span>}
                {detail.truncated && <span className="gt-trunc-badge">超大 Diff 已截断展示</span>}
              </div>

              {files.length > 0 && (
                <div className="gt-diff-jump">
                  {files.map((f) => (
                    <button
                      key={f.path}
                      type="button"
                      className="gt-diff-chip"
                      onClick={() => {
                        const el = document.getElementById(`diff-f-${encodeURIComponent(f.path)}`);
                        el?.scrollIntoView({ behavior: 'smooth', block: 'start' });
                      }}
                    >
                      <span className="name">{f.path.split('/').pop()}</span>
                      {!f.binary && (
                        <span className="nums">
                          {f.added > 0 && <em className="add">+{f.added}</em>}
                          {f.deleted > 0 && <em className="del">-{f.deleted}</em>}
                        </span>
                      )}
                    </button>
                  ))}
                </div>
              )}

              {files.length === 0 ? (
                <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="该提交没有文件改动记录" />
              ) : (
                <div className="gt-diff-list">
                  {files.map((f, idx) => (
                    <DiffFileBlock
                      key={f.path}
                      file={f}
                      defaultOpen={files.length <= 6 || idx < 3}
                    />
                  ))}
                </div>
              )}
            </>
          )}
        </div>
      )}
    </Drawer>
  );
}
