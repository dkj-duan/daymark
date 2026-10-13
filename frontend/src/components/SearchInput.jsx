import React from 'react';
import { Input } from 'antd';
import { SearchOutlined } from '@ant-design/icons';

/**
 * 全站统一搜索框（唯一实现，页面/小窗都用它，别再自绘）。
 *
 * 规格真源：styles/misc.css 的 `.search-input`——浅灰底、圆角 10（small 8）、
 * 放大镜前缀、allowClear、悬浮转白、聚焦主色描边。
 * 剪贴板小窗是独立样式包，clipboard-popup.css 里有同规格副本（变量用 --cb-*）。
 *
 * 用法约定：
 * - 宽度由调用方 style / className 决定（如 `style={{ width: 200 }}` 或布局类）；
 * - 密集工具行 / 侧栏 / 弹层传 `size="small"`，页头 tools 一行用默认尺寸；
 * - 需要特殊前缀（如快速添加的 +）才传 `prefix` 覆盖放大镜。
 */
const SearchInput = React.forwardRef(function SearchInput(
  { prefix = <SearchOutlined />, className = '', ...rest },
  ref,
) {
  return (
    <Input
      ref={ref}
      allowClear
      prefix={prefix}
      {...rest}
      className={`search-input${className ? ` ${className}` : ''}`}
    />
  );
});

export default SearchInput;
