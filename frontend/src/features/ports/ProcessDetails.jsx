import React, { useEffect, useState } from 'react';
import { App, Button } from 'antd';
import { AimOutlined, CopyOutlined, StopOutlined } from '@ant-design/icons';
import { api } from '../../lib/api.js';
import { fmtMemory } from './processModel.js';

export function ProcessIcon({ src, row }) {
  if (src) return <img className="pm-icon" src={src} alt="" />;
  return <span className="pm-icon" aria-hidden="true">{row.name.slice(0, 1).toUpperCase()}</span>;
}

export default function ProcessDetails({ row, index, icon, compact, locate, openPort, poll, selfPid }) {
  const { message, modal } = App.useApp();
  const [detail, setDetail] = useState(null);
  const [killing, setKilling] = useState(false);
  const { key, pid } = row;

  useEffect(() => {
    if (!pid) return undefined;
    const controller = new AbortController();
    const { signal } = controller;
    api('GET', '/api/processes/detail?pid=' + pid, undefined, { signal }).then((data) => {
      if (!signal.aborted) setDetail({ key, path: data.process?.key === key ? data.process.path : '' });
    }).catch(() => {
      if (!signal.aborted) setDetail({ key, path: '' });
    });
    return () => controller.abort();
  }, [key, pid]);

  const path = key === detail?.key ? detail.path : null;
  const parent = row.tree_parent ? index.byPid.get(row.tree_parent) : null;
  const children = index.children.get(row.pid) || [];

  async function copyPath() {
    try {
      await navigator.clipboard.writeText(path);
      message.success('已复制路径');
    } catch { message.error('复制失败，请手动复制路径'); }
  }

  function confirmStop() {
    modal.confirm({
      title: '结束进程及其子进程？',
      content: <div className="pm-confirm">
        <p>{row.name} · PID {pid}</p>
        {path && <p>{path}</p>}
        将强制结束该进程和它的子进程，未保存的数据可能丢失。
      </div>,
      okText: '确认结束', okButtonProps: { danger: true }, cancelText: '取消',
      onOk: async () => {
        setKilling(true);
        try {
          await api('POST', '/api/processes/kill', { pid, key });
          message.success('进程已结束');
        } catch (e) {
          message.error(e.message);
        } finally {
          setKilling(false);
          poll.refresh();
        }
      },
    });
  }

  return (
    <aside className="card pm-side" aria-label="进程详情">
      {!compact && <h3>进程详情</h3>}
      <div className="pm-identity">
        <ProcessIcon row={row} src={icon} />
        <div><strong className="pm-detail-name" title={row.name}>{row.name}</strong>
          <span>PID {pid} · {row.gui ? '窗口应用' : '后台进程'}</span>
        </div>
      </div>
      <div className="pm-resources">
        <div><span>CPU</span><b>{row.cpu_pct}%</b></div>
        <div><span>内存</span><b>{fmtMemory(row.mem_mb)}</b></div>
      </div>
      <Button block icon={<AimOutlined />} onClick={() => locate(row)}>定位到进程树</Button>
      <dl>
        <div><dt>父进程</dt><dd>{parent
          ? <button type="button" onClick={() => locate(parent)}>{parent.name} · {parent.pid}</button>
          : row.parent ? 'PID ' + row.parent + '（不可用）' : '无'}</dd></div>
        <div><dt>直接子进程</dt><dd>{children.length
          ? <button type="button" onClick={() => locate(row, true)}>展开 {children.length} 个</button>
          : '无'}</dd></div>
        <div><dt>TCP 已连接</dt><dd>{row.established || 0}</dd></div>
        <div><dt>TCP 监听</dt><dd>{row.listen_ports.length
          ? row.listen_ports.map((port) => <button type="button" key={port} onClick={() => openPort(port, pid)}>{port}</button>)
          : '无'}</dd></div>
      </dl>
      <div className="pm-path">
        <div>可执行文件{path && <Button size="small" type="text" aria-label="复制路径" icon={<CopyOutlined />} onClick={copyPath} />}</div>
        <code>{path || (path == null && pid ? '正在读取…' : '无法获取路径')}</code>
      </div>
      {pid === selfPid ? <p className="pm-protected">日迹自身进程，已保护</p> : (
        <Button block danger icon={<StopOutlined />} disabled={!pid || !!poll.error || poll.busy}
          loading={killing} onClick={confirmStop}>结束进程</Button>
      )}
    </aside>
  );
}
