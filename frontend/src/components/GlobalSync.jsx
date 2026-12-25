import React, { useCallback, useEffect, useRef, useState } from 'react';
import { App as AntApp, Badge, Button, Dropdown, Progress } from 'antd';
import {
  CheckCircleOutlined, CloudDownloadOutlined, CloudSyncOutlined,
  CloudUploadOutlined, ExclamationCircleOutlined, LoadingOutlined,
  SettingOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import { fmtTime } from '../lib/util.js';

/* 顶栏常驻的全局云同步入口（右上角，紧挨设置）。
   同步不再只属于笔记页：任何页面都能从这里上传 / 拉取，并看到进度。
   后台自动同步也在轮询里；完成后派发 vigil-sync-done，页面各自决定刷新什么。
   原来的「动态岛」只在同步时出现，没法发起同步，已由本组件取代。 */

const ACTIVE_POLL_MS = 1000;
const PANEL_POLL_MS = 3000;
const IDLE_POLL_MS = 30000;
const HIDDEN_POLL_MS = 60000;
const FRESH_MS = 9000;
const DONE_EVENT = 'vigil-sync-done';
const KIND_TEXT = { push: '上传', pull: '拉取', download: '补拉附件', upload: '上传附件' };

export default function GlobalSync({ go }) {
  const { message } = AntApp.useApp();
  const [st, setSt] = useState(null);
  const [statusError, setStatusError] = useState('');
  const [open, setOpen] = useState(false);
  const [busy, setBusy] = useState(null);      // 'push' | 'pull'：本次点击发起的任务
  const aliveRef = useRef(true);
  const doneStampRef = useRef('');
  const hasStatusRef = useRef(false);

  useEffect(() => {
    aliveRef.current = true;
    return () => { aliveRef.current = false; };
  }, []);

  const applyStatus = useCallback((next) => {
    if (!aliveRef.current) return;
    setSt(next);
    const firstStatus = !hasStatusRef.current;
    hasStatusRef.current = true;
    const p = next?.progress || {};
    if (p.status !== 'done' || !p.updated_at) return;
    // 同一轮完成只广播一次（手动轮询与顶部定时轮询都会看到它）
    const stamp = `${p.kind || ''}|${p.updated_at}|${p.message || ''}`;
    if (stamp === doneStampRef.current) return;
    doneStampRef.current = stamp;
    // 空闲轮询可能晚于提示时效，后续发现的新结果仍要通知订阅页刷新。
    if (firstStatus && Date.now() - p.updated_at > FRESH_MS) return;
    window.dispatchEvent(new CustomEvent(DONE_EVENT, {
      detail: { kind: p.kind || '', status: 'done', message: p.message || '' },
    }));
  }, []);

  useEffect(() => {
    if (busy) return undefined;
    let disposed = false;
    let fetching = false;
    let timer;
    const poll = async () => {
      if (fetching || disposed) return;
      window.clearTimeout(timer);
      fetching = true;
      let delay = document.hidden ? HIDDEN_POLL_MS : open ? PANEL_POLL_MS : IDLE_POLL_MS;
      try {
        const next = await api('GET', '/api/sync/status');
        if (disposed) return;
        applyStatus(next);
        setStatusError('');
        const progress = next?.progress || {};
        if (!document.hidden && progress.status === 'running') delay = ACTIVE_POLL_MS;
        const age = Date.now() - (progress.updated_at || 0);
        if (!document.hidden && age >= 0 && age < FRESH_MS) delay = Math.min(delay, FRESH_MS - age + 1);
      } catch (error) {
        if (!disposed) setStatusError(error.message || '无法读取同步状态');
      } finally {
        fetching = false;
        if (!disposed) timer = window.setTimeout(poll, delay);
      }
    };
    const onVisibility = () => { if (!document.hidden) poll(); };
    poll();
    document.addEventListener('visibilitychange', onVisibility);
    return () => {
      disposed = true;
      window.clearTimeout(timer);
      document.removeEventListener('visibilitychange', onVisibility);
    };
  }, [applyStatus, busy, open]);

  const on = !!(st?.enabled && st?.configured);
  const p = st?.progress || {};
  const running = p.status === 'running' || !!busy;
  const percent = Math.max(0, Math.min(100, Number(p.percent) || 0));
  const fresh = (p.updated_at || 0) > Date.now() - FRESH_MS;
  const justDone = p.status === 'done' && fresh;
  const justError = (p.status === 'error' || p.status === 'stale') && fresh;
  const pending = (st?.blob_states?.to_upload || 0) + (st?.blob_states?.to_download || 0);
  const dirty = !!st?.dirty;
  const showDot = on && !running && !justDone && !justError && (dirty || pending > 0);
  const kindText = KIND_TEXT[p.kind] || '同步';

  const waitDone = useCallback(async () => {
    // 长任务可能有大量附件；最多等 10 分钟，之后留给后台收尾
    for (let i = 0; i < 600; i += 1) {
      await new Promise((resolve) => setTimeout(resolve, 1000));
      if (!aliveRef.current) return null;
      try {
        const s = await api('GET', '/api/sync/status');
        applyStatus(s);
        setStatusError('');
        if (s.progress?.status === 'running') continue;
        if (s.progress?.status === 'done') {
          message.success(s.progress.message || '同步完成');
        } else {
          message.error(`同步失败：${s.progress?.message || s.last_error || '未知错误'}`);
        }
        return s;
      } catch (e) { setStatusError(e.message || '无法读取同步状态'); }
    }
    message.warning('同步仍在进行，可稍后打开云同步查看结果');
    return null;
  }, [applyStatus, message]);

  const run = useCallback(async (kind) => {
    if (busy || running) return;
    setBusy(kind);
    try {
      const r = await api('POST', `/api/sync/${kind}`);
      if (r.queued === false) {
        message.info(r.message || '已有同步任务在进行');
        setBusy(null);
        return;
      }
      message.success(kind === 'push' ? '已开始上传' : '已开始拉取');
      await waitDone();
    } catch (e) {
      message.error(e.message || '同步失败');
    }
    if (aliveRef.current) setBusy(null);
  }, [busy, running, message, waitDone]);

  useEffect(() => {
    const onTrigger = (e) => {
      const kind = e?.detail?.kind === 'pull' ? 'pull' : 'push';
      if (!on) {
        message.info('尚未配置或启用云同步，正在打开同步设置');
        go('#/settings?section=sync');
        return;
      }
      run(kind);
    };
    window.addEventListener('vigil-trigger-sync', onTrigger);
    return () => window.removeEventListener('vigil-trigger-sync', onTrigger);
  }, [on, run, message, go]);

  const goSettings = () => {
    setOpen(false);
    go('#/settings?section=sync');
  };

  const tip = statusError ? `无法读取云同步状态：${statusError}`
    : !st ? '云同步'
    : !on ? (st.configured ? '云同步未启用：点击查看设置' : '云同步未配置：点击查看设置')
      : running ? `正在${kindText}${p.status === 'running' && percent ? ` ${percent}%` : ''}`
        : justDone ? '同步完成'
          : (justError || st.last_error) ? `同步失败：${st.last_error || p.message || '未知错误'}`
            : `云同步 · ${dirty || pending ? '有内容待上传或下载' : '本机无待上传改动'} · 点击上传或拉取`;

  const icon = statusError ? <ExclamationCircleOutlined /> : running ? <LoadingOutlined spin />
    : justDone ? <CheckCircleOutlined />
      : justError ? <ExclamationCircleOutlined />
        : <CloudSyncOutlined />;
  const tone = statusError ? ' err' : justDone ? ' ok' : justError ? ' err' : on ? ' on' : '';

  const panel = (
    <div className="card global-sync-pop" role="dialog" aria-label="云同步">
      {statusError && <div className="gs-hint" role="alert">无法读取同步状态：{statusError}，正在重试。</div>}
      <div className="gs-head">
        <span className="gs-title"><CloudSyncOutlined /> 云同步</span>
        <span className={`gs-state${on ? ' on' : ''}${justError || st?.last_error ? ' err' : ''}`}>
          {!st ? '读取中' : running ? '同步中'
            : !on ? (st.configured ? '未启用' : '未配置')
              : justError ? '失败' : st.last_error ? '上次失败'
                : (dirty || pending) ? '待同步' : '已就绪'}
        </span>
      </div>

      {!st ? (
        <div className="gs-hint">正在读取云同步状态…</div>
      ) : !on ? (
        <>
          <div className="gs-hint">
            {st?.configured
              ? '云同步已配置，但当前没有启用。启用后笔记、附件、收藏与倒数日会跨设备同步。'
              : '还没有配置云同步。到设置里填写 OSS 桶与 AccessKey 后，笔记、附件、收藏与倒数日会跨设备同步。'}
          </div>
          <div className="gs-actions">
            <Button size="small" type="primary" icon={<SettingOutlined />} onClick={goSettings}>
              去设置
            </Button>
          </div>
        </>
      ) : (
        <>
          <div className="gs-rows">
            <div className="gs-row"><span>最近上传</span><b>{fmtTime(st.last_push_at)}</b></div>
            <div className="gs-row"><span>最近拉取</span><b>{fmtTime(st.last_pull_at)}</b></div>
            {pending > 0 && (
              <div className="gs-row">
                <span>附件待处理</span>
                <b>待传 {st.blob_states?.to_upload || 0} · 待拉 {st.blob_states?.to_download || 0}</b>
              </div>
            )}
            {dirty && !running && (
              <div className="gs-row"><span>本机改动</span><b>有内容待上传</b></div>
            )}
            {st.last_error && !running && (
              <div className="gs-row err">
                <span>上次错误</span><b title={st.last_error}>{st.last_error}</b>
              </div>
            )}
          </div>

          {running && (
            <div className="gs-progress">
              <Progress percent={p.status === 'running' ? percent : 0} size="small" status="active" />
              <div className="gs-msg">
                {p.status === 'running'
                  ? (p.message || `${kindText}中…`)
                  : (busy === 'push' ? '正在准备上传…' : '正在准备拉取…')}
              </div>
            </div>
          )}
          {!running && (justDone || justError) && p.message && (
            <div className={`gs-msg${justError ? ' err' : ''}`}>{p.message}</div>
          )}

          <div className="gs-actions">
            <Button
              size="small" type="primary" icon={<CloudDownloadOutlined />}
              loading={busy === 'pull'} disabled={running || busy === 'push'}
              onClick={() => run('pull')}
            >
              立即拉取
            </Button>
            <Button
              size="small" icon={<CloudUploadOutlined />}
              loading={busy === 'push'} disabled={running || busy === 'pull'}
              onClick={() => run('push')}
            >
              立即上传
            </Button>
            <Button size="small" type="text" icon={<SettingOutlined />} onClick={goSettings}>
              设置
            </Button>
          </div>
        </>
      )}
    </div>
  );

  return (
    <Dropdown
      trigger={['click']}
      placement="bottomRight"
      open={open}
      onOpenChange={(v) => { setOpen(v); if (v) load(); }}
      dropdownRender={() => panel}
    >
      <button
        type="button"
        className={`top-ico global-sync-ico${tone}`}
        aria-label="云同步"
        aria-haspopup="dialog"
        aria-expanded={open}
        title={tip}
      >
        <Badge dot={showDot} color="var(--orange)" offset={[2, 4]}>
          {icon}
        </Badge>
      </button>
    </Dropdown>
  );
}
