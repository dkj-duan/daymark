import React, { useState } from 'react';
import { Alert, App as AntApp, Button, Drawer, Empty, Form, Modal, Select, Space, Tag } from 'antd';
import {
  CheckCircleOutlined, CloseCircleOutlined, FileTextOutlined, PlayCircleOutlined,
  ReloadOutlined, RobotOutlined, SyncOutlined, ThunderboltOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { api } from '../../lib/api.js';
import { RepoListSkeleton, WorkspaceState } from './RepoWorkspaceParts.jsx';
import { WORKSPACE_API, useRepo, useRepoData } from './repoWorkspace.js';

function RunTag({ status, conclusion }) {
  if (status !== 'completed') return <Tag color="processing" icon={<SyncOutlined spin />}>{status || '运行中'}</Tag>;
  if (conclusion === 'success') return <Tag color="success" icon={<CheckCircleOutlined />}>成功</Tag>;
  if (conclusion === 'failure') return <Tag color="error" icon={<CloseCircleOutlined />}>失败</Tag>;
  return <Tag>{conclusion || status}</Tag>;
}

function RunDetailDrawer({ run, onClose, onRerun }) {
  const { ask, identity, repo, writable } = useRepo();
  const { message } = AntApp.useApp();
  const jobs = useRepoData('workflow-jobs', { run_id: run?.id }, Boolean(run));
  const [logsMap, setLogsMap] = useState({});
  const [logBusyId, setLogBusyId] = useState(null);

  const loadJobLog = async (jobId) => {
    setLogBusyId(jobId);
    try {
      const q = new URLSearchParams({ ...identity, job_id: jobId }).toString();
      const res = await api('GET', `${WORKSPACE_API}/workflow-job-logs?${q}`);
      setLogsMap((prev) => ({ ...prev, [jobId]: res }));
      return res;
    } catch (e) {
      message.error(e.message || '读取任务日志失败');
      return null;
    } finally {
      setLogBusyId(null);
    }
  };

  const diagnose = async (jobList) => {
    const sections = [
      `工作流：${run.name} · 分支：${run.head_branch} · 事件：${run.event}`,
      `提交：${run.head_sha?.slice(0, 7) || ''} · 结论：${run.conclusion || run.status}`,
    ];
    for (const j of jobList) {
      const badSteps = (j.steps || []).filter((s) => s.conclusion === 'failure').map((s) => `#${s.number} ${s.name}`);
      let logSnippet = '';
      if (j.conclusion === 'failure') {
        const cached = logsMap[j.id] || await loadJobLog(j.id);
        if (cached?.text) logSnippet = `\n日志末尾：\n${cached.text.slice(-6000)}`;
      }
      sections.push(`Job: ${j.name} (${j.conclusion || j.status})${badSteps.length ? `\n失败步骤：${badSteps.join('、')}` : ''}${logSnippet}`);
    }
    ask({
      mode: 'ci_diagnose',
      title: `AI 诊断 Actions #${run.run_number || run.id}`,
      sections,
      autoStart: !repo.private,
    });
  };

  return (
    <Drawer open={Boolean(run)} onClose={onClose} width={600}
      title={run ? `${run.name} #${run.run_number || ''}` : '运行详情'}>
      {run && (
        <WorkspaceState request={jobs} skeleton={<RepoListSkeleton rows={4} />}>{(data) => (
          <div className="repo-work-stack">
            <div className="repo-work-toolbar">
              <RunTag status={run.status} conclusion={run.conclusion} />
              <Tag>{run.head_branch}</Tag>
              {run.html_url && <Button size="small" href={run.html_url} target="_blank" rel="noreferrer">在 GitHub 查看日志</Button>}
              <Button size="small" icon={<RobotOutlined />} onClick={() => diagnose(data.jobs || [])}>
                AI 诊断（含日志）
              </Button>
              {writable && run.conclusion === 'failure' && (
                <Button size="small" type="primary" onClick={() => onRerun(run.id, true)}>重跑失败任务</Button>
              )}
            </div>
            {(data.jobs || []).map((job) => (
              <section className="repo-work-section" key={job.id}>
                <div className="repo-work-section-head">
                  <h3>{job.name}</h3>
                  <Space size={6}>
                    <Button size="small" type="text" icon={<FileTextOutlined />}
                      loading={logBusyId === job.id} onClick={() => loadJobLog(job.id)}>
                      {logsMap[job.id] ? '刷新日志' : '查看日志'}
                    </Button>
                    <RunTag status={job.status} conclusion={job.conclusion} />
                  </Space>
                </div>
                <div className="repo-work-steps">
                  {(job.steps || []).map((step) => (
                    <div className="repo-work-step-row" key={step.number}>
                      <span>{step.number}. {step.name}</span>
                      <RunTag status={step.status} conclusion={step.conclusion} />
                    </div>
                  ))}
                </div>
                {logsMap[job.id]?.text && (
                  <pre className="repo-work-job-log">
                    {logsMap[job.id].truncated ? `…（共 ${logsMap[job.id].lines_total} 行，仅展示最后 200 行）\n` : ''}
                    {logsMap[job.id].text}
                  </pre>
                )}
              </section>
            ))}
          </div>
        )}</WorkspaceState>
      )}
    </Drawer>
  );
}

export default function RepoActions() {
  const { repo, writable, action } = useRepo();
  const { message } = AntApp.useApp();
  const [activeRun, setActiveRun] = useState(null);
  const [dispatchWf, setDispatchWf] = useState(null);
  const [dispatchBusy, setDispatchBusy] = useState(false);
  const [dispatchErr, setDispatchErr] = useState('');
  const [form] = Form.useForm();

  const data = useRepoData('workflows');
  const refs = useRepoData('refs');
  const branches = refs.data?.branches || [repo.default_branch || 'main'].filter(Boolean);

  const rerun = async (runId, failedOnly = false) => {
    try {
      await action('workflow-rerun', { run_id: runId, failed_only: failedOnly });
      message.success(failedOnly ? '已请求重跑失败任务' : '已请求重跑工作流');
      data.reload();
    } catch (e) {
      message.error(e.message || '重跑失败');
    }
  };

  const triggerDispatch = async (values) => {
    if (!dispatchWf) return;
    setDispatchBusy(true);
    setDispatchErr('');
    try {
      await action('workflow-dispatch', { workflow_id: dispatchWf.id, ref: values.ref });
      setDispatchWf(null);
      message.success(`已触发 ${dispatchWf.name}`);
      setTimeout(() => data.reload(), 1200);
    } catch (e) {
      setDispatchErr(e.message || '触发工作流失败');
    } finally {
      setDispatchBusy(false);
    }
  };

  return (
    <div className="repo-work-stack">
      <div className="repo-work-view-bar">
        <span className="repo-work-view-label"><ThunderboltOutlined /> GitHub Actions</span>
        <Button size="small" type="text" icon={<ReloadOutlined />} onClick={data.reload}>刷新</Button>
      </div>

      <WorkspaceState request={data} skeleton={<RepoListSkeleton rows={6} />}>{(res) => (
        <div className="repo-work-stack">
          <section className="repo-work-section">
            <div className="repo-work-section-head">
              <h3>工作流（{res.workflows?.length || 0}）</h3>
              <span className="repo-work-muted">手动触发需要 workflow_dispatch 与相应权限</span>
            </div>
            {res.workflows?.length ? (
              <div className="repo-work-list is-borderless">
                {res.workflows.map((wf) => (
                  <div className="repo-work-link-row is-static" key={wf.id}>
                    <span className="repo-work-record-main">
                      <strong>{wf.name}</strong>
                      <span className="repo-work-record-meta">{wf.path}</span>
                    </span>
                    <span className="repo-work-record-end">
                      <Tag color={wf.state === 'active' ? 'green' : undefined}>{wf.state}</Tag>
                      {writable && (
                        <Button size="small" icon={<PlayCircleOutlined />}
                          onClick={() => {
                            form.setFieldsValue({ ref: repo.default_branch || branches[0] || 'main' });
                            setDispatchErr('');
                            setDispatchWf(wf);
                          }}>
                          运行
                        </Button>
                      )}
                    </span>
                  </div>
                ))}
              </div>
            ) : <div className="repo-work-box"><Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂未配置 Actions 工作流" /></div>}
          </section>

          <section className="repo-work-section">
            <div className="repo-work-section-head">
              <h3>近期运行记录（{res.runs?.length || 0}）</h3>
            </div>
            {res.runs?.length ? (
              <div className="repo-work-list is-borderless">
                {res.runs.map((run) => (
                  <div className="repo-work-link-row" key={run.id} onClick={() => setActiveRun(run)} role="button" tabIndex={0}
                    onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') setActiveRun(run); }}>
                    <span className="repo-work-record-main">
                      <span className="repo-work-record-title">
                        <span className="repo-work-record-ref">#{run.run_number}</span>
                        <strong>{run.display_title}</strong>
                      </span>
                      <span className="repo-work-record-meta">
                        {[run.name, run.head_branch, run.event, run.updated_at ? dayjs(run.updated_at).format('MM-DD HH:mm') : ''].filter(Boolean).join(' · ')}
                      </span>
                    </span>
                    <span className="repo-work-record-end">
                      <RunTag status={run.status} conclusion={run.conclusion} />
                      {writable && run.status === 'completed' && (
                        <Button size="small" type="text" onClick={(e) => { e.stopPropagation(); rerun(run.id, run.conclusion === 'failure'); }}>
                          {run.conclusion === 'failure' ? '重跑失败' : '重跑'}
                        </Button>
                      )}
                    </span>
                  </div>
                ))}
              </div>
            ) : <div className="repo-work-box"><Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无运行记录" /></div>}
          </section>
        </div>
      )}</WorkspaceState>

      <RunDetailDrawer run={activeRun} onClose={() => setActiveRun(null)} onRerun={rerun} />

      <Modal open={Boolean(dispatchWf)} title={`手动触发：${dispatchWf?.name || ''}`}
        okText="立即触发" cancelText="取消" confirmLoading={dispatchBusy}
        onCancel={() => setDispatchWf(null)} onOk={() => form.submit()}>
        {dispatchErr && <Alert type="error" showIcon message={dispatchErr} style={{ marginBottom: 10 }} />}
        <Form form={form} layout="vertical" onFinish={triggerDispatch}>
          <Form.Item name="ref" label="目标分支" rules={[{ required: true, message: '请选择分支' }]}>
            <Select options={branches.map((b) => ({ value: b, label: b }))} />
          </Form.Item>
        </Form>
      </Modal>
    </div>
  );
}
