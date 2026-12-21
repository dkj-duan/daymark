import React, { useEffect, useRef, useState } from 'react';
import { Button, Input, Tooltip } from 'antd';
import {
  ArrowLeftOutlined, ArrowRightOutlined, ArrowUpOutlined, EditOutlined,
  HomeOutlined, PlusOutlined, SearchOutlined,
} from '@ant-design/icons';

/** 统一导航栏（Row 1）：← → ↑ ⌂ + 可编辑面包屑地址栏 + 内联目录过滤 + 新建标签页。
 *  对齐 Windows 11 资源管理器 / macOS Finder 的单行顶部导航布局，告别多层堆叠。 */
export default function FmAddressBar({
  path, parent, crumbs, canBack, canForward,
  onBack, onForward, onUp, onHome, onNavigate, editSignal,
  filterValue, onFilterChange, filterRef, onAddTab, showAddTab,
}) {
  const [editing, setEditing] = useState(false);
  const [draft, setDraft] = useState('');
  const inputRef = useRef(null);

  useEffect(() => {
    if (!editSignal) return;
    setDraft(path || '');
    setEditing(true);
    requestAnimationFrame(() => {
      inputRef.current?.focus();
      inputRef.current?.select();
    });
  }, [editSignal, path]);

  const startEdit = () => {
    setDraft(path || '');
    setEditing(true);
    requestAnimationFrame(() => {
      inputRef.current?.focus();
      inputRef.current?.select();
    });
  };

  const commit = () => {
    const val = draft.trim();
    setEditing(false);
    if (val && val !== path) onNavigate(val);
    else if (!val && path) onHome();
  };

  return (
    <div className="fm-navrow">
      <div className="fm-crumbs">
        <div className="fm-nav-btns">
          <Button size="small" type="text" icon={<ArrowLeftOutlined />} disabled={!canBack} title="后退（Alt+←）" onClick={onBack} />
          <Button size="small" type="text" icon={<ArrowRightOutlined />} disabled={!canForward} title="前进（Alt+→）" onClick={onForward} />
          <Button size="small" type="text" icon={<ArrowUpOutlined />} disabled={!parent} title="上一级（Alt+↑ / Backspace）" onClick={() => parent && onNavigate(parent)} />
          <Button size="small" type="text" icon={<HomeOutlined />} title="起始页" onClick={onHome} />
        </div>
        <span className="fm-nav-sep" />

        {editing ? (
          <Input
            ref={inputRef}
            size="small"
            variant="borderless"
            className="fm-addr-input"
            value={draft}
            placeholder="输入或粘贴完整路径，回车直达"
            onChange={(e) => setDraft(e.target.value)}
            onPressEnter={commit}
            onBlur={() => setEditing(false)}
            onKeyDown={(e) => {
              if (e.key === 'Escape') {
                e.preventDefault();
                e.stopPropagation();
                setEditing(false);
              }
            }}
          />
        ) : (
          <div
            className="fm-crumb-track fm-scroll-x"
            onClick={(e) => { if (e.target === e.currentTarget) startEdit(); }}
            title="点击空白处或按 Ctrl+L 输入路径"
          >
            {crumbs.map((seg, i) => (
              <React.Fragment key={seg.path}>
                {i > 0 ? <span className="fm-crumb-sep">›</span> : null}
                <button
                  type="button"
                  className={`fm-crumb${i === crumbs.length - 1 ? ' last' : ''}`}
                  onClick={() => onNavigate(seg.path)}
                  title={seg.path}
                >
                  {seg.label}
                </button>
              </React.Fragment>
            ))}
          </div>
        )}

        {!editing && (
          <Button
            size="small"
            type="text"
            icon={<EditOutlined />}
            className="fm-addr-edit"
            title="编辑路径（Ctrl+L）"
            onClick={startEdit}
          />
        )}
      </div>

      <Input
        ref={filterRef}
        allowClear
        className="fm-nav-filter"
        prefix={<SearchOutlined />}
        placeholder="过滤当前目录"
        value={filterValue}
        onChange={(e) => onFilterChange(e.target.value)}
      />

      {showAddTab && (
        <Tooltip title="新建标签页（Ctrl+T）">
          <Button
            type="text"
            className="fm-nav-addtab"
            icon={<PlusOutlined />}
            onClick={onAddTab}
          />
        </Tooltip>
      )}
    </div>
  );
}
