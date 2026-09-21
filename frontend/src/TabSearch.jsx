import React, { useEffect, useRef } from 'react';
import { Input, Spin } from 'antd';
import { SearchOutlined } from '@ant-design/icons';

/* 标签页内搜索：输入即搜（防抖交给调用方），结果跨天时由用户点一条决定看哪天 */
export default function TabSearch({
  q, onQ, onSearch, items, busy, renderItem, onPick,
  placeholder = '搜索', hint, emptyText = '没有匹配的记录',
  align = 'left',
}) {
  const searching = !!String(q || '').trim();
  return (
    <div className={`tab-search${align === 'right' ? ' right' : ''}`}>
      <Input
        size="small"
        allowClear
        className="tab-search-input"
        placeholder={placeholder}
        prefix={<SearchOutlined style={{ color: 'var(--text3)' }} />}
        value={q}
        onChange={(e) => { onQ(e.target.value); onSearch(e.target.value); }}
        onPressEnter={() => onSearch(q)}
        onKeyDown={(e) => { if (e.key === 'Escape') { onQ(''); onSearch(''); } }}
      />
      {searching && (
        <div className="tab-search-panel">
          <div className="tsp-head">
            <span>
              {busy ? '搜索中…' : `${(items || []).length} 条匹配`}
              {hint ? <span className="tsp-hint">{hint}</span> : null}
            </span>
            <button type="button" className="tsp-exit" onClick={() => { onQ(''); onSearch(''); }}>
              退出搜索
            </button>
          </div>
          {busy && !items && <div className="tsp-loading"><Spin size="small" /></div>}
          {!busy && (items || []).length === 0 && <div className="tsp-empty">{emptyText}</div>}
          <div className="tsp-list">
            {(items || []).map((it, i) => (
              <button type="button" key={it.key || i} className="tsp-row" onClick={() => onPick(it)}>
                {renderItem(it)}
              </button>
            ))}
          </div>
        </div>
      )}
    </div>
  );
}

/* 从全局搜索精准跳进来时，把目标那条滚到视野里并描一圈 */
export function useFocusScroll(focusId, deps = []) {
  const done = useRef(null);
  useEffect(() => {
    if (!focusId || done.current === String(focusId)) return;
    done.current = String(focusId);
    const el = document.getElementById(`focus-${focusId}`);
    if (el) el.scrollIntoView({ block: 'center' });
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [focusId, ...deps]);
}
