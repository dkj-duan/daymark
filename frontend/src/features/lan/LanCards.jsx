import React from 'react';
import { Button, Popconfirm, Progress, Tooltip } from 'antd';
import {
  AudioOutlined, CloudDownloadOutlined, CloudUploadOutlined, CopyOutlined,
  DeleteOutlined, DesktopOutlined, ExportOutlined, FileImageOutlined,
  FileOutlined, FileTextOutlined, FolderOpenOutlined, InboxOutlined,
  LaptopOutlined, LinkOutlined, PlusOutlined,
  VideoCameraOutlined, WifiOutlined,
} from '@ant-design/icons';
import { fileTone, fmtAgo, fmtEta, fmtSize, fmtSpeed } from './lanFormat.js';

/** 文件类型图标（按扩展名分色块，和文件管理页同一套语言） */
const TONE_ICON = {
  image: <FileImageOutlined />,
  video: <VideoCameraOutlined />,
  audio: <AudioOutlined />,
  doc: <FileTextOutlined />,
  archive: <FolderOpenOutlined />,
  other: <FileOutlined />,
};

/** 本机卡：设备名 + 地址 + 配对码（对方照着填就能配对）。
 *  配对码是「一次性凭证」不是海报——用等宽小字，不抢页面的主视觉。 */
function SelfTile({ svc, onCopy }) {
  const running = !!svc?.running;
  return (
    <div className="ln-tile ln-tile-self">
      <div className="ln-tile-top">
        <span className="ln-tile-ico"><LaptopOutlined /></span>
        <span className="ln-tile-name" title={svc?.device_name}>
          本机 · {svc?.device_name || '未命名'}
        </span>
        <span
          className={`ln-dot ${running ? 'on' : 'off'}`}
          title={running ? '传输服务已开启' : '传输服务已关闭'}
        />
      </div>
      <div className="ln-tile-addr">
        {running ? `${svc.ip}:${svc.port}` : '服务未开启'}
      </div>
      <div className="ln-tile-code">
        <span className="ln-tile-code-k">配对码</span>
        <span className="ln-tile-code-v">{running ? (svc.code || '------') : '-- -- --'}</span>
        <Tooltip title="复制 IP、端口与配对码">
          <Button
            size="small"
            type="text"
            icon={<CopyOutlined />}
            disabled={!running}
            onClick={onCopy}
          />
        </Tooltip>
      </div>
    </div>
  );
}

/** 已配对设备卡：点一下就是「选中它作为接收方」。
 *  凭据升级过的（needs_repair）不算数——点它直接进重新配对。 */
function PeerTile({ peer, active, onSelect, onRemove, onRepair }) {
  const stale = !!peer.needs_repair;
  return (
    <div
      className={`ln-tile ln-tile-peer${active ? ' on' : ''}${stale ? ' stale' : ''}`}
      onClick={() => (stale ? onRepair?.(peer) : onSelect?.(peer))}
      role="button"
      tabIndex={0}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault();
          if (stale) onRepair?.(peer);
          else onSelect?.(peer);
        }
      }}
    >
      <div className="ln-tile-top">
        <span className="ln-tile-ico"><DesktopOutlined /></span>
        <span className="ln-tile-name" title={peer.name || peer.device_id}>
          {peer.name || peer.device_id}
        </span>
      </div>
      <div className="ln-tile-addr">
        {peer.last_ip || '地址未知'}
        {peer.last_port ? `:${peer.last_port}` : ''}
      </div>
      {stale ? (
        <div className="ln-tile-stale">
          <span className="ln-tile-stale-txt">需重新配对</span>
          <Button
            size="small"
            type="link"
            onClick={(e) => { e.stopPropagation(); onRepair?.(peer); }}
          >
            去配对
          </Button>
        </div>
      ) : (
        <div className="ln-tile-foot">
          <span className="ln-tile-seen">
            {peer.last_seen ? `上次 ${fmtAgo(peer.last_seen)}` : '尚未传输过'}
          </span>
          <Popconfirm
            title="解除这台设备的配对？"
            description="解除后要用对方的 IP、端口与配对码重新配对才能传文件。"
            okText="解除配对"
            cancelText="取消"
            okButtonProps={{ danger: true }}
            onConfirm={() => onRemove?.(peer)}
          >
            <Tooltip title="解除配对">
              <Button
                size="small"
                type="text"
                className="ln-peer-del"
                icon={<DeleteOutlined />}
                onClick={(e) => e.stopPropagation()}
              />
            </Tooltip>
          </Popconfirm>
        </div>
      )}
    </div>
  );
}

