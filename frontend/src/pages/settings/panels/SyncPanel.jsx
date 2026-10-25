import React, { useCallback, useEffect, useState } from 'react';
import { Button, Input, InputNumber, Popconfirm, Progress, Switch, message } from 'antd';
import { DeleteOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';
import {
  CloudDownloadOutlined, CloudServerOutlined, CloudUploadOutlined,
} from '@ant-design/icons';
import { api } from '../../../lib/api.js';
import { GroupHead, PanelHead, SettingRow, SettingRows } from '../fields.jsx';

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
  const { devices, busy, loadDevices, deleteDevice, giveUpBlobs } =
    useSyncMaintenance(!!syncStatus?.configured);
  return (
    <div className="set-panel card">
      <PanelHead icon={<CloudServerOutlined />} color="ico-cyan" title="云同步（多设备）" desc="笔记、附件与热榜收藏存到你自己的阿里云 OSS 桶，日迹官方不经手数据" />
      <SettingRows>
        <SettingRow label="启用云同步" hint="同一空间的多台设备互相同步笔记、附件与热榜收藏；换新电脑填好密钥点「检测云端空间」即可一键恢复">
          <div className="sf-switch-row">
            <Switch checked={!!sync.enabled} onChange={(v) => set({ sync: { ...sync, enabled: v } })} />
            <span className="sf-switch-note">
              开启「自动同步」后无需手动操作；未开启时：改完笔记或收藏点「立即上传」，别的电脑点「立即拉取」拿最新。
              小图（≤{sync.image_pull_max_mb ?? 20}MB）拉取时自动补，视频在笔记里手动点「拉取」才下载，省下行流量。
              也可以在任意页面右上角的「云同步」按钮上直接上传 / 拉取。
            </span>
          </div>
        </SettingRow>
        <SettingRow label="自动同步" hint="按下方设定的间隔，自动上传本机改动并拉取其他设备的更新（后台静默进行，失败也按间隔退避，不会硬重试）">
          <div className="sf-switch-row">
            <Switch checked={!!sync.auto_sync} onChange={(v) => set({ sync: { ...sync, auto_sync: v } })} />
            <span className="sf-switch-note">
              上传文件完成后仍会立即推送一次；手动「立即上传 / 立即拉取」不受间隔限制。点「保存设置」后生效。
            </span>
          </div>
        </SettingRow>
        <SettingRow label="自动同步间隔" hint="自动上传与自动拉取共用的最小间隔；期间有改动先攒着，到点一起同步">
          <InputNumber
            className="w-num"
            min={1} max={60}
            disabled={!sync.auto_sync}
            value={Math.max(1, Math.round((sync.auto_sync_sec ?? 300) / 60))}
            onChange={(v) => set({ sync: { ...sync, auto_sync_sec: Math.max(1, Math.min(60, Number(v) || 5)) * 60 } })}
          />
          <span className="sf-unit">分钟</span>
        </SettingRow>
      </SettingRows>

      <GroupHead title="阿里云 OSS" desc="凭证只保存在本机，云请求全部由后端发起" />
      <SettingRows>
        <SettingRow label="区域" hint="与桶所在地域一致，填错会连不上">
          <Input placeholder="例如 oss-cn-hangzhou"
                 value={sync.region || ''} onChange={(e) => set({ sync: { ...sync, region: e.target.value } })} />
        </SettingRow>
        <SettingRow label="存储桶" hint="存快照与附件的桶名，建议单独给日迹用一个桶">
          <Input placeholder="请输入 Bucket 名称"
                 value={sync.bucket || ''} onChange={(e) => set({ sync: { ...sync, bucket: e.target.value } })} />
        </SettingRow>
        <SettingRow label="空间 ID" hint="同一个空间 ID 的设备才会互相同步">
          <Input placeholder="留空则 default"
                 value={sync.space_id || ''} onChange={(e) => set({ sync: { ...sync, space_id: e.target.value } })} />
        </SettingRow>
        <SettingRow label="访问密钥" hint="建议用 RAM 子账号 AccessKey，只授予 daymark/<空间>/* 前缀的读写权限，别用主账号 AK">
          <Input.Password className="w-md" autoComplete="new-password"
                          placeholder={sync.has_ak ? '留空则不修改（已保存）' : '请输入 AccessKeyId'}
                          value={syncAk}
                          onChange={(e) => { setSyncAk(e.target.value); setSyncAkDirty(true); }} />
          <Input.Password className="w-md" autoComplete="new-password"
                          placeholder={sync.has_sk ? '留空则不修改（已保存）' : '请输入 AccessKeySecret'}
                          value={syncSk}
                          onChange={(e) => { setSyncSk(e.target.value); setSyncSkDirty(true); }} />
        </SettingRow>
      </SettingRows>

      {!!syncStatus?.configured && (
        <>
          <GroupHead title="失效附件" desc="云端已不存在的附件记录（来源文件被删除或从未上传成功），不会影响其它数据" />
          <SettingRows>
            <SettingRow label="补拉失败清理" hint="每轮同步都在重试的 404 附件；标记后不再重试，附件卡片会显示「云端已不存在」（手动点「拉取」仍可救回）">
              <Button size="small" loading={busy === 'giveup'} onClick={giveUpBlobs}>
                标记失效附件（{(syncStatus?.blob_states?.gone ?? 0)} 个已标记）
              </Button>
            </SettingRow>
          </SettingRows>
          <GroupHead title="云端设备" desc="同一空间 ID 下有过快照的设备；换机 / 重装后可删除旧设备的快照" />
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

      <GroupHead title="手动同步" desc="不等自动同步间隔，点一次传一次" />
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
          <div className="sf-note">
            安全建议：RAM 子账号最小授权；OSS 控制台配一条「7 天未完成分片自动清理」的生命周期规则（未完成分片会一直计费）；
            清空云端是危险操作，每周自动备份在数据目录 backups/ 里留有 4 份兜底。
          </div>
        </SettingRow>
      </SettingRows>
    </div>
  );
}
