import React, { useState } from 'react';
import { Modal, Radio } from 'antd';

const RANGES = [
  { label: '7 天以前', value: 7 },
  { label: '30 天以前', value: 30 },
  { label: '90 天以前', value: 90 },
  { label: '全部已结束的任务', value: 'all' },
];

export default function TaskHistoryDialog({ open, busy, onClose, onClear }) {
  const [range, setRange] = useState(30);
  return <Modal title="清理任务历史" open={open} onCancel={() => !busy && onClose()}
    closable={!busy} maskClosable={!busy} keyboard={!busy} confirmLoading={busy}
    okText="清理记录" okButtonProps={{ danger: true }}
    onOk={() => onClear(range === 'all' ? { scope: 'all' } : { days: range })}>
    <p>按任务结束时间清理，记录删除后无法恢复。排队中和执行中的任务及输出文件会保留。</p>
    <Radio.Group value={range} options={RANGES} onChange={(event) => setRange(event.target.value)}
      className="mt-history-ranges" aria-label="清理范围" />
  </Modal>;
}
