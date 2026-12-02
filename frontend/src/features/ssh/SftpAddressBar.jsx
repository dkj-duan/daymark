/* 共用位置栏：默认是可导航的面包屑，打开后在同一位置编辑路径或过滤文件。 */
import React, { useEffect, useRef, useState } from 'react';
import { Button, Input } from 'antd';
import { CloseOutlined, EditOutlined, EnterOutlined, FolderOpenOutlined, SearchOutlined } from '@ant-design/icons';
import { joinRemote, looksLikePath, resolveRemoteAddress } from './sftpFs.js';

function breadcrumbs(path) {
  const absolute = path.startsWith('/');
  let base = absolute ? '/' : '.';
  const items = [{ name: absolute ? '根目录' : '主目录', path: base }];
  for (const name of path.split('/')) {
    if (!name || name === '.') continue;
    base = joinRemote(base, name);
    items.push({ name, path: base });
  }
  return items;
}

export default function SftpAddressBar({ path, query, onFilter, onFilterEnter, onNavigate, connected }) {
  const [mode, setMode] = useState('');
  const [draft, setDraft] = useState(path);
  const field = useRef(null);
  const crumbList = useRef(null);
  const searchButton = useRef(null);
  const pathButton = useRef(null);
  const isPath = mode === 'path';
  const text = isPath ? draft : query;
  const canNavigate = !!text.trim() && (isPath || looksLikePath(text));
  const items = breadcrumbs(path);

  useEffect(() => { setMode(''); setDraft(path); }, [path]);
  useEffect(() => {
    if (mode) field.current?.focus({ cursor: isPath ? 'all' : 'end' });
    else if (crumbList.current) crumbList.current.scrollLeft = crumbList.current.scrollWidth;
  }, [mode, isPath, path]);

  const editPath = () => { setDraft(path); onFilter(''); setMode('path'); };
  const close = (restoreFocus) => {
    setMode('');
    onFilter('');
    if (restoreFocus) requestAnimationFrame(() => (isPath ? pathButton : searchButton).current?.focus());
  };
  const submit = () => {
    if (!canNavigate) { if (!isPath) onFilterEnter(); return; }
    const destination = resolveRemoteAddress(text, path);
    if (destination === path) { close(true); return; }
    onFilter('');
    onNavigate(destination);
    if (!isPath) { setDraft(text); setMode('path'); }
  };

  return (
    <div className="ssh-fm-address" onBlur={(event) => {
      if (!event.currentTarget.contains(event.relatedTarget) && !isPath && !query) setMode('');
    }}>
      {mode ? (
        <>
          <Input ref={field} variant="borderless" size="small"
            prefix={isPath ? <FolderOpenOutlined /> : <SearchOutlined />}
            aria-label={isPath ? '远程路径' : '过滤文件或输入路径'}
            placeholder={isPath ? '输入远程路径' : '过滤文件或输入路径'}
            value={text} onChange={(event) => (isPath ? setDraft : onFilter)(event.target.value)}
            onPressEnter={(event) => { if (!event.nativeEvent.isComposing) submit(); }}
            onKeyDown={(event) => {
              if (event.key !== 'Escape' || event.nativeEvent.isComposing) return;
              event.preventDefault();
              event.stopPropagation();
              close(true);
            }} />
          {canNavigate && <Button size="small" type="text" icon={<EnterOutlined />}
            title="前往目录" aria-label="前往目录" onClick={submit} />}
          <Button size="small" type="text" icon={<CloseOutlined />}
            title="返回路径显示" aria-label="返回路径显示" onClick={() => close(true)} />
        </>
      ) : (
        <>
          <FolderOpenOutlined className="ssh-fm-address-icon" />
          <nav ref={crumbList} className="ssh-sftp-crumbs" aria-label="远程目录路径">
            {items.map((item, index) => {
              const current = index === items.length - 1;
              return <span key={item.path} className="crumb">
                {index > 0 && <span className="sep" aria-hidden="true">/</span>}
                <button type="button" className={current ? 'on' : undefined} title={item.path}
                  disabled={!connected} aria-current={current ? 'location' : undefined}
                  onClick={current ? editPath : () => onNavigate(item.path)}>{item.name}</button>
              </span>;
            })}
          </nav>
          <Button ref={pathButton} size="small" type="text" icon={<EditOutlined />} title="编辑远程路径"
            aria-label="编辑远程路径" disabled={!connected} onClick={editPath} />
          <Button ref={searchButton} size="small" type="text" icon={<SearchOutlined />} title="搜索当前目录"
            aria-label="搜索当前目录" disabled={!connected} onClick={() => setMode('filter')} />
        </>
      )}
    </div>
  );
}
