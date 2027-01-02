import React, { useEffect, useState } from 'react';
import {
  Alert, App, Button, Checkbox, Collapse, Flex, Form, Input, InputNumber, Modal, Progress,
  Radio, Select, Skeleton, Space, Steps, Tag, Typography, theme,
} from 'antd';
import { CopyOutlined, FileTextOutlined, LinkOutlined, PlayCircleOutlined } from '@ant-design/icons';
import AiText from '../../components/AiText.jsx';
import { api } from '../../lib/api.js';
import { writeClipboard } from '../../lib/clipboard.js';

const BASE = '/api/trending/eval';
const MODES = {
  static: '静态深查（零风险）',
  docker: 'Docker 沙箱实跑',
  ssh: 'SSH 测试机实跑',
};
const STAGES = ['拉取仓库结构', '检查构建与依赖清单', '可选沙箱实跑', 'AI 生成评测报告'];
const STATUSES = { queued: '排队中', running: '进行中', done: '已完成', failed: '失败', cancelled: '已取消' };
const VERDICTS = {
  recommend: { label: '推荐试用', color: 'success' },
  cautious: { label: '谨慎评估', color: 'warning' },
  skip: { label: '暂不推荐', color: 'error' },
};

function isActive(run) {
  return run?.status === 'queued' || run?.status === 'running';
}

function upsertRun(runs, run) {
  return [run, ...runs.filter((item) => item.id !== run.id)]
    .sort((a, b) => b.created_at - a.created_at);
}

function EvalSetup({ config, profile, onChange, remember, onRemember }) {
  const { token } = theme.useToken();
  const mode = profile.default_mode;
  const hostOptions = config.ssh_hosts.map((host) => ({ value: String(host.id), label: host.name }));
  const update = (key, value) => onChange({ ...profile, [key]: value });

  return (
    <Form layout="vertical" component="div">
      <Form.Item label="评测方式">
        <Radio.Group value={mode} onChange={(event) => update('default_mode', event.target.value)}>
          <Space direction="vertical" size={token.marginXS}>
            <Radio value="static">{MODES.static}</Radio>
            <Radio value="docker">
              {MODES.docker}
              <Tag color={config.docker_available ? 'success' : 'default'} style={{ marginInlineStart: token.marginXS }}>
                {config.docker_available ? '可用' : '不可用 · 回退静态'}
              </Tag>
            </Radio>
            <Radio value="ssh">{MODES.ssh}</Radio>
          </Space>
        </Radio.Group>
      </Form.Item>
      {mode === 'docker' && (
        <Form.Item label="容器超时（秒）">
          <InputNumber min={10} max={120} precision={0} value={profile.docker_timeout_sec}
            onChange={(value) => update('docker_timeout_sec', value)} />
        </Form.Item>
      )}
      {mode === 'ssh' && (
        <Form.Item label="SSH 测试机">
          <Select options={hostOptions}
            placeholder={hostOptions.length ? '选择已保存的测试机' : '请先在 SSH 主机管理中添加测试机'}
            value={hostOptions.some((host) => host.value === profile.default_ssh_host_id)
              ? profile.default_ssh_host_id : undefined}
            onChange={(value) => update('default_ssh_host_id', value)} />
        </Form.Item>
      )}
      <Form.Item label="关注项">
        <Flex gap={token.marginXS} wrap>
          {config.presets.map((preset) => (
            <Tag.CheckableTag key={preset.key} title={preset.description} role="checkbox" tabIndex={0}
              aria-checked={profile.default_focus.includes(preset.key)}
              checked={profile.default_focus.includes(preset.key)}
              onKeyDown={(event) => {
                if (event.key !== ' ' && event.key !== 'Enter') return;
                event.preventDefault();
                event.currentTarget.click();
              }}
              onChange={(checked) => update('default_focus', checked
                ? [...profile.default_focus, preset.key]
                : profile.default_focus.filter((key) => key !== preset.key))}>
              {preset.label}
            </Tag.CheckableTag>
          ))}
        </Flex>
      </Form.Item>
      <Form.Item label="自定义测试重点">
        <Input.TextArea value={profile.custom_concerns} rows={3} maxLength={3000}
          placeholder="如：重点看能否离线部署、是否支持 SQLite、有没有 REST API"
          onChange={(event) => update('custom_concerns', event.target.value)} />
      </Form.Item>
      <Checkbox checked={remember} onChange={(event) => onRemember(event.target.checked)}>设为默认配置</Checkbox>
    </Form>
  );
}