/** 设备带：本机 + 已配对设备 + 添加设备。
 *  设备横排是「接收方选择器」——选谁和传文件合成一个动作。
 *  标题行右侧放一句摘要：没配对时讲清三步怎么连上，配对后说清怎么用。 */
export function DeviceStrip({
  svc, peers, target, onSelect, onRemove, onAdd, onCopy, onRepair,
}) {
  return (
    <div className="ln-strip">
      <div className="ln-strip-head">
        <span className="ln-strip-label">设备</span>
        <span className="ln-strip-hint">
          {peers.length ? (
            `已配对 ${peers.length} 台 · 点上面的设备卡选中它，文件就直接推过去，全程不经过云端`
          ) : (
            <span className="ln-guide-steps">
              <span><i>1</i>对方发来 IP、端口与配对码</span>
              <span><i>2</i>点本机卡的「复制」把凭证发回去</span>
              <span><i>3</i>点「添加设备」把对方凭证粘进去</span>
            </span>
          )}
        </span>
      </div>
      <div className="ln-tiles">
        <SelfTile svc={svc} onCopy={onCopy} />
        {peers.map((p) => (
          <PeerTile
            key={p.device_id}
            peer={p}
            active={target === p.device_id}
            onSelect={onSelect}
            onRemove={onRemove}
            onRepair={onRepair}
          />
        ))}
        <button type="button" className="ln-tile ln-tile-add" onClick={onAdd}>
          <span className="ln-tile-add-ico"><PlusOutlined /></span>
          <span className="ln-tile-add-txt">添加设备</span>
        </button>
      </div>
    </div>
  );
}

/** 发送卡底部的收件状态条：文件落在哪、已经落了多少 */
export function InboxBar({ inbox, count, bytes, onOpen }) {
  return (
    <div className="ln-inbox-bar">
      <span className="ln-inbox-k">收件目录</span>
      <span className="ln-inbox-path" title={inbox}>{inbox || '未设置'}</span>
      <span className="ln-inbox-stat">
        已接收 {count} 个 · {fmtSize(bytes)}
      </span>
      <Button size="small" type="text" icon={<FolderOpenOutlined />} onClick={onOpen}>
        打开
      </Button>
    </div>
  );
}

/** 大投放区：整个页面最重的一块。mode 决定它此刻说什么。
 *  off = 服务没开；no-target = 还没选设备；ready = 可以拖了。 */
export function DropZone({
  mode, targetName, dragOver, onDragOver, onDragLeave, onDrop, onPick, onEnable, onAdd,
}) {
  const ready = mode === 'ready';
  return (
    <div
      className={`ln-drop ln-drop-${mode}${dragOver ? ' over' : ''}`}
      onDragOver={ready ? onDragOver : undefined}
      onDragLeave={ready ? onDragLeave : undefined}
      onDrop={ready ? onDrop : undefined}
      onClick={ready ? onPick : undefined}
      role="button"
      tabIndex={ready ? 0 : -1}
      onKeyDown={(e) => {
        if (ready && (e.key === 'Enter' || e.key === ' ')) {
          e.preventDefault();
          onPick?.();
        }
      }}
    >
      {mode === 'off' ? (
        <>
          <div className="ln-drop-icon"><WifiOutlined /></div>
          <div className="ln-drop-title">传输服务未开启</div>
          <div className="ln-drop-sub">
            开启后本机会监听一个局域网端口用于接收文件；不用的时候关掉，
            端口立即释放，不对外暴露任何东西。
          </div>
          <Button type="primary" icon={<LinkOutlined />} onClick={onEnable}>
            开启传输
          </Button>
        </>
      ) : null}

      {mode === 'no-target' ? (
        <>
          <div className="ln-drop-icon"><DesktopOutlined /></div>
          <div className="ln-drop-title">先选一台接收设备</div>
          <div className="ln-drop-sub">
            在上方设备带里点一下目标电脑，就能把文件直接推过去。
            还没有设备的话，先和对方配对一次。
          </div>
          <Button icon={<LinkOutlined />} onClick={onAdd}>添加设备</Button>
        </>
      ) : null}

      {mode === 'ready' ? (
        <>
          <div className="ln-drop-icon"><InboxOutlined /></div>
          <div className="ln-drop-title">把文件拖到「{targetName}」</div>
          <div className="ln-drop-sub">
            或点击选择 · 文件直接推给对方，不经过云端
          </div>
          <Button
            icon={<FolderOpenOutlined />}
            onClick={(e) => { e.stopPropagation(); onPick?.(); }}
          >
            选择文件
          </Button>
        </>
      ) : null}
    </div>
  );
}

