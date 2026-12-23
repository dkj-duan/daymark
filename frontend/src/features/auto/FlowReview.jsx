import React from 'react';
import { Button, Checkbox, Modal } from 'antd';
import { changes } from './automation.js';

const effects = {
  shell_run: '执行命令', script_run: '运行脚本', save_file: '写入文件',
  http_fetch: '请求外部接口', notify: '发送通知', ai_generate: '调用模型', condition: '调用模型判断',
  create_todo: '创建待办', append_note: '写入笔记', write_inbox: '存入收件箱',
  transform: '数据处理（零 Token）', foreach: '批量处理',
};
const effectOf = (node) => {
  if (node?.type === 'condition' && node?.params?.judge_mode === 'rule') return '规则判断（零 Token）';
  if (node?.type === 'foreach' && node?.params?.action === 'ai_each') return '批量 AI 处理';
  return effects[node?.type];
};
const statuses = { ok: '取数成功', checked: '参数已检查', skipped: '无数据，已跳过', pending: '未试读', failed: '检查失败' };
const displayValue = (key, value) => {
  if (value == null || value === '') return '（空）';
  return key === 'headers' ? '已隐藏请求头' : String(value);
};

export function FlowReview({ proposal, types, enabled, onApply, onClose, onRefine, onSchedule }) {
  if (!proposal) return null;
  const { base, graph } = proposal;
  const rows = changes(base, graph);
  const counts = ['新增', '修改', '删除'].map(label => label + ' ' + rows.filter(r => r.label === label).length);
  return <Modal open title="审核 AI 生成的流程" onCancel={onClose} width={680}
    footer={<div className="au-foot">
      <Button onClick={onRefine}>继续调整</Button>
      <Button onClick={onClose}>放弃</Button>
      <Button type="primary" onClick={onApply}>应用到画布</Button>
    </div>}>
    <div className="au-review">
      <strong>{counts.join('　')}　·　{graph.edges.length} 条连线</strong>
      <p>{proposal.structureOnly ? '本轮参考了附件，仅检查结构，未读取本地数据。请核对来源路径。' : '已校验结构，仅本地取数会试跑。'}请展开节点核对参数，应用后自动保存。{enabled ? '当前调度已启用，新流程将用于下次执行。' : '定时执行未开启。'}</p>
      {proposal.schedule && <Checkbox checked={proposal.useSchedule} onChange={e => onSchedule(e.target.checked)}>
        采用识别到的时间　{proposal.scheduleLabel}
      </Checkbox>}
      {rows.map(({ node, label, fields, rewired, prev }) => {
        const spec = types.find(t => t.type === node.type);
        const inputs = graph.edges.filter(e => e.to === node.id)
          .map(e => (graph.nodes.find(n => n.id === e.from)?.title || e.from) + (e.branch ? (e.branch === 'yes' ? '（满足）' : '（不满足）') : ''));
        return <details key={node.id} open={label !== '保留' && !!effectOf(node)}>
          <summary><em data-action={label}>{label}</em> {node.title}
            <small>{spec?.label || node.type}{rewired && prev ? ' · 连线变更' : ''}
              {effectOf(node) && label !== '删除' ? ' · ' + effectOf(node) : ''}</small>
          </summary>
          {inputs.length > 0 && <p>上游　{inputs.join('、')}</p>}
          {prev && prev.title !== node.title && <p>原名　{prev.title}</p>}
          {Object.entries(node.params || {}).filter(([key, value]) => value !== '' || fields?.includes(key)).map(([key, value]) =>
            <div className="au-field" key={key}>
              <b>{spec?.fields?.find(f => f.key === key)?.label || key}{prev && fields?.includes(key) ? '（已改）' : ''}</b>
              <code>{prev && fields.includes(key) && prev.params?.[key] &&
                <del>{displayValue(key, prev.params[key])}</del>}{displayValue(key, value)}</code>
            </div>)}
        </details>;
      })}
    </div>
  </Modal>;
}

export function CheckResult({ result, onClose, onSelect, onAssist }) {
  if (!result) return null;
  const errors = result.checks.filter(row => row.error);
  return <Modal open title={result.ok ? '流程检查完成' : '流程需要调整'} onCancel={onClose} width={560}
    footer={<div className="au-foot">
      {errors.length > 0 && <Button onClick={() => onAssist(errors)}>请 AI 分析问题</Button>}
      <Button type="primary" onClick={onClose}>返回画布</Button>
    </div>}>
    <div className="au-review">
      <p>只读取本地数据并检查参数。不会写文件、发请求、执行脚本、发送通知或调用模型。</p>
      {!errors.length && result.error && <p role="alert">{result.error}</p>}
      {result.checks.map((row, index) => <button className="au-check-row" key={row.id}
        onClick={() => onSelect(row.id)} title="定位到节点">
        <b>{index+1}　{row.title}</b>
        <span data-failed={!!row.error}>{row.error || statuses[row.status]}</span>
      </button>)}
    </div>
  </Modal>;
}
