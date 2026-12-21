import React from 'react';
import { Select } from 'antd';
import { authorSelectOptions, splitAuthorFilter } from './gitUtils.js';

export default function AuthorFilterSelect({ value, onChange, authors, placeholder }) {
  const selected = splitAuthorFilter(value);
  return (
    <Select
      mode="multiple"
      allowClear
      showSearch
      optionFilterProp="label"
      style={{ width: '100%' }}
      placeholder={placeholder || '可多选上传人；留空 = 全部作者'}
      value={selected}
      onChange={(v) => onChange(splitAuthorFilter(v))}
      options={authorSelectOptions(selected, authors)}
    />
  );
}
