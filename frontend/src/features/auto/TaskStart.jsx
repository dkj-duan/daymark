import React, { useState } from 'react';
import { Button, Input, Segmented, Select } from 'antd';
import {
  AlertOutlined, ApiOutlined, ArrowRightOutlined, BarChartOutlined,
  CalendarOutlined, CheckSquareOutlined, CloudServerOutlined,
  FileTextOutlined, FireOutlined, RobotOutlined, SearchOutlined,
} from '@ant-design/icons';
import { templates, templateTask } from './automation.js';

const ICON_MAP = {
  todo: CheckSquareOutlined,
  report: FileTextOutlined,
  calendar: CalendarOutlined,
  fire: FireOutlined,
  alert: AlertOutlined,
  api: ApiOutlined,
  ssh: CloudServerOutlined,
  chart: BarChartOutlined,
};

function tplSub(t) {
  const s = t.schedule || {};
  const when = s.kind === 'cron' ? `Cron ${s.expr}`
    : s.kind === 'event' ? '事件触发'
      : s.time || '';
  return `${t.category || '模板'} · ${when}`;
}

export function TaskStart({ onDraft, onPlan }) {
  const [text, setText] = useState('');
  const [cat, setCat] = useState('全部');
  const submit = () => { if (text.trim()) onPlan(text.trim()); };
  const cats = ['全部', '日常', '研发', '运维', '效率'];
  const shown = cat === '全部' ? templates : templates.filter((t) => t.category === cat);
  return <section className="au-start">
    <div className="au-compose">
      <RobotOutlined />
      <Input variant="borderless" value={text} maxLength={2000} aria-label="描述自动化任务"
        onChange={e => setText(e.target.value)}
        onPressEnter={e => { if (!e.nativeEvent.isComposing && !e.repeat) submit(); }}
        placeholder="描述任务，例如每周五整理本周工作记录，列出成果和风险" />
      <Button type="primary" disabled={!text.trim()} onClick={submit}>生成流程 <ArrowRightOutlined /></Button>
    </div>
    <div className="au-tpl-tray">
      <div className="au-tpl-head">
        <span className="au-tpl-label">快速模板</span>
        <Segmented className="au-cat-seg" size="small" value={cat} onChange={setCat} options={cats} />
      </div>
      <div className="au-templates">
        {shown.map((t) => {
          const Icon = ICON_MAP[t.icon] || FileTextOutlined;
          return <button type="button" key={t.name} onClick={() => onDraft(templateTask(t))}
            title={t.goal + ' · 创建后默认关闭调度'}>
            <Icon /><span><b>{t.name}</b><small>{tplSub(t)}</small></span>
          </button>;
        })}
      </div>
    </div>
  </section>;
}

export function TaskFilters({ tasks, options, setOptions }) {
  const set = data => setOptions(prev => ({ ...prev, ...data }));
  return <div className="au-filter">
    <Segmented className="au-filter-seg" value={options.filter} onChange={filter => set({ filter })} options={[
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
