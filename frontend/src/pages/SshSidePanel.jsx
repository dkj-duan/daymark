import React from 'react';
import SshInfoCard from './SshInfoCard.jsx';
import SshSysCard from './SshSysCard.jsx';
import SshStatsCard from './SshStatsCard.jsx';
import SshServicesCard from '../features/ssh/SshServicesCard.jsx';

/* 坞「信息」页签的组合层：连接 / 系统信息（仪表）/ 连接统计 / Docker 与 Systemd 服务状态卡。
   快捷命令、端口转发与完整服务列表亦有独立页签。
   底坞是全宽面板：前三张卡并排，容器与服务卡占底部通栏以便扫视状态与操作。 */
export default function SshSidePanel({
  host, sessionLabel, live, info, infoLoading,
  onRefreshInfo, sessionId, onEditHost, onDisconnect, onOpenForwards,
  onOpenServices, onAskAi, go, onProjectLinksChanged,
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
      <SshServicesCard
        live={live} sessionId={sessionId} compact
        onOpenFull={onOpenServices} onAskAi={onAskAi}
      />
    </div>
  );
}
