import React from 'react';
import { Button } from 'antd';

/**
 * SSH 页面底部状态条与当前会话报错 AI 分析提示条。
 */
export function SshStatusBar({
  live,
  activeSess,
  activeName,
  dockTab,
  sftpList,
  hostsCount,
  sessionsCount,
  expanded,
}) {
  return (
    <div className="ssh-statusbar">
      <i className={`sb-dot${live ? ' on' : ''}`} />
      <span className="sb-name">
        {activeSess
          ? `${activeName}${activeSess.closed ? '（已断开）' : ''}`
          : '未连接'}
      </span>
      <span className="sb-sep">·</span>
      <span className="sb-path" title={dockTab === 'sftp' && activeSess ? (sftpList?.path || '') : ''}>
        {dockTab === 'sftp' && activeSess
          ? (sftpList?.path || '/')
          : `${hostsCount} 台主机`}
      </span>
      <span className="sb-spacer" />
      {dockTab === 'sftp' && activeSess && sftpList?.entries?.length
        ? <span className="sb-meta">{sftpList.entries.length} 项</span>
        : null}
      {sessionsCount > 1 && <span className="sb-hint"><kbd>Alt</kbd> + <kbd>1–9</kbd> 切换会话</span>}
      {!expanded && <span className="sb-hint"><kbd>Ctrl</kbd>+<kbd>Shift</kbd>+<kbd>F</kbd> 查找</span>}
    </div>
  );
}

export function SshErrorAlert({ errAlert, aiOpen, onAnalyze, onDismiss }) {
  if (!errAlert) return null;
  return (
    <div className={`ssh-ai-alert${aiOpen ? ' shift' : ''}`}>
      <span className="txt">
        发现报错，要 AI 分析吗？<em>{errAlert.text}</em>
      </span>
      <Button size="small" type="primary" onClick={onAnalyze}>
        分析
      </Button>
      <Button size="small" type="text" onClick={onDismiss}>忽略</Button>
    </div>
  );
}
