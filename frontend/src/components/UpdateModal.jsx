import React from 'react';
import { App as AntApp, Button, Dropdown, Modal, Progress, Tag } from 'antd';
import {
  CheckCircleOutlined, CloudDownloadOutlined, DownOutlined, ExclamationCircleOutlined,
  FolderOpenOutlined, LinkOutlined, PauseCircleOutlined, ReloadOutlined,
  RocketOutlined, SyncOutlined,
} from '@ant-design/icons';
import {
  CHANNEL_LABEL,
  PACK_MODE_LABEL,
  cancelUpdateDownload,
  checkAppUpdate,
  closeUpdateModal,
  fmtBytesShort,
  fmtEta,
  fmtSpeed,
  installAppUpdate,
  openInstallerFolder,
  skipUpdateVersion,
  startUpdateDownload,
  useUpdater,
} from '../lib/updaterStore.js';
import '../styles/updater.css';

function fmtCheckTime(ms) {
  if (!ms) return '';
  try {
    const d = new Date(ms);
    const pad = (n) => String(n).padStart(2, '0');
    return `${pad(d.getHours())}:${pad(d.getMinutes())}`;
  } catch {
    return '';
  }
}

export default function UpdateModal({ go }) {
  const { message } = AntApp.useApp();
  const st = useUpdater();
  const { last_check: info, download: dl, checking, checkError, modalOpen, installing } = st;

  const hasUpdate = !!info?.has_update;
  const isDownloading = dl?.status === 'downloading';
  const isReady = dl?.status === 'done' && !!dl?.path;
  const isCancelled = dl?.status === 'cancelled';
  const isError = dl?.status === 'error';
  const isInstalling = installing || dl?.status === 'installing';
  const canResume = isCancelled && (dl?.downloaded || 0) > 0;
  const canDownload = hasUpdate && !!info?.url && !!info?.sha256;

  const packLabel = PACK_MODE_LABEL[st.pack_mode] || st.pack_mode_label || '源码运行';
  const chLabel = CHANNEL_LABEL[st.channel] || st.channel || '精简版';
  const defaultMode = st.config?.install_mode === 'wizard' ? 'wizard' : 'silent';

  const onDownload = async () => {
    try {
      await startUpdateDownload();
    } catch (e) {
      message.error(e.message || '启动下载失败');
    }
  };

  const onCancelDownload = async () => {
    try {
      await cancelUpdateDownload();
      message.info('已暂停下载，下次将继续断点续传');
    } catch (e) {
      message.error(e.message || '取消下载失败');
    }
  };

  const onInstall = async (mode) => {
    const useMode = mode || defaultMode;
    try {
      await installAppUpdate(useMode);
      message.loading({
        content: useMode === 'silent'
          ? '正在退出并静默安装更新，完成后将自动重启日迹…'
          : '正在退出并打开安装向导…',
        duration: 0,
      });
    } catch (e) {
      message.error(e.message || '启动安装失败');
    }
  };

  const onSkip = async () => {
    if (!info?.latest) return;
    try {
      await skipUpdateVersion(info.latest);
      message.success(`已跳过 v${info.latest} 提醒，仍可随时在「关于」页手动更新`);
      closeUpdateModal();
    } catch (e) {
      message.error(e.message || '操作失败');
    }
  };

  const onOpenFolder = async () => {
    try {
      await openInstallerFolder();
    } catch (e) {
      message.error(e.message || '打开目录失败');
    }
  };

  let headerTitle = '检查应用更新';
  let headerIcon = <SyncOutlined spin={checking} />;
  let tone = 'neutral';
  if (checking) {
    headerTitle = '正在检查新版本…';
    tone = 'info';
  } else if (checkError) {
    headerTitle = '检查更新失败';
    headerIcon = <ExclamationCircleOutlined />;
    tone = 'error';
  } else if (isInstalling) {
    headerTitle = `正在升级至 v${dl?.version || info?.latest || ''}`;
    headerIcon = <SyncOutlined spin />;
    tone = 'ready';
  } else if (isReady) {
    headerTitle = `v${dl?.version || info?.latest} 已下载就绪`;
    headerIcon = <RocketOutlined />;
    tone = 'ready';
  } else if (isDownloading) {
    headerTitle = `正在下载 v${dl?.version || info?.latest}`;
    headerIcon = <CloudDownloadOutlined />;
    tone = 'info';
  } else if (hasUpdate) {
    headerTitle = `发现新版本 v${info.latest}`;
    headerIcon = <RocketOutlined />;
    tone = 'info';
  } else if (info) {
    headerTitle = '当前已是最新版本';
    headerIcon = <CheckCircleOutlined />;
    tone = 'ok';
  }

  const installMenuItems = [
    {
      key: defaultMode === 'silent' ? 'wizard' : 'silent',
      label: defaultMode === 'silent' ? '用安装向导手动安装' : '静默覆盖升级（推荐）',
    },
    { key: 'folder', label: '在资源管理器中显示安装包', icon: <FolderOpenOutlined /> },
  ];

  const onInstallMenu = ({ key }) => {
    if (key === 'folder') onOpenFolder();
    else onInstall(key);
  };

  return (
    <Modal
      open={modalOpen}
      onCancel={closeUpdateModal}
      footer={null}
      width={500}
      centered
      destroyOnClose={false}
      className="upd-modal"
      title={null}
    >
      <div className="upd-body">
        <div className={`upd-head tone-${tone}`}>
          <div className="upd-head-ico">{headerIcon}</div>
          <div className="upd-head-txt">
            <div className="upd-head-title">{headerTitle}</div>
            <div className="upd-head-sub">
              <span>当前 v{st.current || '…'}</span>
              <span className="upd-dot">·</span>
              <span>{packLabel}</span>
              <span className="upd-dot">·</span>
              <span>通道：{chLabel}{st.config?.include_prerelease ? '（含 Beta）' : ''}</span>
              {info?.checked_at ? (
                <>
                  <span className="upd-dot">·</span>
                  <span>检查于 {fmtCheckTime(info.checked_at)}</span>
                </>
              ) : null}
            </div>
          </div>
        </div>

        {checkError ? (
          <div className="upd-alert is-err">
            <ExclamationCircleOutlined />
            <span>{checkError}</span>
          </div>
        ) : null}

        {hasUpdate && info ? (
          <>
            <div className="upd-ver-bar">
              <div className="upd-ver-flow">
                <Tag className="upd-ver-tag">v{st.current}</Tag>
                <span className="upd-ver-arrow">→</span>
                <Tag color={info.is_prerelease ? 'purple' : 'blue'} className="upd-ver-tag is-new">v{info.latest}</Tag>
                {info.is_prerelease ? <Tag color="orange">预发布 Beta</Tag> : null}
                {info.skipped ? <Tag color="default">已跳过提醒</Tag> : null}
              </div>
              <div className="upd-ver-meta">
                {info.published_at ? <span>{info.published_at}</span> : null}
                {info.size > 0 ? <span>{fmtBytesShort(info.size)}</span> : null}
              </div>
            </div>

            <div className="upd-notes">
              <div className="upd-notes-head">
                <span>本次更新内容</span>
                {info.release_url ? (
                  <a href={info.release_url} target="_blank" rel="noreferrer" className="upd-notes-link">
                    <LinkOutlined /> 发行版详情
                  </a>
                ) : null}
              </div>
              <div className="upd-notes-text">
                {info.notes || '包含功能优化与问题修复。'}
              </div>
            </div>

            {!st.is_frozen ? (
              <div className="upd-alert is-note">
                当前为源码运行环境（非桌面安装包）。你仍可下载安装包或前往发行版页获取，正式安装请使用打包桌面版。
              </div>
            ) : null}

            {(isDownloading || isCancelled || isError || isReady) ? (
              <div className="upd-progress-box">
                <div className="upd-progress-top">
                  <span>
                    {isReady
                      ? '安装包已校验通过（SHA-256），随时可重启安装'
                      : isDownloading
                        ? '正在后台下载安装包…'
                        : isCancelled
                          ? '下载已暂停，支持断点续传'
                          : '下载中断'}
                  </span>
                  <span className="upd-progress-pct">{isReady ? '100%' : `${dl?.percent || 0}%`}</span>
                </div>
                <Progress
                  percent={isReady ? 100 : (dl?.percent || 0)}
                  showInfo={false}
                  size="small"
                  status={isError ? 'exception' : isReady ? 'success' : isDownloading ? 'active' : 'normal'}
                />
                <div className="upd-progress-meta">
                  <span>
                    {dl?.total > 0
                      ? `${fmtBytesShort(dl.downloaded)} / ${fmtBytesShort(dl.total)}`
                      : dl?.downloaded > 0 ? fmtBytesShort(dl.downloaded) : ''}
                  </span>
                  <span>
                    {[fmtSpeed(dl?.speed_bps), fmtEta(dl?.eta_sec)].filter(Boolean).join(' · ')}
                  </span>
                </div>
                {isError && dl?.error ? (
                  <div className="upd-progress-err">{dl.error}</div>
                ) : null}
              </div>
            ) : null}

            {!canDownload ? (
              <div className="upd-alert is-note">
                更新清单尚未附带完整校验和（sha256），暂不支持应用内自动下载，请前往发行版页面手动获取。
              </div>
            ) : null}
          </>
        ) : !checking && !checkError && info ? (
          <div className="upd-uptodate">
            你正在使用 <b>{chLabel}</b> 通道的最新版本 <b>v{st.current}</b>。
            <button
              type="button"
              className="upd-inline-link"
              onClick={() => { closeUpdateModal(); go?.('#/changelog'); }}
            >
              查看更新日志 →
            </button>
          </div>
        ) : null}

        <div className="upd-foot">
          <div className="upd-foot-left">
            {hasUpdate && !isDownloading && !isReady && !info?.skipped ? (
              <Button size="small" type="text" onClick={onSkip}>
                跳过此版本
              </Button>
            ) : null}
            <Button
              size="small"
              type="text"
              onClick={() => { closeUpdateModal(); go?.('#/settings?section=appearance'); }}
            >
              更新设置
            </Button>
          </div>

          <div className="upd-foot-right">
            {isDownloading ? (
              <>
                <Button icon={<PauseCircleOutlined />} onClick={onCancelDownload}>暂停</Button>
                <Button type="primary" ghost onClick={closeUpdateModal}>后台下载</Button>
              </>
            ) : isReady ? (
              <>
                {st.is_frozen ? (
                  <>
                    <Dropdown menu={{ items: installMenuItems, onClick: onInstallMenu }} trigger={['click']}>
                      <Button disabled={isInstalling}>
                        更多 <DownOutlined />
                      </Button>
                    </Dropdown>
                    <Button
                      type="primary"
                      icon={<RocketOutlined />}
                      loading={isInstalling}
                      onClick={() => onInstall(defaultMode)}
                    >
                      {defaultMode === 'silent' ? '重启并更新' : '打开安装向导'}
                    </Button>
                  </>
                ) : (
                  <>
                    <Button icon={<FolderOpenOutlined />} onClick={onOpenFolder}>显示安装包</Button>
                    <Button type="primary" onClick={() => onInstall('wizard')} loading={isInstalling}>
                      运行安装向导
                    </Button>
                  </>
                )}
              </>
            ) : hasUpdate ? (
              <>
                <Button onClick={closeUpdateModal}>稍后提醒</Button>
                {canDownload ? (
                  <Button type="primary" icon={<CloudDownloadOutlined />} onClick={onDownload}>
                    {canResume ? '继续下载' : '立即下载更新'}
                  </Button>
                ) : info?.release_url ? (
                  <Button type="primary" href={info.release_url} target="_blank">
                    前往发行版
                  </Button>
                ) : null}
              </>
            ) : (
              <>
                <Button
                  icon={<ReloadOutlined />}
                  loading={checking}
                  onClick={() => checkAppUpdate({ manual: true })}
                >
                  重新检查
                </Button>
                <Button type="primary" onClick={closeUpdateModal}>知道了</Button>
              </>
            )}
          </div>
        </div>
      </div>
    </Modal>
  );
}
