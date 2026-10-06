import React from 'react';
import SshInfoCard from './SshInfoCard.jsx';
import SshSysCard from './SshSysCard.jsx';
import SshStatsCard from './SshStatsCard.jsx';

/* 坞「信息」页签的组合层：连接 / 系统信息（仪表）/ 连接统计。
   快捷命令与端口转发已独立成「命令」「转发」页签。 */
export default function SshSidePanel({
  host, sessionLabel, live, info, infoLoading,
  onRefreshInfo, sessionId, onEditHost, onDisconnect, onOpenForwards,
}) {
  return (
    <>
      <SshInfoCard
        host={host} sessionLabel={sessionLabel} live={live}
        onEditHost={onEditHost} onDisconnect={onDisconnect}
      />
      <SshSysCard
        live={live} info={info} infoLoading={infoLoading}
        onRefreshInfo={onRefreshInfo}
      />
      <SshStatsCard
        live={live} sessionId={sessionId} onOpenForwards={onOpenForwards}
      />
    </>
  );
}
