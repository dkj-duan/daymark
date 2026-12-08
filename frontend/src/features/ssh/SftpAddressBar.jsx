import React, { useEffect, useRef, useState } from 'react';
import { Button, Input } from 'antd';
import { EnterOutlined, FolderOpenOutlined, SearchOutlined } from '@ant-design/icons';
import { looksLikePath, resolveRemoteAddress } from './sftpFs.js';

export default function SftpAddressBar({ path, query, onFilter, onFilterEnter, onNavigate, connected }) {
  const [mode, setMode] = useState('path');
  const [draft, setDraft] = useState(path);
  const field = useRef(null);
  const previousMode = useRef(mode);
  const isPath = mode === 'path';
  const value = isPath ? draft : query;
  const canNavigate = !!value.trim() && (isPath || looksLikePath(value));

  useEffect(() => { setDraft(path); }, [path]);
  useEffect(() => {
    if (previousMode.current === mode) return;
    previousMode.current = mode;
    requestAnimationFrame(() => field.current?.focus({ cursor: 'all' }));
  }, [mode]);

  const submit = () => {
    if (!canNavigate) {
      if (!isPath) onFilterEnter();
      return;
    }
    const destination = resolveRemoteAddress(value, path);
    if (destination !== path) onNavigate(destination);
    onFilter('');
    setMode('path');
  };

  return (
    <div className="ssh-fm-address">
      {isPath ? <FolderOpenOutlined className="ssh-fm-address-icon" />
        : <SearchOutlined className="ssh-fm-address-icon" />}
      <Input ref={field} variant="borderless" size="small"
        aria-label={isPath ? '远程路径' : '过滤文件或输入路径'}
        placeholder={isPath ? '输入远程路径并回车' : '过滤文件或输入路径'}
        value={value}
        disabled={!connected}
        onChange={(event) => (isPath ? setDraft : onFilter)(event.target.value)}
        onPressEnter={(event) => { if (!event.nativeEvent.isComposing) submit(); }}
        onKeyDown={(event) => {
          if (event.key === 'Escape' && !event.nativeEvent.isComposing) {
            event.preventDefault();
            if (isPath) setDraft(path);
            else onFilter('');
            setMode('path');
          }
        }} />
      {canNavigate && <Button size="small" type="text" icon={<EnterOutlined />}
        title={isPath ? '前往目录' : '搜索/前往'} aria-label={isPath ? '前往目录' : '搜索/前往'}
        disabled={!connected} onClick={submit} />}
      <Button size="small" type="text"
        icon={isPath ? <SearchOutlined /> : <FolderOpenOutlined />}
        title={isPath ? '搜索当前目录' : '编辑远程路径'}
        aria-label={isPath ? '搜索当前目录' : '编辑远程路径'}
        disabled={!connected} onClick={() => {
          if (isPath) { onFilter(''); setMode('filter'); }
          else { onFilter(''); setMode('path'); }
        }} />
    </div>
  );
}
