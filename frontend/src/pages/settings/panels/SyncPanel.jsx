import React, { useCallback, useEffect, useState } from 'react';
import { Button, Input, Popconfirm, Progress, Switch, message } from 'antd';
import dayjs from 'dayjs';
import {
  CloudDownloadOutlined, CloudServerOutlined, CloudUploadOutlined,
  DeleteOutlined, EditOutlined, ReloadOutlined,
} from '@ant-design/icons';
import { api } from '../../../lib/api.js';
import { PanelHead, PresetNumber } from '../fields.jsx';

/* 云端设备列表 + 失效附件清理（本组件自治：不动 SettingsPage 的状态线） */
function useSyncMaintenance(configured) {
  const [devices, setDevices] = useState(null);   // null = 未加载
  const [busy, setBusy] = useState('');
  const loadDevices = useCallback(async () => {
    setBusy('devices');
    try {
      const d = await api('GET', '/api/sync/devices');
      setDevices(d.devices || []);
    } catch (e) {
      message.error(e.message || '列举云端设备失败');
    } finally {
      setBusy('');
    }
  }, []);
  useEffect(() => { if (configured) loadDevices(); }, [configured, loadDevices]);
  const deleteDevice = useCallback(async (device) => {
    setBusy(device);
    try {
      await api('POST', '/api/sync/devices/delete', { device });
      message.success(`已删除 ${device} 的云端快照`);
      await loadDevices();
    } catch (e) {
      message.error(e.message || '删除失败');
    } finally {
      setBusy('');
    }
  }, [loadDevices]);
  const giveUpBlobs = useCallback(async () => {
    setBusy('giveup');
    try {
      const d = await api('POST', '/api/sync/blobs/give-up');
      message.success(d.marked
        ? `已标记 ${d.marked} 个失效附件，不再重试`
        : '没有可标记的失效附件');
    } catch (e) {
      message.error(e.message || '操作失败');
    } finally {
      setBusy('');
    }
  }, []);
  return { devices, busy, loadDevices, deleteDevice, giveUpBlobs };
}

