import React from 'react';
import { Button, Progress, Tooltip } from 'antd';
import {
  AudioOutlined, CopyOutlined, DeleteOutlined, FileImageOutlined, FileOutlined,
  FileTextOutlined, FolderOpenOutlined, InboxOutlined, LaptopOutlined,
  VideoCameraOutlined,
} from '@ant-design/icons';
import { fileTone, fmtEta, fmtSize, fmtSpeed, fmtTime } from './lanFormat.js';

/** 文件类型图标（按扩展名分色块，和文件管理页同一套语言） */
const TONE_ICON = {
  image: <FileImageOutlined />,
  video: <VideoCameraOutlined />,
  audio: <AudioOutlined />,
  doc: <FileTextOutlined />,
  archive: <FolderOpenOutlined />,
  other: <FileOutlined />,
};

/** 本机身份卡：设备名 + 地址 + 配对码（对方照着填就能配对） */
export function IdentityCard({ svc, onCopyCode }) {
  const running = !!svc?.running;
  return (
    <div className="ln-card ln-identity">
      <div className="ln-card-label">
        <LaptopOutlined />
        本机设备
      </div>
      <div className="ln-id-main">
        <div className="ln-id-avatar"><LaptopOutlined /></div>
        <div className="ln-id-text">
          <div className="ln-id-name">{svc?.device_name || '本机'}</div>
          <div className="ln-id-meta">
            {running ? `${svc.ip} · 端口 ${svc.port}` : '服务未开启'}
          </div>
        </div>
        <span className={`ln-dot ${running ? 'on' : 'off'}`} />
      </div>
      <div className="ln-code-row">
        <div className="ln-code-box">
          <div className="ln-code-label">配对码</div>
          <div className="ln-code">{running ? (svc.code || '------') : '-- -- --'}</div>
        </div>
        <Button
          size="small"
          icon={<CopyOutlined />}
          disabled={!running}
          onClick={onCopyCode}
        >
          复制
        </Button>
      </div>
      <div className="ln-hint">
        在对方电脑上打开「局域网传输」，填本机的 IP 与配对码即可配对；配对后
        双方都能互传。
      </div>
    </div>
  );
}

/** 已配对设备卡 */
export function PeerCard({ peer, active, onSelect, onRemove }) {
  return (
    <div className={`ln-peer ${active ? 'on' : ''}`} onClick={() => onSelect?.(peer)}>
      <div className="ln-peer-avatar"><LaptopOutlined /></div>
      <div className="ln-peer-main">
        <div className="ln-peer-name">{peer.name || peer.device_id}</div>
        <div className="ln-peer-meta">
          {peer.last_ip || '地址未知'}
          {peer.last_port ? `:${peer.last_port}` : ''}
          {peer.last_seen ? ` · 上次 ${fmtTime(peer.last_seen)}` : ''}
        </div>
      </div>
      <Tooltip title="解除配对">
        <Button
          size="small"
          type="text"
          danger
          icon={<DeleteOutlined />}
          onClick={(e) => { e.stopPropagation(); onRemove?.(peer); }}
        />
      </Tooltip>
    </div>
  );
}

/** 发送队列中的一行：进度 + 速度 + 剩余时间 + 取消 */
export function SendRow({ job, onCancel }) {
  const pct = Math.max(0, Math.min(100, Number(job?.percent) || 0));
  const size = Number(job?.size) || 0;
  const sent = Number(job?.sent) || 0;
  const failed = job?.status === 'failed';
  const done = job?.status === 'done';
  const cancelled = job?.status === 'cancelled';
  const speed = job?.speed || 0;
  // 速度还没测出来时别显示「剩余 167722 小时」这种荒谬数字
  const eta = (speed > 0 && size > sent) ? fmtEta((size - sent) / speed) : '';
  return (
    <div className={`ln-row ${failed ? 'bad' : ''} ${done ? 'ok' : ''}`}>
      <div className={`ln-row-icon tone-${fileTone(job?.file_name)}`}>
        {TONE_ICON[fileTone(job?.file_name)]}
      </div>
      <div className="ln-row-main">
        <div className="ln-row-name" title={job?.file_name}>
          {job?.file_name || '文件'}
        </div>
        <div className="ln-row-meta">
          {failed ? (job?.error || '发送失败') : (
            <>
              {fmtSize(sent)} / {fmtSize(size)}
              {speed ? ` · ${fmtSpeed(speed)}` : ''}
              {eta ? ` · ${eta}` : ''}
            </>
          )}
        </div>
        {!failed && !done && !cancelled ? (
          <Progress
            percent={pct}
            size="small"
            showInfo={false}
            strokeColor="var(--primary)"
            className="ln-row-bar"
          />
        ) : null}
      </div>
      {failed || done || cancelled ? (
        <span className={`ln-row-state ${failed ? 'bad' : ''}`}>
          {failed ? '失败' : done ? '已完成' : '已取消'}
        </span>
      ) : (
        <Button size="small" onClick={() => onCancel?.(job.tid)}>取消</Button>
      )}
    </div>
  );
}

/** 收到的一条：来源设备 / 时间 / 大小 / 打开目录 */
export function ReceivedRow({ row, onOpenDir }) {
  return (
    <div className="ln-row">
      <div className={`ln-row-icon tone-${fileTone(row.file_name)}`}>
        {TONE_ICON[fileTone(row.file_name)]}
      </div>
      <div className="ln-row-main">
        <div className="ln-row-name" title={row.file_name}>{row.file_name}</div>
        <div className="ln-row-meta">
          来自 {row.peer_name || '未知设备'} · {fmtSize(row.size)}
          {row.created_at ? ` · ${fmtTime(row.created_at)}` : ''}
        </div>
      </div>
      <Button
        size="small"
        type="text"
        icon={<FolderOpenOutlined />}
        title="打开所在目录"
        onClick={() => onOpenDir?.(row.local_path)}
      />
    </div>
  );
}

/** 拖拽 / 点选文件的投放区 */
export function DropZone({ dragOver, onDragOver, onDragLeave, onDrop, onPick, disabled }) {
  return (
    <div
      className={`ln-drop ${dragOver ? 'over' : ''} ${disabled ? 'disabled' : ''}`}
      onDragOver={onDragOver}
      onDragLeave={onDragLeave}
      onDrop={onDrop}
      onClick={onPick}
      role="button"
      tabIndex={0}
      onKeyDown={(e) => { if (e.key === 'Enter' || e.key === ' ') onPick?.(); }}
    >
      <div className="ln-drop-icon"><InboxOutlined /></div>
      <div className="ln-drop-title">把文件拖到这里，或点击选择</div>
      <div className="ln-drop-sub">文件会直接推到目标设备，不经过云端</div>
    </div>
  );
}
