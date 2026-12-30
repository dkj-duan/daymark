import React, { useRef, useState } from 'react';
import { Button, Dropdown } from 'antd';
import {
  BorderHorizontalOutlined, BorderVerticleOutlined, CloseOutlined, CompressOutlined,
  ExpandOutlined, SendOutlined, SwapOutlined,
} from '@ant-design/icons';
import SshTermView from '../../pages/SshTermView.jsx';
import { readPref, sessionTitle, writePref } from './workspace.js';

const clamp = n => Math.max(25, Math.min(75, n));

export function SplitTools({ sessions, layout, dispatch, duplicate, broadcastOn = false, onToggleBroadcast }) {
  const { panes, active, direction, zoom } = layout;
  const columns = direction === 'columns';
  const items = sessions.filter(s => s.id !== active).map(s => ({
    key: s.id, label: sessionTitle(s, sessions),
    onClick: () => dispatch({ type: 'split', id: s.id, direction: 'columns' }),
  }));
  if (duplicate) {
    if (items.length) items.push({ type: 'divider' });
    items.push({ key: 'duplicate', label: '同主机新开会话并分屏', onClick: duplicate });
  }
  return panes.length ? <>
    {!zoom && panes.length >= 2 && onToggleBroadcast && (
      <Button
        type="text"
        size="small"
        icon={<SendOutlined />}
        className={`ssh-broadcast-btn${broadcastOn ? ' is-on' : ''}`}
        aria-pressed={broadcastOn}
        title={broadcastOn
          ? '分屏广播输入已开启：按键与命令将同步发送到所有分屏终端（点击关闭）'
          : '开启分屏广播输入：同时向当前分屏的所有活跃终端发送按键与命令'}
        onClick={onToggleBroadcast}
      >
        {broadcastOn ? '广播中' : '广播'}
      </Button>
    )}
    <Button type="text" size="small" icon={columns ? <BorderHorizontalOutlined /> : <BorderVerticleOutlined />}
      aria-label={columns ? '上下分屏' : '左右分屏'} title={columns ? '上下分屏' : '左右分屏'}
      onClick={() => dispatch({ type: 'rotate' })} />
    <Button type="text" size="small" icon={<SwapOutlined />} aria-label="交换位置" title="交换位置"
      onClick={() => dispatch({ type: 'swap' })} />
    <Button type="text" size="small" icon={<CloseOutlined />} aria-label="退出分屏" title="退出分屏，保留会话"
      onClick={() => dispatch({ type: 'single' })} />
  </> : <Dropdown menu={{ items }} trigger={['click']} disabled={!items.length}>
    <Button size="small" type="text" icon={<BorderVerticleOutlined />} disabled={!items.length}
      title={items.length ? '选择并排显示的会话' : '请先开启另一个会话'}>分屏</Button>
  </Dropdown>;
}

export default function TerminalPanes({
  sessions, layout, dispatch, fontSize, onMenu, broadcastOn = false, ...termProps
}) {
  const container = useRef(null);
  const [ratio, setRatio] = useState(() => clamp(Number(readPref('splitRatio', 50)) || 50));
  const { panes, active, direction, zoom } = layout;
  const divided = !!panes.length && !zoom;
  const rows = direction === 'rows';
  const update = n => { setRatio(clamp(n)); writePref('splitRatio', clamp(n)); };
  const move = event => {
    if (!event.currentTarget.hasPointerCapture(event.pointerId)) return;
    const box = container.current.getBoundingClientRect();
    const percent = rows ? (event.clientY - box.top) / box.height : (event.clientX - box.left) / box.width;
    setRatio(clamp(Math.round(percent * 100)));
  };
  return <div ref={container} className={`ssh-term-area sh-panes ${divided ? direction : 'single'}${divided && broadcastOn ? ' is-broadcast' : ''}`}
    style={{ '--sh-first': ratio + 'fr', '--sh-second': (100 - ratio) + 'fr' }}>
    {/* 保留每个会话对应的 xterm 实例，分屏、换位和放大只改网格位置。 */}
    {sessions.map(s => {
      const focused = active === s.id;
      const index = panes.indexOf(s.id);
      const shown = divided ? index >= 0 : focused;
      const title = sessionTitle(s, sessions);
      const activate = () => { if (!focused) dispatch({ type: 'select', id: s.id }); };
      return <section key={s.id} hidden={!shown} className={`sh-pane${focused ? ' current' : ''}${divided && broadcastOn && !s.closed ? ' is-broadcast' : ''}`}
        aria-label={title} style={{ gridArea: divided && index === 1 ? 'second' : 'first' }}
        onPointerDownCapture={activate} onFocusCapture={activate}>
        {!!panes.length && shown && <div className="sh-pane-title">
          <button type="button" onClick={() => termProps.termsRef.current[s.id]?.term.focus()}>
            <i className={`ssh-tab-dot${s.closed ? '' : ' live'}`} /><b title={s.label}>{title}</b>
          </button>
          {divided && broadcastOn && !s.closed && (
            <span className="sh-pane-broadcast-tag">同步输入</span>
          )}
          <Button type="text" size="small" icon={zoom ? <CompressOutlined /> : <ExpandOutlined />}
            title={zoom ? '还原分屏' : '放大此窗格'} aria-label={zoom ? '还原分屏' : '放大此窗格'}
            onClick={() => { activate(); dispatch({ type: 'zoom' }); }} />
        </div>}
        <SshTermView sid={s.id} active={shown} fontSize={fontSize} onReady={termProps.onReady}
          onDispose={termProps.onDispose} resizeRef={termProps.resizeRef} sendRef={termProps.sendRef}
          onContextMenu={payload => { activate(); onMenu(payload); }} />
      </section>;
    })}
    {divided && <div className="sh-divider" role="separator" tabIndex={0} aria-label="调整分屏比例"
      aria-orientation={rows ? 'horizontal' : 'vertical'} aria-valuemin={25} aria-valuemax={75} aria-valuenow={ratio}
      onPointerDown={e => { e.preventDefault(); e.currentTarget.setPointerCapture(e.pointerId); }}
      onPointerMove={move} onLostPointerCapture={() => writePref('splitRatio', ratio)}
      onDoubleClick={() => update(50)} title="拖动调整大小，双击平分"
      onKeyDown={e => {
        const keys = rows ? ['ArrowUp', 'ArrowDown'] : ['ArrowLeft', 'ArrowRight'];
        if (!keys.includes(e.key)) return;
        e.preventDefault();
        update(ratio + (e.key === keys[0] ? -5 : 5));
      }} />}
  </div>;
}
