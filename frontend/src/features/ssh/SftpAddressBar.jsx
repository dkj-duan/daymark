import React, { useEffect, useRef, useState } from 'react';
import { Button, Dropdown, Input } from 'antd';
import {
  ArrowLeftOutlined, ArrowRightOutlined, ArrowUpOutlined, CloseOutlined, EditOutlined,
  EnterOutlined, HomeOutlined, RightOutlined, SearchOutlined, StarFilled, StarOutlined,
} from '@ant-design/icons';
import { looksLikePath, parentRemote, pathSegments, resolveRemoteAddress } from './sftpFs.js';
import { readPref, writePref } from './workspace.js';

function DirectoryPins({ hostKey, path, disabled, onNavigate }) {
  const storageKey = 'directories_' + hostKey;
  const [pins, setPins] = useState(() => {
    const saved = readPref(storageKey, []);
    return Array.isArray(saved) ? saved.filter(p => typeof p === 'string') : [];
  });
  const pinned = pins.includes(path);
  const toggle = () => {
    const next = pinned ? pins.filter(p => p !== path) : [path, ...pins];
    setPins(next);
    writePref(storageKey, next);
  };
  const items = [
    { key: 'pin', label: pinned ? '取消收藏当前目录' : '收藏当前目录', onClick: toggle },
    { key: 'home', icon: <HomeOutlined />, label: '用户主目录', onClick: () => onNavigate('.') },
    ...(pins.length ? [{ type: 'divider' }] : []),
    ...pins.map(p => ({ key: p, label: <span className="sf-pin" title={p}>{p}</span>, onClick: () => onNavigate(p) })),
  ];
  return <Dropdown menu={{ items }} trigger={['click']} disabled={disabled} overlayClassName="sf-pins">
    <Button type="text" size="small" aria-label="常用目录" title="常用目录" disabled={disabled}
      icon={pinned ? <StarFilled className="sf-pinned" /> : <StarOutlined />} />
  </Dropdown>;
}

export default function SftpAddressBar({ path, query, onFilter, onFilterEnter, onNavigate,
  connected, busy, history, hostKey }) {
  const [mode, setMode] = useState('crumbs');
  const [draft, setDraft] = useState(path);
  const field = useRef(null);
  const crumbs = useRef(null);
  const filtering = mode === 'filter';
  const disabled = !connected || busy;
  const value = filtering ? query : draft;
  const finish = () => { onFilter(''); setMode('crumbs'); };
  const start = next => { setDraft(path); setMode(next); };
  useEffect(() => { setDraft(path); setMode('crumbs'); }, [path]);
  useEffect(() => {
    if (mode !== 'crumbs') field.current?.focus({ cursor: 'all' });
    else if (crumbs.current) crumbs.current.scrollLeft = crumbs.current.scrollWidth;
  }, [mode, path]);

  const submit = () => {
    if (filtering && !looksLikePath(value)) { onFilterEnter(); return; }
    const destination = resolveRemoteAddress(value, path);
    if (destination && destination !== path) onNavigate(destination);
    finish();
  };
  const step = (n, label, icon) => {
    const dest = history?.paths[history.index + n];
    return <Button type="text" size="small" icon={icon} disabled={disabled || !dest} title={dest ? label + ' · ' + dest : label}
      aria-label={label} onClick={() => onNavigate(dest, n)} />;
  };
  return <>
    <div className="sf-navigation">
      {step(-1, '后退', <ArrowLeftOutlined />)}
      {step(1, '前进', <ArrowRightOutlined />)}
      <Button size="small" type="text" icon={<ArrowUpOutlined />} disabled={disabled || path === '/'}
        title="上一级目录" aria-label="上一级目录" onClick={() => onNavigate(parentRemote(path))} />
    </div>
    <div className="ssh-fm-address">
      {mode === 'crumbs' ? <>
        <nav className="sf-crumbs" aria-label="远程目录路径" ref={crumbs}
          onClick={e => { if (connected && e.target === e.currentTarget) start('path'); }}>
          {pathSegments(path).map((part, i) => <React.Fragment key={part.path}>
            {i > 0 && <RightOutlined />}
            <button type="button" disabled={disabled} title={part.path} aria-current={part.path === path ? 'page' : undefined}
              onClick={() => part.path === path ? start('path') : onNavigate(part.path)}>{part.name}</button>
          </React.Fragment>)}
        </nav>
        <Button type="text" size="small" icon={<EditOutlined />} title="编辑远程路径" aria-label="编辑远程路径"
          disabled={!connected} onClick={() => start('path')} />
        <Button type="text" size="small" icon={<SearchOutlined />} title="搜索当前目录" aria-label="搜索当前目录"
          disabled={!connected} onClick={() => start('filter')} />
      </> : <>
        <Input ref={field} variant="borderless" size="small" disabled={!connected} value={value}
          aria-label={filtering ? '过滤文件或输入路径' : '远程路径'}
          placeholder={filtering ? '过滤文件或输入路径' : '输入远程路径并回车'}
          onChange={e => (filtering ? onFilter : setDraft)(e.target.value)}
          onPressEnter={e => { if (!e.nativeEvent.isComposing) submit(); }}
          onKeyDown={e => { if (e.key === 'Escape' && !e.nativeEvent.isComposing) finish(); }} />
        <Button type="text" size="small" icon={<EnterOutlined />} aria-label="前往目录" title="前往目录"
          disabled={disabled || !value.trim()} onClick={submit} />
        <Button type="text" size="small" icon={<CloseOutlined />} aria-label="退出编辑" onClick={finish} />
      </>}
      {hostKey && <DirectoryPins key={hostKey} hostKey={hostKey} path={path} disabled={disabled} onNavigate={onNavigate} />}
    </div>
  </>;
}
