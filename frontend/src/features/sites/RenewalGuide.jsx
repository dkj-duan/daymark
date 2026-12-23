import React, { useCallback, useEffect, useState } from 'react';
import {
  Alert, App, Button, Checkbox, Drawer, Input, Modal, Select, Switch, Tabs, Tag,
} from 'antd';
import {
  ApiOutlined, CheckCircleOutlined, CloseCircleOutlined, CloudSyncOutlined,
  CopyOutlined, ReloadOutlined, RobotOutlined, SafetyCertificateOutlined,
  SyncOutlined, WarningOutlined,
} from '@ant-design/icons';
import { api } from '../../lib/api.js';
import { Markdown } from '../../lib/markdown.jsx';
import { fmtDay, fmtTime } from '../../lib/util.js';
import { hostOf, renewalPlan } from './model.js';
import '../../styles/sites.css';

const CLIENT_OPTIONS = [
  { value: 'certbot', label: 'Certbot (Let\'s Encrypt)' },
  { value: 'acme.sh', label: 'acme.sh' },
  { value: 'caddy', label: 'Caddy（内置自动续签）' },
  { value: '1panel', label: '1Panel 面板托管' },
  { value: 'bt', label: '宝塔面板托管' },
];

const SERVICE_OPTIONS = [
  { value: 'nginx', label: 'Nginx' },
  { value: 'apache2', label: 'Apache · apache2' },
  { value: 'httpd', label: 'Apache · httpd' },
  { value: 'caddy', label: 'Caddy' },
  { value: 'none', label: '不自动重载服务' },
];

const ECO_LABEL = {
  certbot: 'Certbot',
  'acme.sh': 'acme.sh',
  caddy: 'Caddy',
  '1panel': '1Panel',
  bt: '宝塔',
  unknown: '未识别',
};

const KIND_LABEL = {
  renew: '远程续期',
  dry_run: '试运行',
  apply: '下发脚本',
  sync: '状态同步',
  callback: 'Webhook 回传',
  ai_report: 'AI 排查回传',
};

function Command({ command, label }) {
  const { message } = App.useApp();
  async function copy() {
    try {
      await navigator.clipboard.writeText(command);
      message.success(label || '已复制');
    } catch {
      message.warning('请选中代码手动复制');
    }
  }
  return (
    <div className="renew-code">
      <pre>{command}</pre>
      <Button size="small" type="text" icon={<CopyOutlined />} onClick={copy} aria-label="复制命令" />
    </div>
  );
}

