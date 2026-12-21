import React from 'react';
import {
  CameraOutlined, EditOutlined, FolderOpenOutlined, GithubOutlined, SnippetsOutlined,
} from '@ant-design/icons';

const QUICK_TOOLS = [
  { key: 'notes', label: '笔记', hash: '#/notes', icon: EditOutlined },
  { key: 'screenshot', label: '截图', hash: '#/screenshot', icon: CameraOutlined },
  { key: 'files', label: '文件', hash: '#/files', icon: FolderOpenOutlined },
  { key: 'git', label: '仓库', hash: '#/git', icon: GithubOutlined },
  { key: 'clipboard', label: '剪贴板', hash: '#/clipboard', icon: SnippetsOutlined },
];

export default function StatusToolsCard({
  hasAlert,
  alertCount,
  monitors,
  todayCount,
  incidentsWeek,
  weekGit,
  go,
}) {
  return (
    <section className="hm-panel hm-status hm-enter" style={{ '--d': '195ms' }}>
      <div className="hm-metrics">
        <button type="button" className="hm-metric" onClick={() => go('#/sites')}>
          <span className="k">服务</span>
          <strong className={hasAlert ? 'bad' : 'ok'}>
            {hasAlert ? `${alertCount} 告警` : `${monitors.up ?? 0}/${monitors.total ?? 0}`}
          </strong>
        </button>
        <button type="button" className="hm-metric" onClick={() => go('#/records?tab=daily')}>
          <span className="k">今日</span>
          <strong className="c-blue">{todayCount}</strong>
        </button>
        <button type="button" className="hm-metric" onClick={() => go('#/sites')}>
          <span className="k">故障</span>
          <strong className={incidentsWeek ? 'bad' : ''}>{incidentsWeek}</strong>
        </button>
        <button type="button" className="hm-metric" onClick={() => go('#/git')}>
          <span className="k">提交</span>
          <strong className="c-orange">{weekGit ?? '—'}</strong>
        </button>
      </div>

      <div className="hm-tools">
        {QUICK_TOOLS.map((t) => {
          const Icon = t.icon;
          return (
            <button
              key={t.key}
              type="button"
              className="hm-tool"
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