/** 传输记录的一行（收发共用一条，按方向标图标） */
export function TransferRow({ row, onCancel, onOpen, onOpenDir, onDelete, onDeleteRecord, onSaveInbox }) {
  const out = row.direction === 'out';
  const running = row.state === 'running';
  const failed = row.state === 'failed';
  const cancelled = row.state === 'cancelled';
  const done = row.state === 'done';
  const pct = Math.max(0, Math.min(100, Number(row.percent) || 0));
  const size = Number(row.size) || 0;
  const sent = Number(row.sent) || 0;
  const speed = row.speed || 0;
  // 速度没测出来时别显示「剩余 167722 小时」这种荒谬数字
  const eta = (running && out && speed > 0 && size > sent)
    ? fmtEta((size - sent) / speed) : '';

  const meta = failed ? (row.error || '传输失败')
    : cancelled ? '已取消'
      : `${fmtSize(sent)} / ${fmtSize(size)}${speed ? ` · ${fmtSpeed(speed)}` : ''}${eta ? ` · ${eta}` : ''}`;

  return (
    <div className={`ln-row${failed ? ' bad' : ''}${done ? ' ok' : ''}${running ? ' run' : ''}`}>
      <div className={`ln-row-icon tone-${fileTone(row.file_name)}`}>
        {TONE_ICON[fileTone(row.file_name)]}
      </div>
      <div className="ln-row-main">
        <div className="ln-row-name" title={row.file_name}>
          <span className={`ln-row-dir ${out ? 'out' : 'in'}`} title={out ? '发出' : '收到'}>
            {out ? <CloudUploadOutlined /> : <CloudDownloadOutlined />}
          </span>
          <span className="ln-row-fname">{row.file_name || '文件'}</span>
        </div>
        <div className="ln-row-meta">
          {meta}
          {row.peer_name ? ` · ${out ? '发给' : '来自'} ${row.peer_name}` : ''}
        </div>
        {running ? (
          <div className="ln-row-bar">
            {out ? (
              <Progress
                percent={pct}
                size="small"
                showInfo={false}
                strokeColor="var(--primary)"
              />
            ) : (
              <span className="ln-indet" title="正在接收" />
            )}
          </div>
        ) : null}
      </div>

      <div className="ln-row-acts">
        {running && out ? (
          <Button size="small" onClick={() => onCancel?.(row.id)}>取消</Button>
        ) : null}
        {failed ? <span className="ln-row-state bad">失败</span> : null}
        {cancelled ? <span className="ln-row-state">已取消</span> : null}
        {done && out ? <span className="ln-row-state ok">已完成</span> : null}
        {done && !out ? (
          <>
            <Tooltip title="打开文件">
              <Button
                size="small"
                type="text"
                icon={<ExportOutlined />}
                onClick={() => onOpen?.(row.local_path)}
              />
            </Tooltip>
            <Tooltip title="打开所在目录">
              <Button
                size="small"
                type="text"
                icon={<FolderOpenOutlined />}
                onClick={() => onOpenDir?.(row.local_path)}
              />
            </Tooltip>
            <Tooltip title="存入统一收件箱">
              <Button size="small" type="text" icon={<InboxOutlined />} onClick={() => onSaveInbox?.(row)} />
            </Tooltip>
            <Popconfirm
              title="删除这个文件？"
              description="文件会从收件目录里移除，记录也跟着清掉。"
              okText="删除"
              cancelText="取消"
              okButtonProps={{ danger: true }}
              onConfirm={() => onDelete?.(row)}
            >
              <Tooltip title="删除文件">
                <Button size="small" type="text" danger icon={<DeleteOutlined />} />
              </Tooltip>
            </Popconfirm>
          </>
        ) : null}
        {/* 传输中的不能删（先取消）；接收完成的上面已经有「删文件+记录」。
            其余（失败/已取消/已完成的发送、没落成文件的接收）只清记录不动文件。 */}
        {!running && !(done && !out) ? (
          <Popconfirm
            title="删除这条记录？"
            description="只清掉传输记录，不会动文件。"
            okText="删除"
            cancelText="取消"
            okButtonProps={{ danger: true }}
            onConfirm={() => onDeleteRecord?.(row)}
          >
            <Tooltip title="删除记录">
              <Button size="small" type="text" danger icon={<DeleteOutlined />} />
            </Tooltip>
          </Popconfirm>
        ) : null}
      </div>
    </div>
  );
}
