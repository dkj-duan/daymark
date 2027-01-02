import React from 'react';
import { Button, Dropdown, Segmented, Select, Tooltip } from 'antd';
import {
  AppstoreOutlined, DeleteOutlined, DownOutlined, EditOutlined,
  EyeInvisibleOutlined, EyeOutlined, FilterOutlined, FolderAddOutlined,
  MoreOutlined, PieChartOutlined, RobotOutlined, SortAscendingOutlined,
  TableOutlined, UnorderedListOutlined,
} from '@ant-design/icons';
import { SORT_LABELS, sortArrow, TYPE_FILTERS } from './fmPrefs.js';
import { fmtBytes } from '../upload/constants.jsx';

/**
 * 文件管理操作工具栏（新建 / 重命名 / 删除 / 更多 / 分析 / 类型筛选 / 隐藏项 / 视图切换）。
 */
export function FmToolbar({
  createMenu,
  moreMenu,
  selSize,
  onAiRename,
  onRename,
  onDelete,
  onOpenAnalysis,
  typeFilter,
  onTypeFilterChange,
  showHidden,
  onToggleHidden,
  viewMode,
  onViewModeChange,
}) {
  return (
    <div className="fm-bar">
      <Dropdown menu={createMenu} trigger={['click']}>
        <Button type="primary" size="small" className="fm-btn-new" icon={<FolderAddOutlined />}>
          新建 <DownOutlined />
        </Button>
      </Dropdown>
      <span className="fm-bar-sep" />
      <div className="fm-bar-group">
        <Button type="text" size="small" icon={<RobotOutlined />} disabled={!selSize} onClick={onAiRename}>
          AI 重命名
        </Button>
        <Button type="text" size="small" icon={<EditOutlined />} disabled={!selSize} onClick={onRename}>
          重命名
        </Button>
        <Button type="text" size="small" danger icon={<DeleteOutlined />} disabled={!selSize} onClick={onDelete}>
          删除
        </Button>
        <Dropdown menu={moreMenu} trigger={['click']} disabled={!selSize}>
          <Button type="text" size="small" icon={<MoreOutlined />} disabled={!selSize}>
            更多{selSize > 1 ? ` (${selSize})` : ''} <DownOutlined />
          </Button>
        </Dropdown>
      </div>
      <span className="fm-bar-sep" />
      <Button type="text" size="small" icon={<PieChartOutlined />} onClick={onOpenAnalysis}>
        分析
      </Button>

      <span className="fm-spacer" />

      <div className="fm-bar-right">
        <Select
          size="small"
          variant="filled"
          className="fm-type-select"
          value={typeFilter}
          onChange={onTypeFilterChange}
          suffixIcon={<FilterOutlined />}
          options={TYPE_FILTERS.map((tf) => ({ value: tf.key, label: tf.label }))}
        />
        <Tooltip title={showHidden ? '当前显示隐藏项（点击隐藏）' : '显示隐藏 / 系统文件'}>
          <Button
            size="small"
            type={showHidden ? 'primary' : 'text'}
            ghost={showHidden}
            icon={showHidden ? <EyeOutlined /> : <EyeInvisibleOutlined />}
            onClick={onToggleHidden}
          />
        </Tooltip>
        <Segmented
          size="small"
          value={viewMode}
          onChange={onViewModeChange}
          options={[
            { value: 'list', icon: <UnorderedListOutlined />, title: '双行列表' },
            { value: 'detail', icon: <TableOutlined />, title: '详情表格' },
            { value: 'grid', icon: <AppstoreOutlined />, title: '缩略图网格' },
          ]}
        />
      </div>
    </div>
  );
}

/**
 * 文件管理底部状态栏（计数 / 选中项 / 排序菜单 / 截断提示 / 快捷键提示）。
 */
export function FmStatusBar({
  visibleCount,
  selSize,
  selBytes = 0,
  selFiles = 0,
  selDirs = 0,
  sortKey,
  sortDir,
  onSort,
  truncated,
}) {
  return (
    <div className="fm-status">
      <span>共 {visibleCount} 项</span>
      {selSize ? (
        <span>
          {' · 已选 '}
          {selSize}
          {' 项'}
          {selFiles > 0 ? `（${fmtBytes(selBytes)}${selDirs ? `，含 ${selDirs} 文件夹` : ''}）` : ''}
        </span>
      ) : null}
      <Dropdown
        trigger={['click']}
        menu={{
          selectable: true,
          selectedKeys: [sortKey],
          items: Object.keys(SORT_LABELS).map((k) => ({
            key: k,
            label: `${SORT_LABELS[k]}${sortKey === k ? ` ${sortArrow(sortDir)}` : ''}`,
          })),
          onClick: ({ key }) => onSort(key),
        }}
      >
        <button type="button" className="fm-sort-btn">
          <SortAscendingOutlined /> {SORT_LABELS[sortKey]} {sortArrow(sortDir)}
        </button>
      </Dropdown>
      {truncated ? <span className="fm-warn"> · 已截断前 5000 项</span> : null}
      <span className="fm-spacer" />
      <span className="fm-status-tip fm-keys">
        <span><kbd>拖拽</kbd>移动（Ctrl复制）</span>
        <span><kbd>空格</kbd>预览</span>
        <span><kbd>Alt+←/→</kbd>前进后退</span>
        <span><kbd>Ctrl+L</kbd>地址栏</span>
        <span><kbd>Alt+P</kbd>检视栏</span>
      </span>
    </div>
  );
}
