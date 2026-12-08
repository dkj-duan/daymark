import React, { useCallback, useEffect, useState } from 'react';
import { Button, Input, Popconfirm, Progress, Switch, message } from 'antd';
import { DeleteOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import {
  CloudDownloadOutlined, CloudServerOutlined, CloudUploadOutlined,
} from '@ant-design/icons';
import { api } from '../../../lib/api.js';
import { GroupHead, PanelHead, PresetNumber, SettingRow, SettingRows } from '../fields.jsx';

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
    <div className="set-panel card">
      <PanelHead icon={<CloudServerOutlined />} color="ico-cyan" title="云同步（多设备）" desc="使用自己的阿里云 OSS 空间同步数据" />
      <SettingRows>
        <SettingRow label="启用云同步">
          <div className="sf-switch-row">
            <Switch checked={!!sync.enabled} onChange={(v) => set({ sync: { ...sync, enabled: v } })} />
          </div>
        </SettingRow>
        <SettingRow label="自动同步">
          <div className="sf-switch-row">
            <Switch checked={!!sync.auto_sync} onChange={(v) => set({ sync: { ...sync, auto_sync: v } })} />
          </div>
        </SettingRow>
        <SettingRow label="自动同步间隔">
          <PresetNumber value={Math.max(1, Math.round((sync.auto_sync_sec ?? 300) / 60))}
            min={1} max={60} suffix="分钟" disabled={!sync.auto_sync}
            options={[1, 2, 5, 10, 15, 30, 60].map((minutes) => ({
              value: minutes, label: `${minutes} 分钟`,
            }))}
            onChange={(value) => set({ sync: { ...sync, auto_sync_sec: value * 60 } })} />
        </SettingRow>
      </SettingRows>

      <GroupHead title="阿里云 OSS" desc="密钥仅保存在本机" />
      {showOssEditor ? (
        <SettingRows>
          <SettingRow label="区域">
            <Input placeholder="例如 oss-cn-hangzhou"
                   value={sync.region || ''} onChange={(e) => set({ sync: { ...sync, region: e.target.value } })} />
          </SettingRow>
          <SettingRow label="存储桶">
            <Input placeholder="请输入 Bucket 名称"
                   value={sync.bucket || ''} onChange={(e) => set({ sync: { ...sync, bucket: e.target.value } })} />
          </SettingRow>
          <SettingRow label="空间 ID" hint="多台设备填写相同 ID">
            <Input placeholder="留空则 default"
                   value={sync.space_id || ''} onChange={(e) => set({ sync: { ...sync, space_id: e.target.value } })} />
          </SettingRow>
          <SettingRow label="访问密钥" hint="建议使用仅授权此空间目录的 RAM 子账号">
            <div className="sync-credential-editor">
              <Input.Password autoComplete="new-password"
                placeholder={sync.has_ak ? '留空则不修改（已保存）' : 'AccessKeyId'}
                value={syncAk}
                onChange={(e) => { setSyncAk(e.target.value); setSyncAkDirty(true); }} />
              <Input.Password autoComplete="new-password"
                placeholder={sync.has_sk ? '留空则不修改（已保存）' : 'AccessKeySecret'}
                value={syncSk}
                onChange={(e) => { setSyncSk(e.target.value); setSyncSkDirty(true); }} />
            </div>
          </SettingRow>
          <SettingRow label="编辑状态">
            <Button size="small" onClick={() => setEditingOss(false)}>完成</Button>
          </SettingRow>
        </SettingRows>
      ) : (
        <SettingRows>
          <SettingRow label="空间配置">
            <div className="settings-config-summary">
              <div><span>区域</span><b>{sync.region || '未设置'}</b></div>
              <div><span>存储桶</span><b>{sync.bucket || '未设置'}</b></div>
              <div><span>空间 ID</span><b>{sync.space_id || 'default'}</b></div>
              <div><span>访问密钥</span><b>{sync.has_ak && sync.has_sk ? '已配置 · 已脱敏' : '未完整配置'}</b></div>
              <Button size="small" onClick={() => setEditingOss(true)}>编辑 OSS 配置</Button>
            </div>
          </SettingRow>
        </SettingRows>
      )}

      {!!syncStatus?.configured && (
        <>
          <GroupHead title="失效附件" desc="清理云端已不存在的附件记录" />
          <SettingRows>
            <SettingRow label="补拉失败清理" hint="标记后停止自动重试">
              <Button size="small" loading={busy === 'giveup'} onClick={giveUpBlobs}>
                标记失效附件（{(syncStatus?.blob_states?.gone ?? 0)} 个已标记）
              </Button>
            </SettingRow>
          </SettingRows>
          <GroupHead title="云端设备" desc="管理此空间的设备快照" />
          <SettingRows>
            <SettingRow label="设备列表">
              <Button size="small" loading={busy === 'devices'} onClick={loadDevices}>刷新</Button>
            </SettingRow>
            {!!devices?.length && (
              <SettingRow label="">
                <div className="sf-note" style={{ width: '100%' }}>
                  {devices.map((d) => (
                    <div key={d.device} style={{ display: 'flex', alignItems: 'center', gap: 8, padding: '2px 0' }}>
                      <span style={{ fontWeight: d.self ? 600 : 400 }}>
                        {d.device}{d.self ? '（本机）' : ''}
                      </span>
                      <span style={{ flex: 1 }} />
                      {!d.self && (
                        <Popconfirm title={`删除 ${d.device} 的云端快照？`}
                                    description="该设备的同步历史将不再对其它设备可见；设备下次上传时会重建。"
                                    okText="删除" cancelText="取消"
                                    okButtonProps={{ danger: true }}
                                    onConfirm={() => deleteDevice(d.device)}>
                          <Button size="small" type="text" danger icon={<DeleteOutlined />}
                                  loading={busy === d.device} title="删除该设备的云端快照" />
                        </Popconfirm>
                      )}
                    </div>
                  ))}
                </div>
              </SettingRow>
            )}
          </SettingRows>
        </>
      )}

      <GroupHead title="手动同步" />
      <SettingRows>
        <SettingRow label="同步操作">
          <Button size="small" icon={<CloudUploadOutlined />} loading={syncBusy === 'push'} onClick={() => syncAction('push')}>立即上传</Button>
          <Button size="small" icon={<CloudDownloadOutlined />} loading={syncBusy === 'pull'} onClick={() => syncAction('pull')}>立即拉取</Button>
          <Button size="small" icon={<CloudServerOutlined />} loading={syncBusy === 'discover'} onClick={doDiscover}>检测云端空间</Button>
          <Button size="small" danger disabled={!syncStatus?.configured} onClick={doCleanCloud}>清空云端…</Button>
          {syncStatus?.progress?.status === 'running' && (
            <>
              <Progress className="w-full" percent={syncStatus.progress.percent || 0}
                        status="active"
                        format={(p) => `${p}%`} />
              <div className="sf-note">
                {syncStatus.progress.kind === 'upload' ? '上传' : syncStatus.progress.kind === 'download' ? '下载' : '同步'}
                {' · '}{syncStatus.progress.phase}{' · '}{syncStatus.progress.message}
              </div>
            </>
          )}
          <div className="sf-note">
            {syncStatus?.configured
              ? `设备 ${syncStatus.device_id} · 最近上传 ${syncStatus.last_push_at ? dayjs(syncStatus.last_push_at).format('MM-DD HH:mm') : '从未'} · 最近拉取 ${syncStatus.last_pull_at ? dayjs(syncStatus.last_pull_at).format('MM-DD HH:mm') : '从未'}`
              : '还没有配置云存储。凭证只保存在本机，云请求全部由后端发起。'}
            {syncStatus?.last_error && (
              <span style={{ color: 'var(--red)' }}>　上次错误：{syncStatus.last_error}</span>)}
          </div>
          <div className="sf-note">建议给 OSS 未完成分片设置自动清理。清空云端前请确认，自动备份保留 4 份。</div>
        </SettingRow>
      </SettingRows>
    </div>
  );
}
