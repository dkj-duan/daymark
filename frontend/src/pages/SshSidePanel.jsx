import React from 'react';
import SshInfoCard from './SshInfoCard.jsx';
import SshSysCard from './SshSysCard.jsx';
import SshStatsCard from './SshStatsCard.jsx';

/* 坞「信息」页签的组合层：连接 / 系统信息（仪表）/ 连接统计三卡并排。
   容器与服务、文件、快捷命令、端口转发各有独立页签，不在信息页重复占位。 */
export default function SshSidePanel({
  host, sessionLabel, live, info, infoLoading,
  onRefreshInfo, sessionId, onEditHost, onDisconnect, onOpenForwards,
  go, onProjectLinksChanged,
}) {
  return (
    <div className="ssh-pcards">
      <SshInfoCard
        host={host} sessionLabel={sessionLabel} live={live}
        onEditHost={onEditHost} onDisconnect={onDisconnect}
        go={go} onProjectLinksChanged={onProjectLinksChanged}
      />
      <SshSysCard
        live={live} info={info} infoLoading={infoLoading}
        onRefreshInfo={onRefreshInfo}
      />
      <SshStatsCard
        live={live} sessionId={sessionId} onOpenForwards={onOpenForwards}
      />
    </div>
  );
}
