import React, { useState } from 'react';
import { App, Button, Drawer, Empty, InputNumber, Segmented, Switch } from 'antd';
import {
  ArrowRightOutlined, CopyOutlined, HistoryOutlined, MinusOutlined, PlusOutlined,
  StarFilled, StarOutlined,
} from '@ant-design/icons';
import { address, scopes, watchKey } from './model.js';

export const clock = (at) => new Date(at).toLocaleTimeString('zh-CN', { hour12: false });

export function WatchButton({ row, monitor }) {
  const key = watchKey(row);
  const on = monitor.watched.has(key);
  const label = (on ? '取消关注 ' : '关注 ') + key.toUpperCase();
  return (
    <button type="button" className="ep-star" aria-label={label} title={label} aria-pressed={on}
      onClick={(e) => { e.stopPropagation(); monitor.toggleWatch(key); }}>
      {on ? <StarFilled /> : <StarOutlined />}
    </button>
  );
}

function EventList({ items, onLocate }) {
  if (!items.length) return <div className="ep-quiet">暂无变化</div>;
  return items.map(({ row, added, at }, index) => (
    <button key={at + '/' + row.key + '/' + index} className="ep-event" type="button"
      title={address(row) + ' · ' + row.name + ' · PID ' + (row.pid || '未知') + '，点击查看当前占用'}
      onClick={() => onLocate(watchKey(row))}>
      <span className={'ep-mark ' + (added ? 'is-new' : '')}>
        {added ? <PlusOutlined /> : <MinusOutlined />}
      </span>
      <span className="ep-cut">
        <strong>{row.proto.toUpperCase()} {row.port}</strong> {added ? '新增' : '移除'}
        <small className="ep-cut">{row.name} · {row.pid || '—'} · {address(row)}</small>
      </span>
      <time title={new Date(at).toLocaleString()}>{clock(at)}</time>
    </button>
  ));
}

export function Details({ row, monitor, openProcess, onLocate, onHistory, compact }) {
  const { message } = App.useApp();
  const peers = row?.pid ? monitor.snapshot.ports.filter((r) => r.pid === row.pid) : [];
  const others = [...new Set(peers.map(watchKey))].filter((key) => key !== watchKey(row));

  async function copy() {
    try {
      await navigator.clipboard.writeText(address(row));
      message.success('已复制本地地址');
    } catch { message.error('复制失败，请选中地址后手动复制'); }
  }

  return (
    <aside className="ep-side card" aria-label="端口详情">
      <section>
        {!compact && <h3>端口详情</h3>}
        {!row ? <div className="ep-quiet">选择端点查看占用情况</div> : (
          <>
            <div className="ep-number">
              <b>{row.port}</b>
              <span>{row.proto === 'tcp' ? 'TCP 监听' : 'UDP 绑定'}</span>
              <WatchButton row={row} monitor={monitor} />
            </div>
            <div className="ep-address">
              <code>{address(row)}</code>
              <Button aria-label="复制本地地址" title="复制本地地址" type="text" size="small"
                icon={<CopyOutlined />} onClick={copy} />
            </div>
            <dl>
              <div><dt>绑定范围</dt><dd>{scopes[row.scope]}{row.family ? ' · IPv' + row.family : ''}</dd></div>
              <div><dt>占用进程</dt><dd>{row.name}</dd></div>
              <div><dt>PID</dt><dd>{row.pid || '未知'}</dd></div>
            </dl>
            {others.length > 0 && (
              <div className="ep-peers">
                <span>同进程其他端口</span>
                {others.slice(0, 5).map((key) => (
                  <button type="button" key={key} onClick={() => onLocate(key, row.pid)}>{key.toUpperCase()}</button>
                ))}
                {others.length > 5 && <span>等 {others.length} 个</span>}
              </div>
            )}
            {row.scope === 'all' && <p>绑定所有接口，实际可达性还取决于网络和防火墙配置。</p>}
            <Button block disabled={!row.pid || !!monitor.error} onClick={() => openProcess(row.pid)}>
              查看进程 <ArrowRightOutlined />
            </Button>
          </>
        )}
      </section>
      <section>
        <h3><HistoryOutlined /> 最近变化
          <Button size="small" type="link" onClick={onHistory}>全部记录</Button>
        </h3>
        <EventList items={monitor.events.slice(0, 4)} onLocate={onLocate} />
      </section>
    </aside>
  );
}

function WatchList({ monitor, onLocate }) {
  const [proto, setProto] = useState('tcp');
  const [port, setPort] = useState(null);
  const key = proto + ':' + port;
  const counts = new Map();
  for (const row of monitor.snapshot?.ports || []) {
    counts.set(watchKey(row), (counts.get(watchKey(row)) || 0) + 1);
  }
  const exists = monitor.watched.has(key);
  return (
    <>
      <p>按协议和端口号关注。端口页自动刷新时，首次占用或最后一个绑定消失会在页面内提醒。关注列表保存在本机。</p>
      <form className="ep-watch-form" onSubmit={(e) => {
        e.preventDefault();
        if (exists || !Number.isInteger(port) || port < 1 || port > 65535) return;
        monitor.toggleWatch(key);
        setPort(null);
      }}>
        <Segmented options={['TCP', 'UDP']} value={proto.toUpperCase()} onChange={(v) => setProto(v.toLowerCase())} />
        <InputNumber placeholder="端口号" aria-label="关注端口号" min={1} max={65535} precision={0}
          value={port} onChange={setPort} />
        <Button type="primary" htmlType="submit" disabled={exists || !port}>{exists ? '已关注' : '添加'}</Button>
      </form>
      {monitor.watched.size === 0 && <Empty description="还没有关注的端口" image={Empty.PRESENTED_IMAGE_SIMPLE} />}
      {[...monitor.watched].map((item) => (
        <div className="ep-rule" key={item}>
          <button type="button" onClick={() => onLocate(item)}>{item.toUpperCase()}</button>
          <span>{!monitor.snapshot || monitor.error ? '状态未知'
            : counts.has(item) ? counts.get(item) + ' 个端点' : '未占用'}</span>
          <Button size="small" type="text" onClick={() => monitor.toggleWatch(item)}>取消关注</Button>
        </div>
      ))}
    </>
  );
}

export function PortDrawer({ panel, close, monitor, onLocate }) {
  const [onlyWatched, setOnlyWatched] = useState(false);
  const history = panel === 'history';
  const items = onlyWatched ? monitor.events.filter((e) => monitor.watched.has(watchKey(e.row))) : monitor.events;
  return (
    <Drawer title={history ? '变化记录' : '关注管理'} width={420} open={!!panel} onClose={close}>
      <div className="ep-drawer">
        {history ? (
          <>
            <p>对比本页相邻的成功快照，保留最近 200 条端点变化。时间为发现时间，采样间隔内短暂出现的端点可能未记录。</p>
            <div className="ep-log-actions">
              <Switch size="small" checked={onlyWatched} onChange={setOnlyWatched} aria-label="仅看已关注" />仅看已关注
              <Button type="text" size="small" disabled={!monitor.events.length} onClick={monitor.clearEvents}>清空记录</Button>
            </div>
            <EventList items={items} onLocate={onLocate} />
          </>
        ) : <WatchList monitor={monitor} onLocate={onLocate} />}
      </div>
    </Drawer>
  );
}
