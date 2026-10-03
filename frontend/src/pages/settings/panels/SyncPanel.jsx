import React from 'react';
import { Button, Input, InputNumber, Progress, Space, Switch } from 'antd';
import dayjs from 'dayjs';
import {
  CloudDownloadOutlined, CloudServerOutlined, CloudUploadOutlined,
} from '@ant-design/icons';
import { Field, PanelHead } from '../fields.jsx';

export default function SyncPanel({ sync, set, syncAk, setSyncAk, setSyncAkDirty, syncSk, setSyncSk, setSyncSkDirty, syncBusy, syncAction, doDiscover, doCleanCloud, syncStatus }) {
  return (
    <div className="set-panel card">
      <PanelHead icon={<CloudServerOutlined />} color="ico-cyan" title="云同步（多设备）" desc="笔记与附件存到你自己的阿里云 OSS 桶，日迹官方不经手数据" />
      <div className="set-grid">
        <Field label="启用云同步" hint="同一空间的多台设备互相同步笔记；换新电脑填好密钥点「检测云端空间」即可一键恢复" wide>
          <div className="sf-switch-row">
            <Switch checked={!!sync.enabled} onChange={(v) => set({ sync: { ...sync, enabled: v } })} />
            <span className="sf-switch-note">
              开启「自动同步」后无需手动操作；未开启时：改完笔记点「立即上传」，别的电脑点「立即拉取」拿最新。
              小图（≤{sync.image_pull_max_mb ?? 20}MB）拉取时自动补，视频在笔记里手动点「拉取」才下载，省下行流量。
              也可以在笔记页顶栏的「云同步」角标上直接上传 / 拉取。
            </span>
          </div>
        </Field>
        <Field label="自动同步" hint="按下方设定的间隔，自动上传本机改动并拉取其他设备的更新（后台静默进行，失败也按间隔退避，不会硬重试）" wide>
          <div className="sf-switch-row">
            <Switch checked={!!sync.auto_sync} onChange={(v) => set({ sync: { ...sync, auto_sync: v } })} />
            <span className="sf-switch-note">
              上传文件完成后仍会立即推送一次；手动「立即上传 / 立即拉取」不受间隔限制。点「保存设置」后生效。
            </span>
          </div>
        </Field>
        <Field label="自动同步间隔" hint="自动上传与自动拉取共用的最小间隔；期间有改动先攒着，到点一起同步">
          <Space size={8}>
            <InputNumber
              min={1} max={60} style={{ width: 90 }}
              disabled={!sync.auto_sync}
              value={Math.max(1, Math.round((sync.auto_sync_sec ?? 300) / 60))}
              onChange={(v) => set({ sync: { ...sync, auto_sync_sec: Math.max(1, Math.min(60, Number(v) || 5)) * 60 } })}
            />
            <span className="sf-unit">分钟</span>
          </Space>
        </Field>
        <Field label="阿里云 OSS 配置" hint="建议用 RAM 子账号 AccessKey，只授予 daymark/<空间>/* 前缀的读写权限，别用主账号 AK" wide>
          <Space wrap size={8}>
            <Input style={{ width: 180 }} placeholder="Region：oss-cn-hangzhou"
                   value={sync.region || ''} onChange={(e) => set({ sync: { ...sync, region: e.target.value } })} />
            <Input style={{ width: 190 }} placeholder="Bucket 名称"
                   value={sync.bucket || ''} onChange={(e) => set({ sync: { ...sync, bucket: e.target.value } })} />
            <Input style={{ width: 150 }} placeholder="空间 ID（默认 default）"
                   value={sync.space_id || ''} onChange={(e) => set({ sync: { ...sync, space_id: e.target.value } })} />
          </Space>
          <div style={{ marginTop: 8 }}>
            <Space wrap size={8}>
              <Input.Password style={{ width: 230 }} autoComplete="new-password"
                              placeholder={sync.has_ak ? 'AccessKeyId 已保存，留空不改' : 'AccessKeyId'}
                              value={syncAk}
                              onChange={(e) => { setSyncAk(e.target.value); setSyncAkDirty(true); }} />
              <Input.Password style={{ width: 230 }} autoComplete="new-password"
                              placeholder={sync.has_sk ? 'AccessKeySecret 已保存，留空不改' : 'AccessKeySecret'}
                              value={syncSk}
                              onChange={(e) => { setSyncSk(e.target.value); setSyncSkDirty(true); }} />
            </Space>
          </div>
        </Field>
        <Field label="同步操作" wide>
          <Space wrap size={8}>
            <Button icon={<CloudUploadOutlined />} loading={syncBusy === 'push'} onClick={() => syncAction('push')}>立即上传</Button>
            <Button icon={<CloudDownloadOutlined />} loading={syncBusy === 'pull'} onClick={() => syncAction('pull')}>立即拉取</Button>
            <Button icon={<CloudServerOutlined />} loading={syncBusy === 'discover'} onClick={doDiscover}>检测云端空间</Button>
            <Button danger disabled={!syncStatus?.configured} onClick={doCleanCloud}>清空云端…</Button>
          </Space>
          {syncStatus?.progress?.status === 'running' && (
            <div style={{ marginTop: 10 }}>
              <Progress percent={syncStatus.progress.percent || 0} size="small"
                        status="active"
                        format={(p) => `${p}%`} />
              <div className="sf-note">
                {syncStatus.progress.kind === 'upload' ? '上传' : syncStatus.progress.kind === 'download' ? '下载' : '同步'}
                {' · '}{syncStatus.progress.phase}{' · '}{syncStatus.progress.message}
              </div>
            </div>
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
        </Field>
      </div>
    </div>
  );
}
