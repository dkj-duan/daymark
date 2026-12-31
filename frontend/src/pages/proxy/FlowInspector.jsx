import React, { useEffect, useMemo, useRef, useState } from 'react';
import { Button, Dropdown, Input, Segmented, Select, Space, Spin, Tag, Tooltip, message } from 'antd';
import {
  BugOutlined, CodeOutlined, CopyOutlined, DeleteOutlined, DiffOutlined, DownOutlined,
  EditOutlined, FileTextOutlined, GlobalOutlined, InboxOutlined, LinkOutlined,
  ReloadOutlined, RobotOutlined, SafetyCertificateOutlined,
  SettingOutlined, StopOutlined, SwapOutlined, ThunderboltOutlined,
} from '@ant-design/icons';
import { api } from '../../lib/api.js';
import { AiText } from '../../components/AiText.jsx';
import {
  TAG_META, base64ToHexDump, fmtBytes, fmtClock, fmtDuration,
  methodTone, statusTone, textToHexDump, tryPrettyJson,
} from './utils.js';

const AI_MODES = [
  { key: 'diagnose', label: '全面诊断' },
  { key: 'error', label: '报错排查' },
  { key: 'security', label: '安全审查' },
  { key: 'doc', label: '接口文档' },
  { key: 'perf', label: '性能优化' },
];

const EMPTY_AI_STATE = {
  loading: false,
  text: '',
  reasoning: '',
  error: '',
  elapsedSec: 0,
  model: '',
  connectionName: '',
  stopped: false,
  done: false,
  jobId: '',
  thinkOpen: false,
};

function KvTable({ rows, filter }) {
  const q = (filter || '').trim().toLowerCase();
  const list = useMemo(() => {
    if (!q) return rows || [];
    return (rows || []).filter(([k, v]) =>
      String(k || '').toLowerCase().includes(q) || String(v || '').toLowerCase().includes(q));
  }, [rows, q]);
  if (!list.length) {
    return <div style={{ color: 'var(--text3)', fontSize: 12, padding: '12px 0' }}>暂无数据</div>;
  }
  return (
    <table className="px-kv-table">
      <tbody>
        {list.map(([k, v], i) => (
          <tr key={`${k}-${i}`}>
            <th>{k}</th>
            <td>{v}</td>
          </tr>
        ))}
      </tbody>
    </table>
  );
}

function BodyViewer({ part, contentType, onSendJson }) {
  const [viewMode, setViewMode] = useState('pretty');
  const [search, setSearch] = useState('');

  const text = part?.body_text || '';
  const b64 = part?.body_base64 || '';
  const isImg = !!part?.is_image;
  const isBin = !!part?.is_binary;
  const jsonInfo = useMemo(() => tryPrettyJson(text), [text]);

  const displayText = useMemo(() => {
    if (viewMode === 'hex') {
      return isBin ? base64ToHexDump(b64) : textToHexDump(text);
    }
    if (viewMode === 'raw') return text || (isBin ? '(二进制数据，请切换 Hex 视图查看)' : '');
    return jsonInfo.ok ? jsonInfo.formatted : text;
  }, [viewMode, isBin, b64, text, jsonInfo]);

  const filteredText = useMemo(() => {
    const q = search.trim().toLowerCase();
    if (!q || !displayText) return displayText;
    const matched = displayText.split('\n').filter((line) => line.toLowerCase().includes(q));
    return matched.length ? matched.join('\n') : '(未匹配到包含该关键词的行)';
  }, [displayText, search]);

  const copyBody = async () => {
    const out = jsonInfo.ok && viewMode === 'pretty' ? jsonInfo.formatted : text;
    if (!out) return;
    try {
      await navigator.clipboard.writeText(out);
      message.success('已复制内容');
    } catch {
      message.error('复制失败');
    }
  };

  if (!text && !b64) {
    return <div style={{ color: 'var(--text3)', fontSize: 12, padding: '12px 0' }}>无消息体内容</div>;
  }

  return (
    <div>
      <div className="px-subbar">
        <Segmented
          size="small"
          value={viewMode}
          onChange={setViewMode}
          options={[
            { value: 'pretty', label: jsonInfo.ok ? 'JSON 格式化' : (isImg ? '预览' : '文本') },
            { value: 'raw', label: '原始' },
            { value: 'hex', label: 'Hex' },
          ]}
        />
        <Space size={6}>
          {!isImg && (
            <Input
              size="small"
              allowClear
              placeholder="筛行..."
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              style={{ width: 140 }}
            />
          )}
          {jsonInfo.ok && onSendJson && (
            <Button size="small" icon={<CodeOutlined />} onClick={() => onSendJson(jsonInfo.formatted)}>
              送到 JSON 工具
            </Button>
          )}
          {!isBin && (
            <Button size="small" icon={<CopyOutlined />} onClick={copyBody}>复制</Button>
          )}
        </Space>
      </div>
      {part?.truncated && (
        <div style={{ fontSize: 11, color: '#d97706', marginBottom: 6 }}>
          内容超过 2MB，仅保留前 2MB 预览以控制内存占用。
        </div>
      )}
      {isImg && viewMode === 'pretty' && b64 ? (
        <div className="px-img-preview">
          <img src={`data:${(contentType || 'image/png').split(';')[0]};base64,${b64}`} alt="response" />
          <div style={{ fontSize: 12, color: 'var(--text3)' }}>{contentType}</div>
        </div>
      ) : (
        <pre className="px-code-box">{filteredText}</pre>
      )}
    </div>
  );
}