function EvalRun({ run }) {
  const { token } = theme.useToken();
  const step = STAGES.indexOf(run.stage);
  const verdict = VERDICTS[run.verdict];
  const active = isActive(run);
  const status = run.status === 'failed' ? 'error' : active ? 'active' : 'normal';

  return (
    <Flex vertical gap={token.marginMD}>
      {run.status === 'done' ? (
        <>
          <Space wrap>
            {verdict && <Tag color={verdict.color}>{verdict.label}</Tag>}
            <Tag color="processing">{run.score} / 100</Tag>
            <Typography.Text type="secondary">{MODES[run.mode]}</Typography.Text>
          </Space>
          <div style={{
            background: token.colorFillQuaternary, border: `1px solid ${token.colorBorderSecondary}`,
            borderRadius: token.borderRadiusLG, padding: token.paddingLG, minWidth: 0, overflowWrap: 'anywhere',
          }}>
            <AiText text={run.report_md} />
          </div>
        </>
      ) : (
        <>
          <Typography.Text strong aria-live="polite">{run.stage || STATUSES[run.status]}</Typography.Text>
          <Progress percent={run.progress} status={run.status === 'failed' ? 'exception' : status} />
          {active && (
            <Steps size="small" responsive current={step} status="process"
              items={STAGES.map((title) => ({ title }))} />
          )}
          {run.error && <Alert type="error" showIcon message={run.error} />}
        </>
      )}
      {run.logs && (
        <Collapse size="small" items={[{
          key: 'logs', label: active ? '实时执行日志' : '执行日志',
          children: (
            <pre tabIndex={0} aria-label="执行日志" style={{
              margin: 0, maxHeight: 220, overflow: 'auto', whiteSpace: 'pre-wrap',
              overflowWrap: 'anywhere', fontFamily: token.fontFamilyCode,
            }}>{run.logs}</pre>
          ),
        }]} />
      )}
    </Flex>
  );
}

