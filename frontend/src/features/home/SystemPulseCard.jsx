import React from 'react';
import {
  ArrowRightOutlined,
  CameraOutlined,
  CloudServerOutlined,
  CodeOutlined,
  EditOutlined,
  FolderOpenOutlined,
  GithubOutlined,
  SnippetsOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';

const QUICK_TOOLS = [
  { key: 'notes', label: '笔记', hash: '#/notes', icon: EditOutlined },
  { key: 'screenshot', label: '截图', hash: '#/screenshot', icon: CameraOutlined },
  { key: 'files', label: '文件', hash: '#/files', icon: FolderOpenOutlined },
  { key: 'git', label: '仓库', hash: '#/git', icon: GithubOutlined },
  { key: 'clipboard', label: '剪贴板', hash: '#/clipboard', icon: SnippetsOutlined },
];

export default function SystemPulseCard({
  hasAlert,
  alertCount,
  monitors = {},
  autoSummary = { total: 0, enabled: 0, failed: 0, failedNames: [] },
  sshHosts = [],
  go,
}) {
  const siteValue = hasAlert
    ? `${alertCount} 告警`
    : `${monitors.up ?? 0}/${monitors.total ?? 0}`;
  const siteSub = hasAlert ? '点击排查异常站点' : (monitors.total ? '全部运行正常' : '暂未添加监控');

  const autoHasFail = autoSummary.failed > 0;
  const autoValue = autoHasFail
    ? `${autoSummary.failed} 失败`
    : `${autoSummary.enabled}/${autoSummary.total}`;
  const autoSub = autoHasFail
    ? `最近异常：${autoSummary.failedNames[0] || '查看运行记录'}`
    : (autoSummary.total ? '最近运行正常' : '暂无自动化任务');

  const sshPreview = sshHosts.slice(0, 3);

  return (
    <section className="hm-panel hm-pulse hm-enter" style={{ '--d': '95ms' }}>
      <div className="hm-panel-head">
        <h2><CloudServerOutlined /> 系统脉搏</h2>
        <button type="button" className="hm-link" onClick={() => go('#/sites')}>
          监控 <ArrowRightOutlined />
        </button>
      </div>

      <div className="hm6-pulse-list">
        <button
          type="button"
          className={`hm6-pulse-row${hasAlert ? ' is-warn' : ''}`}
          onClick={() => go('#/sites')}
        >
          <span className={`hm6-pulse-ico${hasAlert ? ' is-red' : ' is-green'}`}>
            <CloudServerOutlined />
          </span>
          <span className="hm6-pulse-meta">
            <b>站点监控</b>
            <span>{siteSub}</span>
          </span>
          <strong className={hasAlert ? 'bad' : 'ok'}>{siteValue}</strong>
        </button>

        <button
          type="button"
          className={`hm6-pulse-row${autoHasFail ? ' is-warn' : ''}`}
          onClick={() => go('#/auto')}
        >
          <span className={`hm6-pulse-ico${autoHasFail ? ' is-red' : ' is-blue'}`}>
            <ThunderboltOutlined />
          </span>
          <span className="hm6-pulse-meta">
            <b>自动化流程</b>
            <span>{autoSub}</span>
          </span>
          <strong className={autoHasFail ? 'bad' : ''}>{autoValue}</strong>
        </button>

        <div className="hm6-pulse-ssh">
          <button
            type="button"
            className="hm6-pulse-row"
            onClick={() => go('#/ssh')}
          >
            <span className="hm6-pulse-ico is-purple">
              <CodeOutlined />
            </span>
            <span className="hm6-pulse-meta">
              <b>SSH 工作台</b>
              <span>{sshHosts.length ? `${sshHosts.length} 台主机已保存` : '配置主机后一键直连'}</span>
            </span>
            <strong>{sshHosts.length}</strong>
          </button>
          {sshPreview.length > 0 && (
            <div className="hm6-ssh-chips">
              {sshPreview.map((h) => (
                <button
                  key={h.id}
                  type="button"
                  className={`hm6-ssh-chip${h.env === 'prod' ? ' is-prod' : ''}`}
                  title={`${h.name} (${h.host})`}
                  onClick={() => go('#/ssh')}
                >
                  <i className="hm6-ssh-dot" aria-hidden="true" />
                  <span>{h.name || h.host}</span>
                </button>
              ))}
            </div>
          )}
        </div>
      </div>

      <div className="hm6-tools">
        {QUICK_TOOLS.map((t) => {
          const Icon = t.icon;
          return (
            <button
              key={t.key}
              type="button"
              className="hm6-tool"
              onClick={() => go(t.hash)}
            >
              <Icon />
              <span>{t.label}</span>
            </button>
          );
        })}
      </div>
    </section>
  );
}
