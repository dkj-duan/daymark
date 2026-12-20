import React, { useState } from 'react';
import { Button, Input, Segmented, Select } from 'antd';
import { CheckSquareOutlined, FileTextOutlined, CalendarOutlined, BarChartOutlined,
  RobotOutlined, SearchOutlined, ArrowRightOutlined } from '@ant-design/icons';
import { templates, templateTask } from './automation.js';

const icons = [CheckSquareOutlined, FileTextOutlined, CalendarOutlined, BarChartOutlined];

export function TaskStart({ onDraft, onPlan }) {
  const [text, setText] = useState('');
  const submit = () => { if (text.trim()) onPlan(text.trim()); };
  return <section className="au-start">
    <div className="au-compose">
      <RobotOutlined />
      <Input variant="borderless" value={text} maxLength={2000} aria-label="描述自动化任务"
        onChange={e => setText(e.target.value)}
        onPressEnter={e => { if (!e.nativeEvent.isComposing && !e.repeat) submit(); }}
        placeholder="描述任务，例如每周五整理本周工作记录，列出成果和风险" />
      <Button type="primary" disabled={!text.trim()} onClick={submit}>生成流程 <ArrowRightOutlined /></Button>
    </div>
    <div className="au-templates">
      {templates.map((t, i) => {
        const Icon = icons[i];
        return <button type="button" key={t.name} onClick={() => onDraft(templateTask(t))}
          title={t.goal + ' · 创建后默认关闭调度'}>
          <Icon /><span><b>{t.name}</b><small>{t.prompt ? 'AI 生成' : '本地查询'} · {t.schedule.time}</small></span>
        </button>;
      })}
    </div>
  </section>;
}

export function TaskFilters({ tasks, options, setOptions }) {
  const set = data => setOptions(prev => ({ ...prev, ...data }));
  return <div className="au-filter">
    <Segmented value={options.filter} onChange={filter => set({ filter })} options={[
      { value: 'all', label: '全部 ' + tasks.length },
      { value: 'enabled', label: '已启用 ' + tasks.filter(t => t.enabled).length },
      { value: 'paused', label: '未启用 ' + tasks.filter(t => !t.enabled).length },
      { value: 'failed', label: '上次失败 ' + tasks.filter(t => t.last_status === 'failed').length },
    ]} />
    <Input prefix={<SearchOutlined />} value={options.search} allowClear placeholder="搜索名称、需求或节点"
      onChange={e => set({ search: e.target.value })} />
    <Select value={options.sort} onChange={sort => set({ sort })} aria-label="排序"
      options={[{ value: 'recent', label: '最近修改' }, { value: 'last', label: '最近运行' }, { value: 'name', label: '按名称' }]} />
  </div>;
}