export default function FlowInspector({
  flow,
  loading,
  aiMeta,
  proxyStatus,
  onReplay,
  onEditCompose,
  onCreateMock,
  onCreateBreakpoint,
  onCreateMapRemote,
  onBypassHost,
  onAllowHost,
  onSwitchAllowlist,
  onOpenConfig,
  onSelectCompare,
  compareAId,
  go,
}) {
  const [tab, setTab] = useState('response');
  const [reqSub, setReqSub] = useState('headers');
  const [resSub, setResSub] = useState('body');
  const [hdrFilter, setHdrFilter] = useState('');
  const [rawCode, setRawCode] = useState('');

  // AI 诊断状态（按 flow.id 缓存，流式轮询，切换请求不串结果）
  const [aiMode, setAiMode] = useState('diagnose');
  const [aiQuestion, setAiQuestion] = useState('');
  const [aiConnId, setAiConnId] = useState('');
  const [aiThink, setAiThink] = useState('auto'); // auto | on | off
  const [aiState, setAiState] = useState(EMPTY_AI_STATE);

  const aiCacheRef = useRef(new Map());
  const pollTimerRef = useRef(null);
  const tickTimerRef = useRef(null);
  const activeFlowIdRef = useRef(null);
  const activeJobRef = useRef({ jobId: '', flowId: '', startedAt: 0 });
  const aiOutRef = useRef(null);

  activeFlowIdRef.current = flow?.id || null;

  const stopAiTimers = () => {
    if (pollTimerRef.current) {
      clearInterval(pollTimerRef.current);
      pollTimerRef.current = null;
    }
    if (tickTimerRef.current) {
      clearInterval(tickTimerRef.current);
      tickTimerRef.current = null;
    }
  };

  useEffect(() => () => stopAiTimers(), []);

  useEffect(() => {
    if (!aiConnId && aiMeta?.default_id) {
      setAiConnId(aiMeta.default_id);
    }
  }, [aiMeta?.default_id, aiConnId]);

  useEffect(() => {
    setRawCode('');
    const fid = flow?.id;
    const isErr = flow && (flow.state === 'error' || Number(flow.status_code || 0) >= 400);
    setAiMode(isErr ? 'error' : 'diagnose');
    if (fid && aiCacheRef.current.has(fid)) {
      setAiState(aiCacheRef.current.get(fid));
    } else {
      setAiState(EMPTY_AI_STATE);
    }
    if (flow?.category === 'ws' && (flow?.ws_messages?.length || 0) > 0) {
      setTab('ws');
    } else if (tab === 'ws' && flow?.category !== 'ws') {
      setTab('response');
    }
  }, [flow?.id]);

  // 更新指定 flow 的 AI 状态（同步写缓存，仅当仍停留在当前 flow 时刷 UI）
  const updateFlowAiState = (fid, patchOrFn) => {
    const prev = aiCacheRef.current.get(fid) || EMPTY_AI_STATE;
    const next = typeof patchOrFn === 'function' ? patchOrFn(prev) : { ...prev, ...patchOrFn };
    aiCacheRef.current.set(fid, next);
    if (activeFlowIdRef.current === fid) {
      setAiState(next);
    }
    return next;
  };

  const copyCode = async (target) => {
    if (!flow?.id) return;
    try {
      const res = await api('POST', `/api/proxy/flows/${flow.id}/code`, { target });
      await navigator.clipboard.writeText(res.code || '');
      const names = {
        curl: 'cURL (bash)', curl_ps: 'cURL (PowerShell)',
        fetch: 'fetch', axios: 'Axios', python: 'Python requests', raw: 'Raw HTTP',
      };
      message.success(`已复制 ${names[target] || target} 代码`);
    } catch (e) {
      message.error(e.message || '生成代码失败');
    }
  };

  const loadRaw = async () => {
    if (!flow?.id) return;
    try {
      const res = await api('POST', `/api/proxy/flows/${flow.id}/code`, { target: 'raw' });
      setRawCode(res.code || '');
    } catch {
      setRawCode('');
    }
  };

  useEffect(() => {
    if (tab === 'raw' && flow?.id && !rawCode) {
      loadRaw();
    }
  }, [tab, flow?.id]);

  const stopAiDiagnose = async () => {
    const fid = flow?.id;
    const curJob = fid ? (aiCacheRef.current.get(fid)?.jobId || '') : '';
    if (!curJob) return;
    if (activeJobRef.current.jobId === curJob) {
      stopAiTimers();
    }
    updateFlowAiState(fid, { loading: false, stopped: true, done: true });
    try {
      await api('POST', '/api/ai/chat/stop', { job_id: curJob });
    } catch {
      // 忽略已结束任务的停止异常
    }
  };

  const clearAiDiagnose = () => {
    if (!flow?.id) return;
    if (aiState.loading) stopAiDiagnose();
    aiCacheRef.current.delete(flow.id);
    setAiState(EMPTY_AI_STATE);
  };

  const runAiDiagnose = async (overrideMode) => {
    if (!flow?.id) return;
    const fid = flow.id;
    const useMode = typeof overrideMode === 'string' ? overrideMode : aiMode;
    if (typeof overrideMode === 'string') setAiMode(overrideMode);
    if (!aiMeta?.configured) {
      message.warning('尚未配置 AI 模型，请先前往「设置 → AI 设置」添加 API Key');
      return;
    }

    stopAiTimers();
    const startedAt = Date.now();
    updateFlowAiState(fid, {
      ...EMPTY_AI_STATE,
      loading: true,
      model: activeAiConn?.model || aiMeta?.model || '',
      connectionName: activeAiConn?.name || aiMeta?.connection_name || '',
    });

    try {
      const startRes = await api('POST', '/api/proxy/ai-diagnose', {
        flow_id: fid,
        question: aiQuestion.trim(),
        mode: useMode,
        connection_id: aiConnId || undefined,
        thinking: aiThink,
        stream: true,
      });
      const jobId = startRes.job_id;
      if (!jobId) {
        updateFlowAiState(fid, {
          loading: false,
          done: true,
          text: startRes.analysis || '',
          elapsedSec: (Date.now() - startedAt) / 1000,
          model: startRes.model || '',
          connectionName: startRes.connection_name || '',
        });
        return;
      }

      activeJobRef.current = { jobId, flowId: fid, startedAt };
      updateFlowAiState(fid, {
        jobId,
        model: startRes.model || aiMeta?.model || '',
        connectionName: startRes.connection_name || aiMeta?.connection_name || '',
      });

      tickTimerRef.current = setInterval(() => {
        const elapsed = (Date.now() - startedAt) / 1000;
        updateFlowAiState(fid, (prev) => (prev.loading ? { ...prev, elapsedSec: elapsed } : prev));
      }, 200);

      let polling = false;
      pollTimerRef.current = setInterval(async () => {
        if (polling || activeJobRef.current.jobId !== jobId) return;
        polling = true;
        try {
          const res = await api('GET', `/api/ai/chat/result?job_id=${encodeURIComponent(jobId)}`);
          if (activeJobRef.current.jobId !== jobId) return;
          const elapsed = (Date.now() - startedAt) / 1000;
          updateFlowAiState(fid, {
            text: res.text || '',
            reasoning: res.reasoning || '',
            error: res.error || '',
            done: !!res.done,
            stopped: !!res.stop,
            loading: !res.done,
            elapsedSec: elapsed,
          });
          if (res.done) {
            stopAiTimers();
          }
        } catch (err) {
          if (activeJobRef.current.jobId === jobId) {
            stopAiTimers();
            updateFlowAiState(fid, {
              loading: false,
              done: true,
              error: err.message || '拉取 AI 输出失败',
            });
          }
        } finally {
          polling = false;
        }
      }, 250);
    } catch (e) {
      stopAiTimers();
      updateFlowAiState(fid, {
        loading: false,
        done: true,
        error: e.message || 'AI 分析启动失败',
        elapsedSec: (Date.now() - startedAt) / 1000,
      });
    }
  };

  const activeAiConn = useMemo(() => {
    const list = aiMeta?.connections || [];
    return list.find((c) => c.id === aiConnId) || list.find((c) => c.id === aiMeta?.default_id) || list[0] || null;
  }, [aiMeta, aiConnId]);

  const copyAiResult = async () => {
    if (!aiState.text) return;
    try {
      await navigator.clipboard.writeText(aiState.text);
      message.success('已复制 AI 分析结果（Markdown）');
    } catch {
      message.error('复制失败');
    }
  };

  const sendToJsonTool = async (formatted) => {
    try {
      await navigator.clipboard.writeText(formatted);
      message.success('已复制 JSON 到剪贴板，正在前往 JSON 工具');
    } catch {
      // 忽略剪贴板权限错误，照常跳转
    }
    if (go) go('#/json');
    else location.hash = '#/json';
  };

  if (!flow && !loading) {
    return (
      <div className="px-empty">
        <span className="px-empty-ico"><FileTextOutlined /></span>
        <div style={{ fontSize: 13.5, fontWeight: 600, color: 'var(--text)' }}>选择一条请求查看报文详情</div>
        <div style={{ fontSize: 12, maxWidth: 280, lineHeight: 1.65 }}>
          支持 Headers / Query / Cookies / JSON 格式化、图片预览、Hex、WebSocket 帧、耗时瀑布与 AI 诊断
        </div>
      </div>
    );
  }

  if (loading && !flow) {
    return (
      <div className="px-empty">
        <Spin />
      </div>
    );
  }

  const req = flow.request || {};
  const res = flow.response || {};
  const timings = flow.timings || {};
  const totalMs = Math.max(1, Number(timings.total || flow.duration_ms || 1));
  const wsMsgs = flow.ws_messages || [];

  const copyMenu = {
    items: [
      { key: 'curl', label: '复制为 cURL (bash)' },
      { key: 'curl_ps', label: '复制为 cURL (PowerShell)' },
      { key: 'fetch', label: '复制为 JS fetch' },
      { key: 'axios', label: '复制为 Axios' },
      { key: 'python', label: '复制为 Python requests' },
      { type: 'divider' },
      { key: 'url', label: '仅复制 URL' },
    ],
    onClick: async ({ key }) => {
      if (key === 'url') {
        try {
          await navigator.clipboard.writeText(flow.url || '');
          message.success('已复制 URL');
        } catch {
          message.error('复制失败');
        }
        return;
      }
      copyCode(key);
    },
  };

  const ruleActionMenu = {
    items: [
      { key: 'mock', icon: <ThunderboltOutlined />, label: '基于此接口创建 Mock' },
      { key: 'map_remote', icon: <SwapOutlined />, label: '创建远程转发 (Map Remote)' },
      { key: 'breakpoint', icon: <BugOutlined />, label: '为此接口添加断点' },
      ...(flow.host && onAllowHost ? [
        { key: 'allow_decrypt', icon: <SafetyCertificateOutlined />, label: `加入白名单解密 ${flow.host}` },
      ] : []),
      ...(flow.host && onBypassHost ? [
        { type: 'divider' },
        { key: 'bypass', icon: <SafetyCertificateOutlined />, label: `透传域名 ${flow.host}` },
      ] : []),
      { type: 'divider' },
      {
        key: 'compare',
        icon: <DiffOutlined />,
        label: compareAId ? (compareAId === flow.id ? '已选为对比基准 A' : '与基准 A 对比差异') : '设为对比基准 A',
      },
    ],
    onClick: ({ key }) => {
      if (key === 'mock') onCreateMock?.(flow);
      else if (key === 'map_remote') onCreateMapRemote?.(flow);
      else if (key === 'breakpoint') onCreateBreakpoint?.(flow);
      else if (key === 'allow_decrypt') onAllowHost?.(flow.host);
      else if (key === 'bypass') onBypassHost?.(flow.host);
      else if (key === 'compare') onSelectCompare?.(flow);
    },
  };

  const copyUrlQuick = async () => {
    if (!flow?.url) return;
    try {
      await navigator.clipboard.writeText(flow.url);
      message.success('已复制 URL');
    } catch {
      message.error('复制失败');
    }
  };

  const buildRedactedSummary = () => {
    const REDACT = /^(authorization|cookie|set-cookie|x-api-key|proxy-authorization|token)$/i;
    const reqHeaders = (req.headers || [])
      .map(([k, v]) => `- ${k}: ${REDACT.test(k) ? '***' : v}`)
      .join('\n');
    const lines = [
      `## ${flow.method} ${flow.url}`,
      `- 状态码：${flow.status_code || (flow.state === 'error' ? 'ERR' : '进行中')}`,
      `- 耗时：${fmtDuration(flow.duration_ms)}`,
      flow.process_name ? `- 来源进程：${flow.process_name}` : '',
      flow.error ? `- 错误：${flow.error}` : '',
      reqHeaders ? `\n### 请求头（已脱敏）\n${reqHeaders}` : '',
      req.body_text ? `\n### 请求体\n\`\`\`\n${String(req.body_text).slice(0, 3000)}\n\`\`\`` : '',
      res.body_text ? `\n### 响应体（截取）\n\`\`\`\n${String(res.body_text).slice(0, 4000)}\n\`\`\`` : '',
      aiState?.text ? `\n### AI 诊断\n${aiState.text}` : '',
    ];
    return lines.filter(Boolean).join('\n');
  };

  const linkMenu = {
    items: [
      { key: 'monitor', icon: <GlobalOutlined />, label: '转成站点监控' },
      { key: 'inbox', icon: <InboxOutlined />, label: '存入统一收件箱（脱敏）' },
      { key: 'note', icon: <FileTextOutlined />, label: '存为 Markdown 笔记' },
      { key: 'auto', icon: <ThunderboltOutlined />, label: '创建自动化 HTTP 任务' },
      { key: 'compare_page', icon: <DiffOutlined />, label: '在内容对比页打开（Req / Res）' },
    ],
    onClick: async ({ key }) => {
      try {
        if (key === 'monitor') {
          const url = flow.url || '';
          if (!/^https?:\/\//i.test(url)) {
            message.warning('仅支持 HTTP/HTTPS 请求转为站点监控');
            return;
          }
          const created = await api('POST', '/api/monitors', {
            name: `${flow.host || '接口'}${flow.path ? ` ${flow.path.slice(0, 24)}` : ''}`,
            type: 'http',
            target: url,
            interval_sec: 60,
            active: true,
            config: {
              method: flow.method === 'HEAD' ? 'HEAD' : 'GET',
              expect_status: flow.status_code && flow.status_code < 400 ? String(flow.status_code) : '200',
            },
          });
          message.success('已创建站点监控');
          if (created?.id) go?.(`#/m/${created.id}`);
        } else if (key === 'inbox') {
          await api('POST', '/api/inbox', {
            source: 'proxy',
            title: `[抓包] ${flow.method} ${flow.host || ''}${flow.path || ''}`.slice(0, 100),
            text: buildRedactedSummary(),
            source_ref: String(flow.url || '').slice(0, 200),
          });
          message.success('已脱敏存入统一收件箱');
        } else if (key === 'note') {
          const note = await api('POST', '/api/notes', {
            title: `抓包 · ${flow.method} ${flow.host || ''}${flow.path || ''}`.slice(0, 80),
            body: buildRedactedSummary(),
            tags: '抓包',
          });
          message.success('已存为笔记');
          if (note?.uid) go?.(`#/notes/${encodeURIComponent(note.uid)}`);
        } else if (key === 'compare_page') {
          const left = `${flow.method} ${flow.url}\n\n${(req.headers || []).map(([k, v]) => `${k}: ${v}`).join('\n')}${req.body_text ? `\n\n${req.body_text}` : ''}`;
          const right = `HTTP ${flow.status_code || 'ERR'}\n\n${(res.headers || []).map(([k, v]) => `${k}: ${v}`).join('\n')}${res.body_text ? `\n\n${res.body_text}` : ''}`;
          try {
            await navigator.clipboard.writeText(`${left}\n\n===== RESPONSE =====\n\n${right}`);
          } catch {
            // 忽略剪贴板权限拒绝
          }
          try {
            sessionStorage.setItem('daymark_compare_handoff', JSON.stringify({ left, right }));
          } catch {
            // 忽略存储限制
          }
          message.success('已复制请求/响应并前往内容对比页');
          go?.('#/compare');
        } else if (key === 'auto') {
          const url = flow.url || '';
          if (!/^https?:\/\//i.test(url)) {
            message.warning('仅支持 HTTP/HTTPS 请求');
            return;
          }
          const SKIP_HDR = /^(host|content-length|connection|accept-encoding|authorization|cookie|proxy-authorization|x-api-key)$/i;
          const safeHeaders = (req.headers || [])
            .filter(([k]) => !SKIP_HDR.test(k))
            .map(([k, v]) => `${k}: ${v}`)
            .join('\n');
          await api('POST', '/api/auto/tasks/save', {
            name: `接口任务 · ${flow.host || 'API'}`.slice(0, 60),
            goal: `请求 ${flow.method} ${url}`,
            enabled: false,
            schedule: { kind: 'daily', time: '09:00' },
            graph: {
              nodes: [{
                id: 'req1',
                type: 'http_fetch',
                title: `${flow.method} ${flow.path || '/'}`,
                params: {
                  method: ['GET', 'POST', 'PUT', 'DELETE'].includes(flow.method) ? flow.method : 'GET',
                  url,
                  headers: safeHeaders.slice(0, 1800),
                  body: req.body_text ? String(req.body_text).slice(0, 4000) : '',
                },
                x: 140,
                y: 120,
              }],
              edges: [],
            },
          });
          message.success('已创建自动化任务草稿（已保留非敏感请求头），前往自动化页面查看');
          go?.('#/auto');
        }
      } catch (e) {
        message.error(e.message || '联动操作失败');
      }
    },
  };

  const timingRows = [
    { key: 'connect', label: 'TCP 连接', val: timings.connect || 0, color: '#f59e0b' },
    { key: 'tls', label: 'TLS 握手', val: timings.tls || 0, color: '#8b5cf6' },
    { key: 'send', label: '发送请求', val: timings.send || 0, color: '#3b82f6' },
    { key: 'wait', label: '等待响应 (TTFB)', val: timings.wait || 0, color: '#10b981' },
    { key: 'receive', label: '接收数据', val: timings.receive || 0, color: '#06b6d4' },
  ];
  let acc = 0;

  return (
    <div className="px-insp-wrap" key={flow.id}>
      <div className="px-insp-head">
        <div className="px-insp-url-row">
          <span className={`px-method ${methodTone(flow.method)}`}>{flow.method}</span>
          <span className={`px-status ${statusTone(flow.status_code, flow.state)}`}>
            {flow.state === 'paused' ? '断点' : (flow.state === 'tunnel' ? '透传' : (flow.status_code || (flow.state === 'error' ? 'ERR' : '...')))}
          </span>
          <Tooltip title="点击复制完整 URL">
            <span className="px-insp-url" onClick={copyUrlQuick}>{flow.url}</span>
          </Tooltip>
        </div>
        {flow.state === 'tunnel' && flow.host && (
          <div className="px-insp-error" style={{ background: 'var(--primary-weak)', borderColor: 'var(--primary)', color: 'var(--text)' }}>
            <span className="px-insp-error-text">
              当前处于「白名单解密」模式，该 HTTPS 域名已原样透传（不影响正常访问）。
            </span>
            {onAllowHost && (
              <Button size="small" type="primary" style={{ flexShrink: 0 }} onClick={() => onAllowHost(flow.host)}>
                解密此域名
              </Button>
            )}
          </div>
        )}
        {flow.error && (
          <div className="px-insp-error">
            <span className="px-insp-error-text" title={flow.error}>
              连接异常：{flow.error}
            </span>
            {flow.host && onBypassHost && (
              <Tooltip title="对该域名不进行 HTTPS 解密，原样直通转发（适合证书绑定或特殊 TLS 站点）">
                <Button size="small" danger type="link" style={{ padding: '0 4px', height: 'auto', flexShrink: 0 }} onClick={() => onBypassHost(flow.host)}>
                  透传此域名
                </Button>
              </Tooltip>
            )}
          </div>
        )}
        <div className="px-insp-actions">
          <Button size="small" icon={<ReloadOutlined />} onClick={() => onReplay?.(flow)}>重放</Button>
          <Button size="small" icon={<EditOutlined />} onClick={() => onEditCompose?.(flow)}>重发</Button>
          <Dropdown menu={copyMenu} trigger={['click']}>
            <Button size="small" icon={<CopyOutlined />}>
              代码 <DownOutlined style={{ fontSize: 10 }} />
            </Button>
          </Dropdown>
          <Dropdown menu={ruleActionMenu} trigger={['click']}>
            <Button size="small" icon={<ThunderboltOutlined />}>
              规则 <DownOutlined style={{ fontSize: 10 }} />
            </Button>
          </Dropdown>
          <Dropdown menu={linkMenu} trigger={['click']}>
            <Button size="small" icon={<LinkOutlined />}>
              联动 <DownOutlined style={{ fontSize: 10 }} />
            </Button>
          </Dropdown>
          <Button
            size="small"
            type={tab === 'ai' ? 'primary' : 'default'}
            ghost={tab === 'ai'}
            icon={<RobotOutlined />}
            onClick={() => setTab('ai')}
          >
            AI 诊断
          </Button>
        </div>
      </div>

      <div className="px-insp-tabs">
        {[
          { k: 'overview', label: '概览' },
          { k: 'request', label: `请求`, count: (req.headers || []).length },
          { k: 'response', label: `响应`, count: fmtBytes(flow.res_size) },
          ...(wsMsgs.length || flow.category === 'ws' ? [{ k: 'ws', label: 'WS', count: wsMsgs.length }] : []),
          { k: 'timing', label: '耗时', count: fmtDuration(flow.duration_ms) },
          { k: 'raw', label: 'Raw' },
          { k: 'ai', label: 'AI 诊断' },
        ].map((item) => (
          <button
            key={item.k}
            type="button"
            className={`px-itab ${tab === item.k ? 'active' : ''}`}
            onClick={() => setTab(item.k)}
          >
            <span>{item.label}</span>
            {item.count !== undefined && item.count !== '-' && (
              <span className="px-itab-count">{item.count}</span>
            )}
          </button>
        ))}
      </div>

      <div className="px-insp-body">
        {tab === 'overview' && (
          <div className="px-insp-pane" key="overview">
            <div className="px-ov-cards">
              <div className="px-ov-card">
                <div className="px-ov-label">响应状态</div>
                <div className="px-ov-val">{flow.status_code || (flow.state === 'error' ? 'ERR' : '进行中')}</div>
              </div>
              <div className="px-ov-card">
                <div className="px-ov-label">总耗时</div>
                <div className="px-ov-val">{fmtDuration(flow.duration_ms)}</div>
              </div>
              <div className="px-ov-card">
                <div className="px-ov-label">响应体大小</div>
                <div className="px-ov-val">{fmtBytes(flow.res_size)}</div>
              </div>
              <div className="px-ov-card">
                <div className="px-ov-label">来源进程</div>
                <div className="px-ov-val" title={flow.process?.name || '未识别'}>
                  {flow.process?.name || '未识别'}
                </div>
              </div>
            </div>
            {(flow.tags || []).length > 0 && (
              <div style={{ marginBottom: 10 }}>
                {flow.tags.map((t) => {
                  const meta = TAG_META[t] || { label: t, color: 'default' };
                  return <Tag key={t} color={meta.color}>{meta.label}</Tag>;
                })}
              </div>
            )}
            <KvTable rows={[
              ['完整 URL', flow.url],
              ['请求方法', `${flow.method} · ${flow.http_version || 'HTTP/1.1'}`],
              ['响应状态', `${flow.status_code || '-'} ${flow.reason || ''}`.trim()],
              ['开始时间', fmtClock(flow.started_at)],
              ['总耗时', fmtDuration(flow.duration_ms)],
              ['主机与端口', `${flow.scheme}://${flow.host}:${flow.port}`],
              ['来源进程', flow.process?.name ? `${flow.process.name}${flow.process.pid ? ` (PID ${flow.process.pid})` : ''}` : '未识别'],
              ...(flow.process?.path ? [['进程路径', flow.process.path]] : []),
              ['请求大小', fmtBytes(flow.req_size)],
              ['响应大小', fmtBytes(flow.res_size)],
              ['内容类型', flow.content_type || '-'],
              ...(flow.error ? [['错误信息', flow.error]] : []),
            ]} />
          </div>
        )}

        {tab === 'request' && (
          <div className="px-insp-pane" key="request">
            <div className="px-subbar">
              <Segmented
                size="small"
                value={reqSub}
                onChange={setReqSub}
                options={[
                  { value: 'headers', label: `Headers (${(req.headers || []).length})` },
                  { value: 'query', label: `Query (${(req.query || []).length})` },
                  { value: 'cookies', label: `Cookies (${(req.cookies || []).length})` },
                  { value: 'body', label: `Body (${fmtBytes(flow.req_size)})` },
                ]}
              />
              {reqSub !== 'body' && (
                <Input
                  size="small"
                  allowClear
                  placeholder="过滤键/值..."
                  value={hdrFilter}
                  onChange={(e) => setHdrFilter(e.target.value)}
                  style={{ width: 160 }}
                />
              )}
            </div>
            {reqSub === 'headers' && <KvTable rows={req.headers} filter={hdrFilter} />}
            {reqSub === 'query' && <KvTable rows={req.query} filter={hdrFilter} />}
            {reqSub === 'cookies' && (
              <KvTable rows={(req.cookies || []).map((c) => [c.name, c.value])} filter={hdrFilter} />
            )}
            {reqSub === 'body' && (
              <BodyViewer part={req} contentType={req.content_type} onSendJson={sendToJsonTool} />
            )}
          </div>
        )}

        {tab === 'response' && (
          <div className="px-insp-pane" key="response">
            <div className="px-subbar">
              <Segmented
                size="small"
                value={resSub}
                onChange={setResSub}
                options={[
                  { value: 'body', label: `Body (${fmtBytes(flow.res_size)})` },
                  { value: 'headers', label: `Headers (${(res.headers || []).length})` },
                  { value: 'cookies', label: `Set-Cookie (${(res.cookies || []).length})` },
                ]}
              />
              {resSub !== 'body' && (
                <Input
                  size="small"
                  allowClear
                  placeholder="过滤键/值..."
                  value={hdrFilter}
                  onChange={(e) => setHdrFilter(e.target.value)}
                  style={{ width: 160 }}
                />
              )}
            </div>
            {resSub === 'headers' && <KvTable rows={res.headers} filter={hdrFilter} />}
            {resSub === 'cookies' && (
              <KvTable rows={(res.cookies || []).map((c) => [c.name, c.raw || c.value])} filter={hdrFilter} />
            )}
            {resSub === 'body' && (
              flow.state === 'tunnel' ? (
                <div className="px-insp-error-card" style={{ background: 'var(--surface-2)', borderColor: 'var(--border)', color: 'var(--text)' }}>
                  <div style={{ fontWeight: 600, marginBottom: 4 }}>HTTPS 原样透传（未解密）</div>
                  <div style={{ fontSize: 12, color: 'var(--text2)', lineHeight: 1.65 }}>
                    该连接未经过 HTTPS 中间人解密，浏览器与目标服务器直接完成端到端加密通信。如需查看 <code>{flow.host}</code> 的明文请求与 JSON 响应，点击下方按钮即可立即开启该域名的 HTTPS 解密（无需重启代理）。
                  </div>
                  {flow.host && onAllowHost && (
                    <div style={{ marginTop: 10 }}>
                      <Button size="small" type="primary" onClick={() => onAllowHost(flow.host)}>
                        解密 {flow.host}
                      </Button>
                    </div>
                  )}
                </div>
              ) : flow.error && !res.body_text && !res.body_base64 ? (
                <div className="px-insp-error-card">
                  <div style={{ fontWeight: 600, marginBottom: 4 }}>请求未收到上游响应</div>
                  <div style={{ fontFamily: 'ui-monospace, SFMono-Regular, Menlo, Consolas, monospace', fontSize: 12, wordBreak: 'break-all' }}>
                    {flow.error}
                  </div>
                  <div style={{ fontSize: 11.5, color: 'var(--text3)', marginTop: 6, lineHeight: 1.6 }}>
                    常见原因：上游代理节点抖动/限流、Clash TUN 与上游串接冲突、目标站点启用了 TLS 证书绑定或链路拦截单包 ClientHello。
                  </div>
                  <Space size={8} style={{ marginTop: 10 }} wrap>
                    {flow.host && onBypassHost && (
                      <Button size="small" danger onClick={() => onBypassHost(flow.host)}>
                        透传 {flow.host}
                      </Button>
                    )}
                    {onSwitchAllowlist && (
                      <Button size="small" onClick={onSwitchAllowlist}>
                        切为「白名单解密」（仅解目标域名）
                      </Button>
                    )}
                    {onOpenConfig && (
                      <Button size="small" onClick={onOpenConfig}>
                        调整上游代理配置
                      </Button>
                    )}
                  </Space>
                </div>
              ) : (
                <BodyViewer part={res} contentType={res.content_type || flow.content_type} onSendJson={sendToJsonTool} />
              )
            )}
          </div>
        )}

        {tab === 'ws' && (
          <div className="px-ws-list px-insp-pane" key="ws">
            {!wsMsgs.length ? (
              <div style={{ color: 'var(--text3)', fontSize: 12 }}>暂无 WebSocket 消息帧</div>
            ) : wsMsgs.map((m, idx) => {
              const pretty = m.is_text ? tryPrettyJson(m.text) : { ok: false };
              return (
                <div key={idx} className={`px-ws-item ${m.from_client ? 'client' : 'server'}`}>
                  <div className="px-ws-meta">
                    <span>{m.from_client ? '↑ 发送 (Client → Server)' : '↓ 接收 (Server → Client)'}</span>
                    <span>{fmtClock(m.timestamp)} · {fmtBytes(m.size)} · {m.is_text ? 'Text' : 'Binary'}</span>
                  </div>
                  <pre className="px-code-box" style={{ maxHeight: 220 }}>
                    {m.is_text ? (pretty.ok ? pretty.formatted : m.text) : base64ToHexDump(m.base64, 512)}
                  </pre>
                </div>
              );
            })}
          </div>
        )}

        {tab === 'timing' && (
          <div className="px-insp-pane" key="timing">
            {timingRows.map((r) => {
              const leftPct = Math.min(95, (acc / totalMs) * 100);
              const widthPct = Math.max(1.5, Math.min(100 - leftPct, (r.val / totalMs) * 100));
              acc += r.val;
              return (
                <div key={r.key} className="px-timing-row">
                  <span style={{ color: 'var(--text3)' }}>{r.label}</span>
                  <div className="px-timing-track">
                    <div
                      className="px-timing-seg"
                      style={{ left: `${leftPct}%`, width: `${widthPct}%`, background: r.color }}
                    />
                  </div>
                  <span style={{ textAlign: 'right', fontVariantNumeric: 'tabular-nums' }}>
                    {fmtDuration(r.val)}
                  </span>
                </div>
              );
            })}
            <div style={{ marginTop: 12, paddingTop: 10, borderTop: '1px solid var(--border)', fontSize: 12, color: 'var(--text3)' }}>
              总耗时：<strong style={{ color: 'var(--text)' }}>{fmtDuration(flow.duration_ms)}</strong>
            </div>
          </div>
        )}

        {tab === 'raw' && (
          <pre className="px-code-box">{rawCode || '正在生成 Raw 报文...'}</pre>
        )}

        {tab === 'ai' && (
          <div className="px-ai-panel px-insp-pane" key="ai">
            {/* 当前 AI 与代理环境配置栏 */}
            <div className="px-ai-meta-bar">
              <div className="px-ai-meta-left">
                {aiMeta?.connections?.length > 1 ? (
                  <Select
                    size="small"
                    value={activeAiConn?.id || aiConnId}
                    onChange={(v) => setAiConnId(v)}
                    style={{ minWidth: 140, maxWidth: 210 }}
                    options={aiMeta.connections.filter((c) => c.has_key).map((c) => ({
                      value: c.id,
                      label: `${c.name}${c.model ? ` · ${c.model}` : ''}`,
                    }))}
                  />
                ) : (
                  <span className="px-ai-model-chip" title="跟随「设置 → AI 设置」当前默认连接">
                    <RobotOutlined />
                    <span>{aiMeta?.configured ? (activeAiConn?.model || aiMeta?.model || '默认模型') : '未配置 AI 模型'}</span>
                  </span>
                )}
                <Select
                  size="small"
                  value={aiThink}
                  onChange={setAiThink}
                  style={{ width: 98 }}
                  options={[
                    { value: 'auto', label: '思考: 跟随' },
                    { value: 'on', label: '思考: 开启' },
                    { value: 'off', label: '思考: 关闭' },
                  ]}
                />
                {proxyStatus?.config?.decrypt_mode && (
                  <span className="px-ai-env-chip" title="当前抓包模式与上游将随上下文传给模型">
                    {proxyStatus.config.decrypt_mode === 'allowlist'
                      ? '白名单模式'
                      : proxyStatus.config.decrypt_mode === 'off'
                        ? '透传模式'
                        : '全部解密'}
                    {' · '}
                    {proxyStatus.effective_upstream ? '上游代理' : '直连'}
                  </span>
                )}
              </div>
              <Button
                size="small"
                type="link"
                icon={<SettingOutlined />}
                style={{ padding: '0 4px', height: 'auto', fontSize: 12 }}
                onClick={() => (go ? go('#/settings?section=llm') : (location.hash = '#/settings?section=llm'))}
              >
                AI 设置
              </Button>
            </div>

            {!aiMeta?.configured && (
              <div className="px-ai-warn-card">
                <span>尚未配置 AI 模型密钥，点击右侧按钮前往「设置 → AI 设置」添加模型连接后即可使用。</span>
                <Button
                  size="small"
                  type="primary"
                  onClick={() => (go ? go('#/settings?section=llm') : (location.hash = '#/settings?section=llm'))}
                >
                  去配置
                </Button>
              </div>
            )}

            {/* 分析模式快捷切换 */}
            <div className="px-ai-modes">
              {AI_MODES.map((m) => (
                <button
                  key={m.key}
                  type="button"
                  className={`px-pill ${aiMode === m.key ? 'active' : ''}`}
                  onClick={() => {
                    setAiMode(m.key);
                  }}
                >
                  {m.label}
                </button>
              ))}
            </div>

            {/* 提问输入 + 启动/停止 */}
            <div className="px-ai-input-row">
              <Input
                size="small"
                allowClear
                placeholder="可选：补充你想排查的具体问题（留空按上方模式分析）"
                value={aiQuestion}
                onChange={(e) => setAiQuestion(e.target.value)}
                onPressEnter={() => !aiState.loading && runAiDiagnose()}
              />
              {aiState.loading ? (
                <Button size="small" danger icon={<StopOutlined />} onClick={stopAiDiagnose}>
                  停止
                </Button>
              ) : (
                <Button
                  size="small"
                  type="primary"
                  disabled={!aiMeta?.configured}
                  icon={<RobotOutlined />}
                  onClick={() => runAiDiagnose()}
                >
                  {aiState.text ? '重新分析' : '开始分析'}
                </Button>
              )}
            </div>

            <div className="px-ai-privacy">
              <SafetyCertificateOutlined />
              <span>Authorization / Cookie / X-API-Key 等敏感头自动脱敏，并携带当前代理模式与耗时分解。</span>
            </div>

            {/* 实时状态条（替代原无效 Spin tip） */}
            {(aiState.loading || aiState.text || aiState.error || aiState.stopped) && (
              <div className={`px-ai-status ${aiState.loading ? 'is-loading' : (aiState.error ? 'is-error' : 'is-done')}`}>
                <div className="px-ai-status-left">
                  {aiState.loading ? (
                    <span className="px-dot-wrap">
                      <span className="px-dot-ring" />
                      <span className="px-dot on" />
                    </span>
                  ) : (
                    <span className={`px-ai-status-dot ${aiState.error ? 'err' : (aiState.stopped ? 'stop' : 'ok')}`} />
                  )}
                  <span>
                    {aiState.loading
                      ? (aiState.text
                        ? `正在流式生成… ${aiState.elapsedSec.toFixed(1)}s`
                        : (aiState.reasoning
                          ? `正在深度思考… ${aiState.elapsedSec.toFixed(1)}s`
                          : `正在等待模型响应… ${aiState.elapsedSec.toFixed(1)}s`))
                      : aiState.error
                        ? `分析失败 · ${aiState.elapsedSec.toFixed(1)}s`
                        : aiState.stopped
                          ? `已停止 · ${aiState.elapsedSec.toFixed(1)}s`
                          : `分析完成 · ${aiState.elapsedSec.toFixed(1)}s`}
                    {aiState.text ? ` · ${aiState.text.length} 字` : ''}
                    {aiState.model ? ` · ${aiState.model}` : ''}
                  </span>
                </div>
                <Space size={4}>
                  {aiState.text && (
                    <Button size="small" type="text" icon={<CopyOutlined />} onClick={copyAiResult}>
                      复制
                    </Button>
                  )}
                  {!aiState.loading && (aiState.text || aiState.error) && (
                    <Button size="small" type="text" icon={<DeleteOutlined />} onClick={clearAiDiagnose} />
                  )}
                </Space>
              </div>
            )}

            {/* 推理模型思考过程折叠区 */}
            {aiState.reasoning && (
              <div className="px-ai-thinking">
                <button
                  type="button"
                  className="px-ai-thinking-head"
                  onClick={() => updateFlowAiState(flow.id, (prev) => ({ ...prev, thinkOpen: !prev.thinkOpen }))}
                >
                  <span>{aiState.loading && !aiState.text ? '思考中…' : '思考过程'}（{aiState.reasoning.length} 字）</span>
                  <DownOutlined style={{ fontSize: 10, transform: aiState.thinkOpen ? 'rotate(180deg)' : 'none', transition: 'transform .15s' }} />
                </button>
                {aiState.thinkOpen && (
                  <pre className="px-ai-thinking-body">{aiState.reasoning}</pre>
                )}
              </div>
            )}

            {aiState.error && (
              <div className="px-insp-error-card">
                <div style={{ fontWeight: 600, marginBottom: 4 }}>AI 分析出错</div>
                <div style={{ wordBreak: 'break-all' }}>{aiState.error}</div>
              </div>
            )}

            {(aiState.text || aiState.loading) && (
              <div className="px-ai-output" ref={aiOutRef}>
                <AiText text={aiState.text} streaming={aiState.loading} />
                {aiState.loading && !aiState.text && !aiState.reasoning && (
                  <span style={{ color: 'var(--text3)', fontSize: 12 }}>已发出请求，正在等待首字返回…</span>
                )}
              </div>
            )}

            {!aiState.loading && !aiState.text && !aiState.error && aiMeta?.configured && (
              <div className="px-ai-empty-hint">
                选择上方分析模式后点击「开始分析」，支持实时流式输出与 Markdown 排版；切换其他请求不会中断当前结果。
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}