export default function RenewalGuide({ monitor, onClose, onCheck, go }) {
  const { message, modal } = App.useApp();
  const [hosts, setHosts] = useState([]);
  const [sslCfg, setSslCfg] = useState({});
  const [plan, setPlan] = useState(null);
  const [comparison, setComparison] = useState(null);
  const [edgeExpire, setEdgeExpire] = useState(0);
  const [probe, setProbe] = useState(null);

  const [hostId, setHostId] = useState(null);
  const [client, setClient] = useState('certbot');
  const [service, setService] = useState('nginx');
  const [certName, setCertName] = useState(() => hostOf(monitor?.target));
  const [certPath, setCertPath] = useState('');
  const [cbEnabled, setCbEnabled] = useState(false);
  const [cbUrl, setCbUrl] = useState('');
  const [newToken, setNewToken] = useState('');

  const [applySteps, setApplySteps] = useState(['deploy_hook', 'dry_run']);
  const [busy, setBusy] = useState('');
  const [activeTab, setActiveTab] = useState('link');
  const [output, setOutput] = useState(null); // {title, ok, skipped?, text}
  const [aiDiag, setAiDiag] = useState(null); // {stage, text, error, done}

  const loadPlan = useCallback(async () => {
    if (!monitor?.id) return;
    try {
      const [hRes, pRes] = await Promise.all([
        api('GET', '/api/ssh/hosts').catch(() => ({ hosts: [] })),
        api('GET', `/api/monitors/${monitor.id}/ssl-plan`),
      ]);
      setHosts(hRes.hosts || []);
      const sc = pRes.ssl_renew || {};
      setSslCfg(sc);
      setPlan(pRes.plan || null);
      setComparison(pRes.comparison || null);
      setEdgeExpire(Number(pRes.edge_expire || 0));
      setHostId(sc.ssh_host_id || null);
      setClient(sc.client || 'certbot');
      setService(sc.service || 'nginx');
      setCertName(sc.cert_name || hostOf(monitor.target));
      setCertPath(sc.cert_path || '');
      setCbEnabled(Boolean(sc.callback_enabled));
      setCbUrl(sc.callback_url || '');
    } catch (e) {
      message.warning(e.message || '加载续签配置失败');
    }
  }, [monitor?.id, monitor?.target, message]);

  useEffect(() => { loadPlan(); }, [loadPlan]);

  const saveBind = async (patch = {}) => {
    if (!monitor?.id) return;
    setBusy('save');
    try {
      const res = await api('POST', `/api/monitors/${monitor.id}/ssl-bind`, {
        ssh_host_id: hostId || 0,
        client,
        service,
        cert_name: certName,
        cert_path: certPath,
        callback_enabled: cbEnabled,
        callback_url: cbUrl,
        ...patch,
      });
      setSslCfg(res.ssl_renew || {});
      setPlan(res.plan || null);
      if (res.new_callback_token) {
        setNewToken(res.new_callback_token);
        message.success('已生成新的回传 Token（仅本次明文展示，请及时保存）');
      } else {
        message.success('已保存续签联动配置');
      }
      return res;
    } catch (e) {
      message.error(e.message || '保存失败');
      return null;
    } finally {
      setBusy('');
    }
  };

  const doProbe = async () => {
    if (!hostId) { message.warning('请先选择一台 SSH 主机'); return; }
    setBusy('probe');
    setOutput(null);
    try {
      const res = await api('POST', `/api/monitors/${monitor.id}/ssl-probe`, {
        ssh_host_id: hostId,
      });
      setProbe(res.probe || null);
      setSslCfg(res.ssl_renew || {});
      setPlan(res.plan || null);
      setComparison(res.comparison || null);
      const sc = res.ssl_renew || {};
      if (sc.client) setClient(sc.client);
      if (sc.service) setService(sc.service);
      if (sc.cert_name) setCertName(sc.cert_name);
      if (sc.cert_path) setCertPath(sc.cert_path);
      message.success('环境探测完成');
    } catch (e) {
      message.error(e.message || 'SSH 探测失败');
    } finally {
      setBusy('');
    }
  };

  const doRenew = async (dryRun) => {
    if (!hostId) { message.warning('请先选择并保存 SSH 主机'); return; }
    const saved = await saveBind();
    if (!saved) return;
    const cmdText = dryRun ? (saved.plan?.dry_run_cmd || '') : (saved.plan?.renew_cmd || '');
    modal.confirm({
      title: dryRun ? '确认执行试运行（--dry-run）？' : '确认在生产服务器执行证书续期？',
      width: 520,
      content: (
        <div>
          <p style={{ marginBottom: 8 }}>
            {dryRun
              ? '试运行不会替换正式证书，但会触发已有的前置/后置钩子。'
              : '将执行真实续期并按校验后安全重载 Web 服务，完成后自动复核源站与线上证书。'}
          </p>
          <pre className="renew-modal-cmd">{cmdText}</pre>
        </div>
      ),
      okText: dryRun ? '开始试运行' : '确认续期',
      okButtonProps: { danger: !dryRun },
      cancelText: '取消',
      onOk: async () => {
        setBusy(dryRun ? 'dry' : 'renew');
        setOutput(null);
        try {
          const r = await api('POST', `/api/monitors/${monitor.id}/ssl-renew`, {
            dry_run: dryRun,
            confirmed: true,
          });
          setSslCfg(r.ssl_renew || {});
          setComparison(r.comparison || null);
          setOutput({
            title: r.skipped
              ? r.skip_reason || '证书尚未到期，已安全跳过'
              : `${dryRun ? '试运行' : '远程续期'}${r.ok ? '成功' : '失败'}（rc=${r.rc} · ${((r.duration_ms || 0) / 1000).toFixed(1)}s）`,
            ok: !!r.ok,
            skipped: !!r.skipped,
            text: r.output || '(无输出)',
          });
          if (!dryRun && !r.skipped && onCheck) onCheck(monitor);
          if (r.skipped) message.info(r.skip_reason || '证书尚未到期，已安全跳过');
          else if (r.ok) message.success(dryRun ? '试运行通过' : '续期成功，已触发线上复核');
          else message.warning('执行失败，请查看输出或点击「AI 一键排查」');
        } catch (e) {
          message.error(e.message || '执行失败');
        } finally {
          setBusy('');
        }
      },
    });
  };

  const doSync = async () => {
    if (!hostId) { message.warning('请先绑定 SSH 主机'); return; }
    setBusy('sync');
    try {
      const r = await api('POST', `/api/monitors/${monitor.id}/ssl-sync`, {});
      setSslCfg(r.ssl_renew || {});
      setComparison(r.comparison || null);
      setEdgeExpire(Number(r.edge_expire || edgeExpire));
      setOutput({
        title: `状态同步完成 · ${r.comparison?.label || ''}`,
        ok: true,
        text: r.log_tail || '（暂无最近续签日志）',
      });
      if (onCheck) onCheck(monitor);
    } catch (e) {
      message.error(e.message || '同步失败');
    } finally {
      setBusy('');
    }
  };

  const doApply = async () => {
    if (!hostId) { message.warning('请先绑定 SSH 主机'); return; }
    if (!applySteps.length) { message.warning('请至少勾选一个步骤'); return; }
    const saved = await saveBind();
    if (!saved) return;
    const p = saved.plan || plan;
    modal.confirm({
      title: '确认向服务器下发自动续签配置？',
      width: 560,
      content: (
        <div className="renew-apply-preview">
          <p>遇到同名文件会自动备份为 <code>.daymark-bak-时间戳</code>，且重载服务前强制语法校验。</p>
          {applySteps.includes('deploy_hook') && (
            <><b>Deploy Hook（{p?.hook_path}）</b><pre className="renew-modal-cmd">{p?.hook_script}</pre></>
          )}
          {applySteps.includes('cron') && (
            <><b>Cron（{p?.cron_path}）</b><pre className="renew-modal-cmd">{p?.cron_line}</pre></>
          )}
          {applySteps.includes('dry_run') && (
            <><b>试运行验证</b><pre className="renew-modal-cmd">{p?.dry_run_cmd}</pre></>
          )}
        </div>
      ),
      okText: '确认下发',
      okButtonProps: { danger: true },
      cancelText: '取消',
      onOk: async () => {
        setBusy('apply');
        try {
          const r = await api('POST', `/api/monitors/${monitor.id}/ssl-apply`, {
            steps: applySteps,
            confirmed: true,
          });
          setSslCfg(r.ssl_renew || {});
          const text = (r.results || [])
            .map((it) => `[${it.step}] ${it.ok ? '成功' : '失败'}${it.backup_path ? ` (备份: ${it.backup_path})` : ''}\n${it.output || ''}`)
            .join('\n\n');
          setOutput({ title: r.ok ? '配置下发成功' : '部分步骤失败', ok: !!r.ok, text });
          if (r.ok) message.success('已安全下发自动续签配置');
          else message.warning('部分步骤失败，请查看输出');
        } catch (e) {
          message.error(e.message || '下发失败');
        } finally {
          setBusy('');
        }
      },
    });
  };

  const runAiDiagnose = async () => {
    if (!hostId) { message.warning('请先选择一台 SSH 主机'); return; }
    setActiveTab('ai');
    setBusy('ai');
    setAiDiag({ stage: '正在通过已存凭证连接 SSH 并只读采集…', text: '', error: '', done: false });
    try {
      const start = await api('POST', `/api/monitors/${monitor.id}/ssl-ai-diagnose`, {
        ssh_host_id: hostId,
        last_error: output && !output.ok ? output.text : '',
      });
      for (;;) {
        const st = await api('GET', `/api/monitors/${monitor.id}/ssl-ai-status?job_id=${encodeURIComponent(start.job_id)}`);
        setAiDiag({ stage: st.stage || '', text: st.text || '', error: st.error || '', done: !!st.done });
        if (st.probe) setProbe(st.probe);
        if (st.done) {
          if (st.ssl_renew) {
            setSslCfg(st.ssl_renew);
            if (st.ssl_renew.client) setClient(st.ssl_renew.client);
            if (st.ssl_renew.service) setService(st.ssl_renew.service);
            if (st.ssl_renew.cert_name) setCertName(st.ssl_renew.cert_name);
            if (st.ssl_renew.cert_path) setCertPath(st.ssl_renew.cert_path);
          }
          if (st.comparison) setComparison(st.comparison);
          if (st.error) message.error(st.error);
          else message.success('AI 排查完成，结论已自动保存');
          if (onCheck && !st.error) onCheck(monitor);
          break;
        }
        await new Promise((res) => setTimeout(res, 300));
      }
    } catch (e) {
      setAiDiag({ stage: '排查失败', text: '', error: e.message || '调用 AI 排查失败', done: true });
      message.error(e.message || '调用 AI 排查失败');
    } finally {
      setBusy('');
    }
  };

  const openSshManual = () => {
    try {
      sessionStorage.setItem('daymark_ssh_ai_prompt', JSON.stringify({
        hostId: hostId || null,
        monitorId: monitor?.id || null,
        monitorName: monitor?.name || hostOf(monitor?.target),
        text: `站点 ${monitor?.name}（${monitor?.target}）TLS 证书续签遇到问题，请帮我用只读方式排查：\n- 客户端：${client}\n- 证书名：${certName}\n- Web 服务：${service}\n${output?.text ? `- 最近报错：\n${output.text.slice(0, 1200)}` : ''}`,
      }));
    } catch {
      /* ignore sessionStorage errors */
    }
    onClose?.();
    go?.('#/ssh');
  };

  const cert = monitor?.cert;
  const fallbackPlan = renewalPlan(certName || hostOf(monitor?.target), service === 'apache2' || service === 'httpd' ? service : 'nginx');
  const effectiveEdge = edgeExpire || cert?.expire_at || 0;
  const history = sslCfg.history || [];

  return (
    <Drawer
      open
      width={680}
      title={<><SafetyCertificateOutlined /> SSH 联动证书续签</>}
      onClose={onClose}
    >
      <div className="renew-guide">
        {/* 源站 vs 线上双端状态对比 */}
        <div className="renew-intro">
          <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', gap: 8, flexWrap: 'wrap' }}>
            <strong>{monitor?.name || hostOf(monitor?.target)}</strong>
            {comparison?.state === 'source_newer' && <Tag color="warning"><WarningOutlined /> {comparison.label}</Tag>}
            {comparison?.state === 'synced' && <Tag color="success"><CheckCircleOutlined /> 源站与线上一致</Tag>}
          </div>
          <div className="renew-compare-row">
            <span>线上入口：<b>{effectiveEdge ? fmtDay(effectiveEdge) : '未获取'}</b></span>
            <span>源站文件：<b>{sslCfg.last_source_expire ? fmtDay(sslCfg.last_source_expire) : '待探测'}</b></span>
            {sslCfg.last_renew_at ? (
              <span>上次续签：<b>{fmtTime(sslCfg.last_renew_at)}</b></span>
            ) : null}
          </div>
        </div>

        <Tabs
          activeKey={activeTab}
          onChange={setActiveTab}
          items={[
            {
              key: 'link',
              label: 'SSH 联动配置',
              children: (
                <div>
                  <div className="renew-host-row">
                    <label>
                      关联 SSH 主机
                      <Select
                        style={{ width: '100%' }}
                        allowClear
                        placeholder="选择已保存的 Linux 主机"
                        value={hostId || undefined}
                        onChange={(v) => setHostId(v || null)}
                        options={hosts.map((h) => ({
                          value: h.id,
                          label: `${h.name || h.host} (${h.username}@${h.host})`,
                        }))}
                      />
                    </label>
                    <div className="renew-host-btns">
                      <Button type="primary" icon={<ApiOutlined />} loading={busy === 'probe'} onClick={doProbe} disabled={!hostId}>
                        一键探测环境
                      </Button>
                      <Button icon={<ReloadOutlined />} loading={busy === 'sync'} onClick={doSync} disabled={!hostId}>
                        同步状态
                      </Button>
                    </div>
                  </div>
                  <p className="renew-safe-hint">
                    探测、同步与试运行均为<strong>确定性 SSH 命令（不走 AI）</strong>，不会影响线上运行中的证书；
                    acme.sh 试运行仅执行 <code>--info</code> 查看续签配置，不使用 <code>--force</code>。
                  </p>
                  {!hosts.length && (
                    <Alert
                      type="info"
                      showIcon
                      style={{ marginBottom: 10 }}
                      message="尚未保存 SSH 主机，前往「SSH 终端」添加后即可一键探测与续期。"
                      action={<Button size="small" onClick={() => { onClose?.(); go?.('#/ssh'); }}>去添加</Button>}
                    />
                  )}

                  {probe && (
                    <div className="renew-probe-box">
                      <div className="renew-probe-tags">
                        <Tag color={probe.sudo_nopass ? 'success' : 'warning'}>
                          {probe.sudo_nopass ? 'sudo/root 就绪' : '需免密 sudo'}
                        </Tag>
                        {(probe.ecosystems || []).length > 0
                          ? probe.ecosystems.map((e) => <Tag key={e} color="blue">{ECO_LABEL[e] || e}</Tag>)
                          : <Tag>未检测到 ACME 工具</Tag>}
                        <Tag color={probe.has_timer ? 'success' : 'default'}>
                          {probe.has_timer ? '已有 Timer' : '无 Timer'}
                        </Tag>
                        <Tag color={probe.has_cron ? 'success' : 'default'}>
                          {probe.has_cron ? '已有 Cron' : '无 Cron'}
                        </Tag>
                      </div>
                      {(probe.certificates || []).length > 0 && (
                        <div className="renew-cert-list">
                          {probe.certificates.map((c) => (
                            <button
                              type="button"
                              key={`${c.client}-${c.name}`}
                              className={`renew-cert-item${certName === c.name ? ' on' : ''}`}
                              onClick={() => {
                                setClient(c.client);
                                setCertName(c.name);
                                if (c.cert_path) setCertPath(c.cert_path);
                              }}
                            >
                              <b>{c.name}</b>
                              <span>{c.client} · {(c.domains || []).slice(0, 3).join(', ')}{c.expiry ? ` · ${c.expiry}` : ''}</span>
                            </button>
                          ))}
                        </div>
                      )}
                    </div>
                  )}

                  <div className="renew-fields" style={{ marginTop: 10 }}>
                    <label>
                      证书工具
                      <Select value={client} onChange={setClient} options={CLIENT_OPTIONS} />
                    </label>
                    <label>
                      Web 服务
                      <Select value={service} onChange={setService} options={SERVICE_OPTIONS} />
                    </label>
                  </div>
                  <div className="renew-fields" style={{ marginTop: 10 }}>
                    <label>
                      Certificate Name / 域名
                      <Input value={certName} onChange={(e) => setCertName(e.target.value)} placeholder="example.com" />
                    </label>
                    <label>
                      源站证书路径（可选）
                      <Input value={certPath} onChange={(e) => setCertPath(e.target.value)} placeholder="/etc/letsencrypt/live/example.com/fullchain.pem" />
                    </label>
                  </div>

                  <div className="renew-action-row">
                    <Button loading={busy === 'save'} onClick={() => saveBind()}>保存配置</Button>
                    <Button loading={busy === 'dry'} disabled={!hostId} onClick={() => doRenew(true)}>
                      试运行 (--dry-run)
                    </Button>
                    <Button type="primary" icon={<SyncOutlined />} loading={busy === 'renew'} disabled={!hostId} onClick={() => doRenew(false)}>
                      一键续期并复核
                    </Button>
                    <Button icon={<RobotOutlined />} loading={busy === 'ai'} disabled={!hostId} onClick={runAiDiagnose}>
                      AI 一键排查
                    </Button>
                  </div>

                  {output && (
                    <div className={`renew-output ${output.skipped ? 'is-skip' : output.ok ? 'is-ok' : 'is-err'}`}>
                      <div className="renew-output-head">
                        {output.skipped ? <SafetyCertificateOutlined /> : output.ok ? <CheckCircleOutlined /> : <CloseCircleOutlined />} {output.title}
                      </div>
                      <pre>{output.text}</pre>
                    </div>
                  )}

                  <details style={{ marginTop: 14 }}>
                    <summary>手动复制命令（不绑定 SSH 时使用）</summary>
                    {fallbackPlan ? (
                      <>
                        <Command command={fallbackPlan.check} />
                        <Command command={fallbackPlan.dryRun} />
                        <Command command={fallbackPlan.deploy} />
                      </>
                    ) : <p>请输入合法的证书名称</p>}
                  </details>
                </div>
              ),
            },
            {
              key: 'ai',
              label: (
                <span>
                  AI 诊断
                  {(aiDiag?.text || sslCfg.last_ai_note) ? <Tag color="blue" style={{ marginLeft: 6, marginRight: 0, lineHeight: '16px', fontSize: 10 }}>已有</Tag> : null}
                </span>
              ),
              children: (
                <div className="renew-ai-tab">
                  <div className="renew-ai-toolbar">
                    <div className="renew-ai-stage">
                      <RobotOutlined />{' '}
                      <strong>{aiDiag?.stage || (sslCfg.last_ai_note ? `上次排查：${sslCfg.last_ai_at ? fmtTime(sslCfg.last_ai_at) : ''}` : '尚未执行 AI 排查')}</strong>
                    </div>
                    <div className="renew-ai-tools">
                      {(aiDiag?.text || sslCfg.last_ai_note) && (
                        <Button
                          size="small"
                          icon={<CopyOutlined />}
                          onClick={() => {
                            const txt = aiDiag?.text || sslCfg.last_ai_note || '';
                            navigator.clipboard.writeText(txt).then(
                              () => message.success('已复制诊断报告'),
                              () => message.warning('复制失败'),
                            );
                          }}
                        >
                          复制
                        </Button>
                      )}
                      <Button size="small" type="primary" loading={busy === 'ai'} disabled={!hostId} onClick={runAiDiagnose}>
                        {aiDiag?.text || sslCfg.last_ai_note ? '重新排查' : '开始排查'}
                      </Button>
                      <Button size="small" type="text" onClick={openSshManual}>
                        去终端
                      </Button>
                    </div>
                  </div>
                  {aiDiag?.error ? (
                    <Alert type="error" showIcon message="排查失败" description={aiDiag.error} />
                  ) : (aiDiag?.text || sslCfg.last_ai_note) ? (
                    <div className="renew-ai-report">
                      <Markdown text={aiDiag?.text || sslCfg.last_ai_note} />
                    </div>
                  ) : (
                    <div className="renew-ai-empty">
                      <RobotOutlined style={{ fontSize: 28, color: 'var(--text3)' }} />
                      <p>点击「开始排查」，系统将自动用已存 SSH 凭证只读采集证书、定时器与 Nginx 状态，直接生成诊断报告并保存。</p>
                    </div>
                  )}
                </div>
              ),
            },
            {
              key: 'auto',
              label: '自动回传与脚本',
              children: (
                <div>
                  <p>配置完成后，即使关闭日迹，服务器也会按 systemd timer / cron 独立续签；启用 Webhook 后还会主动把结果回传给日迹。</p>
                  <div className="renew-cb-card">
                    <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center' }}>
                      <strong><CloudSyncOutlined /> 主动 Webhook 回传</strong>
                      <Switch checked={cbEnabled} onChange={setCbEnabled} />
                    </div>
                    {cbEnabled && (
                      <>
                        <label className="renew-block-lbl">
                          回调地址（留空默认本机地址，公网服务器请填可访问地址/内网穿透）
                          <Input value={cbUrl} onChange={(e) => setCbUrl(e.target.value)} placeholder="https://your-tunnel/api/monitors/1/renew-callback" />
                        </label>
                        <div style={{ display: 'flex', gap: 8, alignItems: 'center', marginTop: 8, flexWrap: 'wrap' }}>
                          <Tag color={sslCfg.has_callback_token ? 'success' : 'default'}>
                            {sslCfg.has_callback_token ? 'Token 已加密保存' : '尚未生成 Token'}
                          </Tag>
                          <Button size="small" loading={busy === 'save'} onClick={() => saveBind({ rotate_token: true })}>
                            {sslCfg.has_callback_token ? '重置 Token' : '生成 Token'}
                          </Button>
                          <Button size="small" loading={busy === 'save'} onClick={() => saveBind()}>保存回调设置</Button>
                        </div>
                        {newToken && (
                          <Alert
                            type="warning"
                            showIcon
                            style={{ marginTop: 8 }}
                            message="新 Token（仅本次展示，关闭后不再显示明文）"
                            description={<Command command={newToken} label="已复制 Token" />}
                          />
                        )}
                      </>
                    )}
                  </div>

                  <h3>勾选要下发的配置步骤</h3>
                  <Checkbox.Group
                    value={applySteps}
                    onChange={setApplySteps}
                    options={[
                      { label: 'Deploy Hook（校验通过后重载服务 + 可选回传）', value: 'deploy_hook', disabled: client !== 'certbot' },
                      { label: 'Cron 定时续签（每天 03:17 / 15:17）', value: 'cron', disabled: !['certbot', 'acme.sh'].includes(client) },
                      { label: '下发后立即 --dry-run 验证', value: 'dry_run' },
                    ]}
                  />
                  {plan && (
                    <div style={{ marginTop: 10 }}>
                      {applySteps.includes('deploy_hook') && (
                        <><b>Hook：{plan.hook_path}</b><Command command={plan.hook_script} label="已复制脚本" /></>
                      )}
                      {applySteps.includes('cron') && (
                        <><b>Cron：{plan.cron_path}</b><Command command={plan.cron_line} label="已复制 Cron" /></>
                      )}
                    </div>
                  )}
                  <Button type="primary" danger loading={busy === 'apply'} disabled={!hostId || !applySteps.length} onClick={doApply}>
                    预览并下发到服务器
                  </Button>
                </div>
              ),
            },
            {
              key: 'history',
              label: `续签记录 (${history.length})`,
              children: (
                <div>
                  {!history.length ? (
                    <p>还没有续签记录。点击「试运行」「一键续期」或「同步状态」后会自动留痕。</p>
                  ) : (
                    <div className="renew-hist">
                      {history.map((h, i) => (
                        <div key={`${h.at}-${i}`} className={`renew-hist-row ${h.ok ? 'is-ok' : 'is-err'}`}>
                          <div className="renew-hist-top">
                            <Tag color={h.ok ? 'success' : 'error'} style={{ margin: 0 }}>
                              {KIND_LABEL[h.kind] || h.kind}
                            </Tag>
                            <span className="renew-hist-time">{fmtTime(h.at)}</span>
                          </div>
                          <div className="renew-hist-msg">{h.summary}</div>
                          {(h.source_expire > 0 || h.edge_expire > 0) && (
                            <div className="renew-hist-exp">
                              源站 {h.source_expire ? fmtDay(h.source_expire) : '—'} · 线上 {h.edge_expire ? fmtDay(h.edge_expire) : '—'}
                            </div>
                          )}
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              ),
            },
          ]}
        />
      </div>
    </Drawer>
  );
}