function EvalDialog({ repo, repoMeta, onClose, onSavedNote }) {
  const { message } = App.useApp();
  const { token } = theme.useToken();
  const [config, setConfig] = useState(null);
  const [profile, setProfile] = useState(null);
  const [remember, setRemember] = useState(false);
  const [runs, setRuns] = useState([]);
  const [run, setRun] = useState(null);
  const [selected, setSelected] = useState('');
  const [loadAttempt, setLoadAttempt] = useState(0);
  const [error, setError] = useState('');
  const [pollError, setPollError] = useState('');
  const [busy, setBusy] = useState('');
  const [cancelling, setCancelling] = useState('');
  const active = isActive(run);
  const runId = run?.id;
  const canStart = config && profile && !selected && (profile.default_mode !== 'ssh'
    || config.ssh_hosts.some((host) => String(host.id) === profile.default_ssh_host_id))
    && (profile.default_mode !== 'docker' || Number.isInteger(profile.docker_timeout_sec));

  useEffect(() => {
    const controller = new AbortController();
    const options = { signal: controller.signal };
    Promise.all([
      api('GET', `${BASE}/config`, undefined, options),
      api('GET', `${BASE}/runs?repo=${encodeURIComponent(repo)}`, undefined, options),
    ]).then(([nextConfig, history]) => {
      setConfig(nextConfig);
      setProfile(nextConfig.defaults);
      setRuns(history.runs);
      setSelected(history.runs.find(isActive)?.id || '');
      setError('');
    }).catch((err) => {
      if (!controller.signal.aborted) setError(err.message);
    });
    return () => controller.abort();
  }, [repo, loadAttempt]);

  useEffect(() => {
    if (!selected) return undefined;
    const controller = new AbortController();
    let timer;
    async function refresh() {
      try {
        const result = await api('GET', `${BASE}/runs/${selected}`, undefined, { signal: controller.signal });
        if (controller.signal.aborted) return;
        setRun(result.run);
        setRuns((history) => upsertRun(history, result.run));
        setPollError('');
        if (isActive(result.run)) timer = window.setTimeout(refresh, 950);
      } catch (err) {
        if (controller.signal.aborted) return;
        setPollError(err.message);
        if (err.status !== 404) timer = window.setTimeout(refresh, 3000);
      }
    }
    refresh();
    return () => {
      controller.abort();
      window.clearTimeout(timer);
    };
  }, [selected]);

  function changeRun(id) {
    setError('');
    setPollError('');
    setRun(null);
    setSelected(id || '');
  }

  async function start() {
    setBusy('start');
    setError('');
    try {
      if (remember) await api('POST', `${BASE}/config`, profile);
      const { run: created } = await api('POST', `${BASE}/start`, {
        repo, mode: profile.default_mode, focus: profile.default_focus,
        custom_concerns: profile.custom_concerns, ssh_host_id: profile.default_ssh_host_id,
        docker_timeout_sec: profile.docker_timeout_sec,
      });
      setRun(created);
      setRuns((history) => upsertRun(history, created));
      setSelected(created.id);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  async function cancel() {
    setCancelling(runId);
    setError('');
    try {
      await api('POST', `${BASE}/runs/${runId}/cancel`);
    } catch (err) {
      setCancelling('');
      setError(err.message);
    }
  }

  async function save(linkTodo = false) {
    setBusy(linkTodo ? 'link' : 'save');
    setError('');
    try {
      const todoId = Number(repoMeta?.todo_id);
      const params = linkTodo ? { link_todo: true } : {};
      if (linkTodo && Number.isSafeInteger(todoId) && todoId > 0) params.todo_id = todoId;
      const result = await api('POST', `${BASE}/runs/${runId}/save-note`, params);
      setRun((current) => current?.id === runId ? { ...current, note_uid: result.note_uid } : current);
      message.success(linkTodo ? '评测报告已关联待办' : '评测报告已存入笔记');
      onSavedNote?.(result.note_uid, result);
    } catch (err) {
      setError(err.message);
    } finally {
      setBusy('');
    }
  }

  async function copy() {
    const copied = await writeClipboard(run.report_md);
    if (copied) message.success('已复制 Markdown 报告');
    else message.error('复制报告失败');
  }

  let actions = null;
  if (active) {
    actions = <Button danger loading={cancelling === runId} onClick={cancel}>
      {cancelling === runId ? '正在取消' : '取消评测'}
    </Button>;
  } else if (run?.status === 'done') {
    actions = (
      <Space wrap>
        <Button icon={<CopyOutlined />} onClick={copy}>复制报告</Button>
        <Button icon={<LinkOutlined />} disabled={!!busy} loading={busy === 'link'}
          onClick={() => save(true)}>关联试用待办</Button>
        <Button type="primary" icon={<FileTextOutlined />} disabled={!!busy} loading={busy === 'save'}
          onClick={() => save()}>{run.note_uid ? '已存入笔记' : '存入笔记'}</Button>
      </Space>
    );
  } else if (!selected && config) {
    actions = <Button type="primary" icon={<PlayCircleOutlined />} disabled={!canStart}
      loading={busy === 'start'} onClick={start}>开始评测</Button>;
  }

  return (
    <Modal open title="项目评测" width={780} onCancel={onClose}
      footer={<Flex justify="space-between" gap={token.marginSM} wrap>
        <Button onClick={onClose}>关闭</Button>{actions}
      </Flex>}>
      <Flex vertical gap={token.marginMD}>
        <Flex justify="space-between" align="center" gap={token.marginSM} wrap>
          <Typography.Text strong style={{ overflowWrap: 'anywhere' }}>{repo}</Typography.Text>
          {!!runs.length && (
            <Select aria-label="评测历史" value={selected} onChange={changeRun} disabled={!!busy}
              style={{ minWidth: 220, maxWidth: '100%' }}
              options={[
                { value: '', label: '新建评测' },
                ...runs.map((item) => ({
                  value: item.id,
                  label: `${new Date(item.created_at).toLocaleString()} · ${STATUSES[item.status]}`,
                })),
              ]} />
          )}
        </Flex>
        {error && <Alert showIcon type="error" message={error} action={!config
          ? <Button size="small" onClick={() => { setError(''); setLoadAttempt((count) => count + 1); }}>重试</Button>
          : undefined} />}
        {pollError && <Alert showIcon type="warning" message={pollError} />}
        {selected && (run ? <EvalRun run={run} /> : !pollError && <Skeleton active />)}
        {!selected && config && <EvalSetup config={config} profile={profile} onChange={setProfile}
          remember={remember} onRemember={setRemember} />}
        {!config && !error && <Skeleton active />}
      </Flex>
    </Modal>
  );
}

export default function RepoEvalModal({ open, repo, repoMeta, onClose, onSavedNote }) {
  if (!open || !repo) return null;
  return <EvalDialog key={repo} repo={repo} repoMeta={repoMeta} onClose={onClose} onSavedNote={onSavedNote} />;
}
