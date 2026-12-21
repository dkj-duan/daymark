import React, { useMemo, useState } from 'react';
import { Button, Dropdown } from 'antd';
import { SortAscendingOutlined } from '@ant-design/icons';
import { fmIcon, tailPath } from '../../features/files/fmShared.jsx';
import { Hi } from '../../lib/search.jsx';
import { fmtBytes } from '../upload/constants.jsx';
import { sortArrow } from './fmPrefs.js';

const SR_SORT_LABELS = { rel: '默认相关', name: '名称', size: '大小', mtime: '修改时间' };

/** 全盘搜索结果视图：支持按相关度/名称/大小/修改时间排序 + 单一共享右键菜单。 */
export default function FmSearchView({
  searchRes, searching, idx, hlTokens, sActive, sSel, cutPaths,
  listRef, onKeyDown, onClearSel, onRowClick, onContextMenu,
  onOpenHit, onRevealHit, onCopyMove, onDelete, selectedSearch,
}) {
  const [srSort, setSrSort] = useState('rel');
  const [srDir, setSrDir] = useState(-1);

  const sortedHits = useMemo(() => {
    const raw = searchRes?.results || [];
    if (srSort === 'rel') return raw;
    const out = [...raw];
    out.sort((a, b) => {
      let r = 0;
      if (srSort === 'size') r = (a.size || 0) - (b.size || 0);
      else if (srSort === 'mtime') r = (a.mtime || 0) - (b.mtime || 0);
      else r = String(a.name || '').localeCompare(String(b.name || ''), 'zh-Hans-CN', { numeric: true });
      return srDir * r;
    });
    return out;
  }, [searchRes, srSort, srDir]);

  return (
    <div className="fm-searchres switch-enter">
      {searchRes.error ? <div className="fm-search-err">{searchRes.error}</div> : null}
      {(searchRes.parsed?.errors || []).length ? (
        <div className="fm-search-err">
          {searchRes.parsed.errors.map((er) => <div key={er}>{er}</div>)}
        </div>
      ) : null}

      <div className="fm-status">
        <span>
          {searching ? '搜索中…'
            : (searchRes.total > sortedHits.length
              ? `共 ${searchRes.total} 项（显示前 ${sortedHits.length}）`
              : `找到 ${sortedHits.length} 项`)}
        </span>
        {sSel.size ? <span> · 已选 {sSel.size} 项</span> : null}
        <Dropdown
          trigger={['click']}
          menu={{
            selectable: true,
            selectedKeys: [srSort],
            items: Object.keys(SR_SORT_LABELS).map((k) => ({
              key: k,
              label: `${SR_SORT_LABELS[k]}${srSort === k && k !== 'rel' ? ` ${sortArrow(srDir)}` : ''}`,
            })),
            onClick: ({ key }) => {
              if (key === 'rel') setSrSort('rel');
              else if (srSort === key) setSrDir(-srDir);
              else { setSrSort(key); setSrDir(key === 'name' ? 1 : -1); }
            },
          }}
        >
          <button type="button" className="fm-sort-btn">
            <SortAscendingOutlined /> {SR_SORT_LABELS[srSort]} {srSort !== 'rel' ? sortArrow(srDir) : ''}
          </button>
        </Dropdown>
        <span className="fm-spacer" />
        {sSel.size ? (
          <span className="fm-selacts">
            <Button size="small" onClick={() => onCopyMove('copy', selectedSearch)}>复制到…</Button>
            <Button size="small" onClick={() => onCopyMove('move', selectedSearch)}>移动到…</Button>
            <Button size="small" danger onClick={() => onDelete(selectedSearch)}>删除</Button>
            <Button size="small" type="text" onClick={onClearSel}>取消选择</Button>
          </span>
        ) : (
          <span className="fm-status-tip">双击打开 · 空格预览 · 右键更多操作</span>
        )}
      </div>

      <div
        className="fm-list fm-scroll"
        ref={listRef}
        tabIndex={0}
        onKeyDown={onKeyDown}
        onClick={(e) => { if (e.target === e.currentTarget) onClearSel(); }}
      >
        {searching ? (
          <div className="fm-empty">搜索中…</div>
        ) : (!searchRes.error && sortedHits.length === 0) ? (
          <div className="fm-empty">
            {idx && !idx.count
              ? (idx.last_at ? '索引里还没有文件——点右上角检查索引目录' : '索引还没有建立——点右上「建立索引」')
              : '没有匹配结果，试试更短的关键词或换语法'}
          </div>
        ) : sortedHits.map((hit, i) => {
          const [icon, tone] = fmIcon(hit.kind, hit.ext || '');
          return (
            <div
              key={hit.path}
              data-name={hit.name}
              className={`fm-row fm-srow${i === sActive ? ' act' : ''}${sSel.has(hit.path) ? ' on' : ''}${cutPaths?.has(String(hit.path).toLowerCase()) ? ' fm-cut' : ''}`}
              onClick={(ev) => onRowClick(ev, hit, i, sortedHits)}
              onContextMenu={(ev) => onContextMenu(ev, hit, i, sortedHits)}
              onDoubleClick={() => onOpenHit(hit)}
            >
              <span className={`fm-ico fm-t-${tone}`}>{icon}</span>
              <span className="fm-name" title={hit.path}>
                <span className="fm-sname">
                  <Hi text={hit.name} q={hlTokens} />
                  {hit.match === 'pinyin' ? <span className="fm-badge" title="拼音命中">拼</span> : null}
                  {hit.match === 'content' ? <span className="fm-badge" title="正文命中">文</span> : null}
                </span>
                <span className="fm-spath">{tailPath(hit.dir || '')}</span>
              </span>
              <span className="fm-size">{hit.is_dir ? '' : fmtBytes(hit.size)}</span>
              <button
                type="button"
                className="fm-locate"
                onClick={(ev) => { ev.stopPropagation(); onRevealHit(hit); }}
              >
                定位
              </button>
            </div>
          );
        })}
      </div>
    </div>
  );
}
