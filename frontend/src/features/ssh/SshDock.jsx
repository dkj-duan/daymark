import React from 'react';
import { Button } from 'antd';
import {
  AimOutlined, CloseOutlined, CompressOutlined, DownloadOutlined, ExpandOutlined,
  FileSearchOutlined, RobotOutlined, SearchOutlined, SwapOutlined,
} from '@ant-design/icons';
import SshSidePanel from '../../pages/SshSidePanel.jsx';
import SshServicesCard from './SshServicesCard.jsx';
import SshSftpPanel from '../../pages/SshSftpPanel.jsx';
import SshSnipCard from '../../pages/SshSnipCard.jsx';
import SshForwardCard from '../../pages/SshForwardCard.jsx';

/**
 * SSH 底部通栏坞：拖拽调高 + 页签栏（信息/服务/文件/命令/转发）+ 上下文操作 + 面板体。
 */
export default function SshDock({
  dockDragging,
  dockOpen,
  setDockOpen,
  sessionsLength,
  dockH,
  onDockResizeStart,
  tabIndRef,
  tabBtnRefs,
  dockTabs,
  dockTab,
  openDock,
  activeSess,
  activeId,
  live,
  hosts,
  belongsToHost,
  info,
  infoLoading,
  loadInfo,
  openHostModal,
  closeSession,
  go,
  loadSshProjectLinks,
  askAiFromOps,
  sftpList,
  sftpBusy,
  sftpError,
  sftpDrag,
  setSftpDrag,
  sftpSelectedEntries,
  setSftpSelectedEntries,
  sftpDownload,
  sftpUploadFiles,
  sftpUploadFolder,
  analyzeFile,
  expanded,
  setFilesExpanded,
  directoryHistory,
  loadSftp,
  refreshSftp,
  onSftpDropPaths,
  setEditingFile,
  allSnips,
  sendSnip,
  onDispatchSnip,
  setSnipForm,
  deleteSnip,
  followCwd,
  onToggleFollowCwd,
  onFollowCwdNow,
  onCrossHost,
  onTailFile,
  onRemoteSearch,
  otherLiveCount = 0,
}) {
  return (
    <aside
      className={`ssh-panel${dockDragging ? ' dragging' : ''}`}
      style={dockOpen && sessionsLength ? { height: dockH } : undefined}
    >
      <div
        className="ssh-dock-resizer"
        role="separator"
        aria-orientation="horizontal"
        title="拖动调整高度"
        onMouseDown={onDockResizeStart}
      />
      <div className="ssh-dock-head">
        <div className="ssh-dock-tabs" role="tablist">
          <span className="ssh-dock-ind" ref={tabIndRef} aria-hidden />
          {dockTabs.map((t) => (
            <button
              key={t.key}
              type="button"
              role="tab"
              aria-selected={dockTab === t.key}
              ref={(n) => { tabBtnRefs.current[t.key] = n; }}
              className={dockTab === t.key ? 'on' : ''}
              onClick={() => openDock(t.key)}
            >
              {t.label}
            </button>
          ))}
        </div>
        {dockTab === 'sftp' && dockOpen && activeSess && (
          <div className="sf-context">
            <span className="sf-count">
              {sftpSelectedEntries.length
                ? `已选 ${sftpSelectedEntries.length} 项`
                : `${sftpList?.entries?.length ?? 0} 项`}
            </span>
            <Button
              type="text"
              size="small"
              icon={<AimOutlined />}
              className={followCwd ? 'is-active-tool' : ''}
              title={followCwd ? '已开启自动跟随终端 cwd（点击关闭，双击立即跳转）' : '跟随终端当前工作目录（点击开启自动跟随）'}
              disabled={!live || sftpBusy}
              onClick={onToggleFollowCwd}
              onDoubleClick={onFollowCwdNow}
            >
              {followCwd ? '跟随中' : '跟随终端'}
            </Button>
            <Button
              type="text"
              size="small"
              icon={<SearchOutlined />}
              title="在远端当前目录下按文件名或内容搜索（只读）"
              disabled={!live || sftpBusy}
              onClick={() => onRemoteSearch?.()}
            >
              搜远端
            </Button>
            <Button
              type="text"
              size="small"
              icon={<FileSearchOutlined />}
              title="对选中文件开启实时日志尾随（tail -f）"
              disabled={!live || sftpBusy || sftpSelectedEntries.length !== 1 || sftpSelectedEntries[0].is_dir}
              onClick={() => onTailFile?.(sftpSelectedEntries[0])}
            >
              尾随日志
            </Button>
            <Button
              type="text"
              size="small"
              icon={<SwapOutlined />}
              title={otherLiveCount > 0 ? '与另一台已连接主机对比配置或直传文件' : '需同时连接至少两台主机'}
              disabled={!live || sftpBusy || sftpSelectedEntries.length !== 1 || sftpSelectedEntries[0].is_dir || otherLiveCount < 1}
              onClick={() => onCrossHost?.(sftpSelectedEntries[0])}
            >
              跨机
            </Button>
            <Button
              type="text"
              size="small"
              icon={<DownloadOutlined />}
              aria-label="下载所选"
              title="下载所选"
              disabled={!live || sftpBusy || !sftpSelectedEntries.length}
              onClick={() => sftpDownload(sftpSelectedEntries)}
            >
              下载
            </Button>
            <Button
              type="text"
              size="small"
              icon={<RobotOutlined />}
              aria-label="AI 解读文件"
              title="预览并解读单个文件"
              disabled={!live || sftpBusy || sftpSelectedEntries.length !== 1 || sftpSelectedEntries[0].is_dir}
              onClick={() => analyzeFile(sftpSelectedEntries[0])}
            >
              AI 解读
            </Button>
            <Button
              size="small"
              type="text"
              icon={expanded ? <CompressOutlined /> : <ExpandOutlined />}
              onClick={() => setFilesExpanded(!expanded)}
              title={expanded ? '还原文件面板' : '放大文件面板'}
              aria-label={expanded ? '还原文件面板' : '放大文件面板'}
            />
          </div>
        )}
        <Button
          size="small"
          type="text"
          icon={<CloseOutlined />}
          aria-label="收起面板"
          onClick={() => setDockOpen(false)}
          title="收起面板（页签栏保留，点页签重新展开）"
        />
      </div>
      <div className="ssh-dock-body ssh-scroll">
        <div key={dockTab} className="ssh-dock-pane">
          {['info', 'svc', 'sftp', 'fwd'].includes(dockTab) && !activeSess && (
            <div className="ssh-dock-empty">
              未连接：点上方 <b>＋</b> 选择主机连接<br />
              连接后这里显示{dockTab === 'info' ? '服务器信息'
                : dockTab === 'svc' ? 'Docker 容器与 Systemd 服务'
                  : dockTab === 'sftp' ? '文件互传' : '端口转发'}
            </div>
          )}
          {dockTab === 'info' && activeSess && (
            <SshSidePanel
              host={hosts.find((h) => belongsToHost(activeSess, h))}
              sessionLabel={live ? activeSess?.label || '' : ''}
              live={live}
              info={info}
              infoLoading={infoLoading}
              onRefreshInfo={() => loadInfo(activeId, true)}
              sessionId={activeId}
              onEditHost={() => {
                const h = hosts.find((x) => belongsToHost(activeSess, x));
                if (h) openHostModal(h);
              }}
              onDisconnect={() => closeSession(activeId)}
              onOpenForwards={() => openDock('fwd')}
              go={go}
              onProjectLinksChanged={loadSshProjectLinks}
            />
          )}
          {dockTab === 'svc' && activeSess && (
            <SshServicesCard
              key={activeId}
              live={live}
              sessionId={activeId}
              compact={false}
              onAskAi={askAiFromOps}
            />
          )}
          {dockTab === 'sftp' && activeSess && (
            <SshSftpPanel
              key={activeId}
              list={sftpList}
              busy={sftpBusy}
              error={sftpError}
              connected={live}
              sessionId={activeId}
              hostKey={activeSess.host_key}
              history={directoryHistory}
              onAnalyze={analyzeFile}
              onUploadFiles={sftpUploadFiles}
              onUploadFolder={sftpUploadFolder}
              onNavigate={(path, step) => loadSftp(activeId, path, step)}
              onReload={() => refreshSftp(activeId)}
              onDropPaths={onSftpDropPaths}
              onSelectionChange={setSftpSelectedEntries}
              dragOver={sftpDrag}
              onDragStateChange={setSftpDrag}
              onDownload={sftpDownload}
              onEditFile={(file) => setEditingFile({ ...file, sessionId: activeId })}
            />
          )}
          {dockTab === 'cmds' && (
            <SshSnipCard
              snips={allSnips}
              live={live}
              onSendSnip={sendSnip}
              onDispatchSnip={onDispatchSnip}
              onEditSnip={setSnipForm}
              onDeleteSnip={deleteSnip}
              onNewSnip={() => setSnipForm({ name: '', command: '' })}
            />
          )}
          {dockTab === 'fwd' && activeSess && (
            <SshForwardCard
              hostKey={activeSess?.host_key || ''}
              sessionId={activeId}
              live={live}
            />
          )}
        </div>
      </div>
    </aside>
  );
}