export default function SyncPanel({ sync, set, syncAk, setSyncAk, setSyncAkDirty, syncSk, setSyncSk, setSyncSkDirty, syncBusy, syncAction, doDiscover, doCleanCloud, syncStatus }) {
  const [editingOss, setEditingOss] = useState(null);
  const showOssEditor = editingOss ?? !syncStatus?.configured;
  const { devices, busy, loadDevices, deleteDevice, giveUpBlobs } =
    useSyncMaintenance(!!syncStatus?.configured);
  return (
    <div className="set-panel card sync-panel">
      <PanelHead icon={<CloudServerOutlined />} color="ico-cyan" title="云同步（多设备）" desc="使用自己的阿里云 OSS 空间同步数据" />

      <div className="sync-dashboard">
        <section className="sync-card sync-control-card">
          <header className="sync-card-head">
            <div><b>同步策略</b><span>管理这台设备的同步行为</span></div>
            <span className={`sync-state ${sync.enabled ? 'on' : ''}`}>{sync.enabled ? '已启用' : '已暂停'}</span>
          </header>
          <div className="sync-toggle-list">
            <div className="sync-toggle-row">
              <div><b>启用云同步</b><span>允许本机与云端交换数据</span></div>
              <Switch checked={!!sync.enabled} onChange={(value) => set({ sync: { ...sync, enabled: value } })} />
            </div>
            <div className="sync-toggle-row">
              <div><b>自动同步</b><span>按间隔自动上传与拉取</span></div>
              <Switch checked={!!sync.auto_sync} disabled={!sync.enabled}
                onChange={(value) => set({ sync: { ...sync, auto_sync: value } })} />
            </div>
            <div className={`sync-interval-row${!sync.auto_sync || !sync.enabled ? ' disabled' : ''}`}>
              <span>同步间隔</span>
              <PresetNumber value={Math.max(1, Math.round((sync.auto_sync_sec ?? 300) / 60))}
                min={1} max={60} suffix="分钟" disabled={!sync.auto_sync || !sync.enabled}
                options={[1, 2, 5, 10, 15, 30, 60].map((minutes) => ({ value: minutes, label: `${minutes} 分钟` }))}
                onChange={(value) => set({ sync: { ...sync, auto_sync_sec: value * 60 } })} />
            </div>
          </div>
        </section>

        <section className="sync-card sync-oss-card">
          <header className="sync-card-head">
            <div><b>阿里云 OSS</b><span>密钥只保存在本机</span></div>
            <Button size="small" icon={<EditOutlined />}
              onClick={() => setEditingOss((value) => !(value ?? !syncStatus?.configured))}>
              {showOssEditor ? '完成' : '编辑配置'}
            </Button>
          </header>
          {showOssEditor ? (
            <div className="sync-oss-editor">
              <label><span>区域</span><Input placeholder="例如 oss-cn-hangzhou" value={sync.region || ''}
                onChange={(event) => set({ sync: { ...sync, region: event.target.value } })} /></label>
              <label><span>存储桶</span><Input placeholder="请输入 Bucket 名称" value={sync.bucket || ''}
                onChange={(event) => set({ sync: { ...sync, bucket: event.target.value } })} /></label>
              <label><span>空间 ID <small>多台设备填写相同 ID</small></span>
                <Input placeholder="留空则 default" value={sync.space_id || ''}
                  onChange={(event) => set({ sync: { ...sync, space_id: event.target.value } })} /></label>
              <label className="sync-credentials-field">
                <span>访问密钥 <small>建议使用仅授权此空间目录的 RAM 子账号</small></span>
                <div className="sync-credential-editor">
                  <Input.Password autoComplete="new-password"
                    placeholder={sync.has_ak ? 'AccessKeyId · 留空不修改' : 'AccessKeyId'} value={syncAk}
                    onChange={(event) => { setSyncAk(event.target.value); setSyncAkDirty(true); }} />
                  <Input.Password autoComplete="new-password"
                    placeholder={sync.has_sk ? 'AccessKeySecret · 留空不修改' : 'AccessKeySecret'} value={syncSk}
                    onChange={(event) => { setSyncSk(event.target.value); setSyncSkDirty(true); }} />
                </div>
              </label>
            </div>
          ) : (
            <div className="sync-oss-summary">
              <div><span>区域</span><b>{sync.region || '未设置'}</b></div>
              <div><span>存储桶</span><b>{sync.bucket || '未设置'}</b></div>
              <div><span>空间 ID</span><b>{sync.space_id || 'default'}</b></div>
              <div><span>访问密钥</span><b className={sync.has_ak && sync.has_sk ? 'configured' : ''}>
                {sync.has_ak && sync.has_sk ? '已配置 · 已脱敏' : '未完整配置'}</b></div>
            </div>
          )}
        </section>
      </div>

      <section className="sync-card sync-actions-card">
        <header className="sync-section-head"><div><b>同步操作</b><span>手动执行同步或管理云端数据</span></div></header>
        <div className="sync-actions-row">
          <Button size="small" type="primary" icon={<CloudUploadOutlined />} loading={syncBusy === 'push'}
            onClick={() => syncAction('push')}>立即上传</Button>
          <Button size="small" icon={<CloudDownloadOutlined />} loading={syncBusy === 'pull'}
            onClick={() => syncAction('pull')}>立即拉取</Button>
          <Button size="small" icon={<CloudServerOutlined />} loading={syncBusy === 'discover'} onClick={doDiscover}>检测云端空间</Button>
          <Button size="small" danger disabled={!syncStatus?.configured} onClick={doCleanCloud}>清空云端…</Button>
        </div>
        {syncStatus?.progress?.status === 'running' && (
          <div className="sync-progress">
            <Progress percent={syncStatus.progress.percent || 0} status="active" format={(percent) => `${percent}%`} />
            <span>{syncStatus.progress.kind === 'upload' ? '上传' : syncStatus.progress.kind === 'download' ? '下载' : '同步'}
              {' · '}{syncStatus.progress.phase}{' · '}{syncStatus.progress.message}</span>
          </div>
        )}
        <div className="sync-last-status">
          <span>当前设备 <b>{syncStatus?.device_id || '尚未注册'}</b></span>
          <span>最近上传 <b>{syncStatus?.last_push_at ? dayjs(syncStatus.last_push_at).format('MM-DD HH:mm') : '从未'}</b></span>
          <span>最近拉取 <b>{syncStatus?.last_pull_at ? dayjs(syncStatus.last_pull_at).format('MM-DD HH:mm') : '从未'}</b></span>
          {syncStatus?.last_error && <span className="sync-error">上次错误：{syncStatus.last_error}</span>}
        </div>
        <p className="sync-footnote">清空云端前请确认；自动备份会保留最近 4 份。建议为 OSS 未完成分片设置自动清理。</p>
      </section>

      {!!syncStatus?.configured && (
        <div className="sync-maintenance-grid">
          <section className="sync-card">
            <header className="sync-section-head">
              <div><b>云端设备</b><span>管理此空间的设备快照</span></div>
              <Button size="small" icon={<ReloadOutlined />} loading={busy === 'devices'} onClick={loadDevices}>刷新</Button>
            </header>
            {devices?.length ? (
              <div className="sync-device-list">
                {devices.map((device) => (
                  <div className="sync-device-row" key={device.device}>
                    <span className={device.self ? 'self' : ''}>{device.device}{device.self ? '（本机）' : ''}</span>
                    {!device.self && (
                      <Popconfirm title={`删除 ${device.device} 的云端快照？`}
                        description="该设备的同步历史将不再对其它设备可见；设备下次上传时会重建。"
                        okText="删除" cancelText="取消" okButtonProps={{ danger: true }}
                        onConfirm={() => deleteDevice(device.device)}>
                        <Button size="small" type="text" danger icon={<DeleteOutlined />}
                          loading={busy === device.device} title="删除该设备的云端快照" />
                      </Popconfirm>
                    )}
                  </div>
                ))}
              </div>
            ) : <div className="sync-empty-state">{devices ? '暂无云端设备记录' : '正在读取设备列表…'}</div>}
          </section>
          <section className="sync-card sync-cleanup-card">
            <header className="sync-section-head">
              <div><b>失效附件</b><span>清理云端已不存在的附件记录</span></div>
              <span className="sync-count">{syncStatus?.blob_states?.gone ?? 0} 个已标记</span>
            </header>
            <p>标记后停止自动重试，不会删除本机文件。</p>
            <Button size="small" loading={busy === 'giveup'} onClick={giveUpBlobs}>标记失效附件</Button>
          </section>
        </div>
      )}
    </div>
  );
}
