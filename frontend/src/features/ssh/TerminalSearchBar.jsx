/* 只搜索当前 xterm 缓冲区，按需加载官方搜索扩展。 */
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { Button, Input } from 'antd';
import { CloseOutlined, DownOutlined, SearchOutlined, UpOutlined } from '@ant-design/icons';

const decorations = {
  matchBorder: '#d97706', matchOverviewRuler: '#d97706',
  activeMatchBorder: '#2563eb', activeMatchColorOverviewRuler: '#2563eb',
};

export default function TerminalSearchBar({ terminal, onClose }) {
  const inputRef = useRef(null);
  const [addon, setAddon] = useState(null);
  const [error, setError] = useState('');
  const [query, setQuery] = useState('');
  const [caseSensitive, setCaseSensitive] = useState(false);
  const [result, setResult] = useState(null);

  useEffect(() => {
    inputRef.current?.focus();
    let disposed = false;
    let search;
    let listener;
    import('@xterm/addon-search').then(({ SearchAddon }) => {
      if (disposed) return;
      if (!terminal) throw new Error('终端尚未就绪');
      search = new SearchAddon();
      terminal.loadAddon(search);
      listener = search.onDidChangeResults(setResult);
      setAddon(search);
    }).catch((failure) => {
      if (!disposed) setError(failure.message || '无法载入终端搜索');
    });
    return () => {
      disposed = true;
      listener?.dispose();
      search?.dispose();
    };
  }, [terminal]);

  const find = useCallback((previous) => {
    if (!addon) return;
    try {
      if (!query) {
        addon.clearDecorations();
        setResult(null);
        setError('');
        return;
      }
      const options = { caseSensitive, decorations };
      if (previous) addon.findPrevious(query, options);
      else addon.findNext(query, options);
      setError('');
    } catch (failure) {
      setError(failure.message || '终端搜索失败');
    }
  }, [addon, query, caseSensitive]);
  useEffect(() => { find(true); }, [find]);

  const count = !query || !result ? '' : result.resultCount === 0 ? '无匹配'
    : result.resultIndex < 0 ? `${result.resultCount} 项` : `${result.resultIndex + 1} / ${result.resultCount}`;
  return (
    <div className="ssh-term-search" role="search" aria-label="终端输出"
      onKeyDownCapture={(event) => {
        if (event.key !== 'Escape') return;
        event.preventDefault();
        event.stopPropagation();
        onClose();
      }}>
      <Input ref={inputRef} size="small" allowClear prefix={<SearchOutlined />}
        aria-label="搜索终端输出" placeholder="搜索当前会话的终端输出"
        value={query} onChange={(event) => setQuery(event.target.value)}
        onPressEnter={(event) => find(event.shiftKey)}
        onFocus={(event) => event.currentTarget.select()} />
      <span className="ssh-term-search-count" aria-live="polite">{error || count}</span>
      <Button size="small" type={caseSensitive ? 'primary' : 'text'} aria-label="区分大小写"
        title="区分大小写" aria-pressed={caseSensitive}
        onClick={() => {
          // 0.16 会在比较选项前覆盖上一组选项，手动清掉同一词的旧匹配。
          addon?.clearDecorations();
          setCaseSensitive(!caseSensitive);
          inputRef.current?.focus();
        }}>Aa</Button>
      <Button size="small" type="text" icon={<UpOutlined />} aria-label="上一个匹配"
        title="上一个匹配" disabled={!query || !addon} onClick={() => find(true)} />
      <Button size="small" type="text" icon={<DownOutlined />} aria-label="下一个匹配"
        title="下一个匹配" disabled={!query || !addon} onClick={() => find(false)} />
      <Button size="small" type="text" icon={<CloseOutlined />} aria-label="关闭终端搜索"
        title="关闭终端搜索" onClick={onClose} />
    </div>
  );
}
