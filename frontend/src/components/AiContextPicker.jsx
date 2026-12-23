import React, { useState } from 'react';
import { Button, Checkbox, Popover, Tooltip, message } from 'antd';
import { BranchesOutlined } from '@ant-design/icons';
import { api } from '../lib/api.js';

const CTX_OPTIONS = [
  { key: 'todos', label: '未完成待办' },
  { key: 'inbox', label: '待整理收件箱' },
  { key: 'notes', label: '最近笔记' },
  { key: 'git', label: '今日记录 / Git' },
  { key: 'monitors', label: '站点监控' },
  { key: 'memory', label: '今日屏幕活动' },
  { key: 'proxy_errors', label: '最近抓包异常' },
];

/* 通用 @ 上下文引用选择器：点击插入格式化后的只读本机摘要 */
export default function AiContextPicker({ onInsert, size = 'small', label = '@ 引用' }) {
  const [open, setOpen] = useState(false);
  const [picked, setPicked] = useState(['todos', 'git']);
  const [busy, setBusy] = useState(false);

  const toggle = (k) => {
    setPicked((prev) => (prev.includes(k) ? prev.filter((x) => x !== k) : [...prev, k]));
  };

  const apply = async () => {
    if (!picked.length) {
      message.warning('请至少勾选一项上下文');
      return;
    }
    setBusy(true);
    try {
      const res = await api('POST', '/api/ai/context', { keys: picked, budget_chars: 6000 });
      if (!res?.context) {
        message.info('所选来源暂时没有可用内容');
        return;
      }
      onInsert?.(res.context, res.chars);
      message.success(`已引用 ${picked.length} 项上下文（约 ${res.chars} 字）`);
      setOpen(false);
    } catch (e) {
      message.error(e.message || '读取上下文失败');
    } finally {
      setBusy(false);
    }
  };

  return (
    <Popover
      open={open}
      onOpenChange={setOpen}
      trigger="click"
      placement="bottomLeft"
      title="引用本机上下文（已脱敏裁剪）"
      content={(
        <div className="ai-ctx-list">
          {CTX_OPTIONS.map((opt) => (
            <label className="ai-ctx-item" key={opt.key}>
              <Checkbox checked={picked.includes(opt.key)} onChange={() => toggle(opt.key)}>
                {opt.label}
              </Checkbox>
            </label>
          ))}
          <div className="ai-ctx-preview">
            自动跳过 API Key、密码与敏感请求头，按预算截断。
          </div>
          <Button type="primary" size="small" loading={busy} onClick={apply}>
            插入到当前输入
          </Button>
        </div>
      )}
    >
      <Tooltip title="把待办、收件箱、笔记、Git 或抓包异常作为 AI 上下文">
        <Button size={size} icon={<BranchesOutlined />} className="ai-ctx-trigger">
          {label}
        </Button>
      </Tooltip>
    </Popover>
  );
}
