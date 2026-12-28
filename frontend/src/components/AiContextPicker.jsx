import React, { useEffect, useState } from 'react';
import { Button, Checkbox, Input, Popover, Tooltip, message } from 'antd';
import { BranchesOutlined, SearchOutlined } from '@ant-design/icons';
import { api } from '../lib/api.js';

const DEFAULT_CTX_OPTIONS = [
  { key: 'todos', label: '未完成待办' },
  { key: 'inbox', label: '待整理收件箱' },
  { key: 'notes', label: '最近笔记（含正文）' },
  { key: 'git', label: '今日 Git / 日报记录' },
  { key: 'devlog', label: '近期开发日志' },
  { key: 'monitors', label: '站点监控状态' },
  { key: 'memory', label: '今日屏幕活动' },
  { key: 'proxy_errors', label: '最近抓包异常' },
  { key: 'github_favs', label: 'GitHub 关注仓库' },
  { key: 'clipboard', label: '最近剪贴板文本' },
];

let cachedSources = null;

/* 通用 @ 上下文引用选择器：动态同步服务端全部源 + 可选关键词召回 */
export default function AiContextPicker({ onInsert, size = 'small', label = '@ 引用' }) {
  const [open, setOpen] = useState(false);
  const [options, setOptions] = useState(() => cachedSources || DEFAULT_CTX_OPTIONS);
  const [picked, setPicked] = useState(['todos', 'git']);
  const [kw, setKw] = useState('');
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    if (!open || cachedSources) return;
    let alive = true;
    api('GET', '/api/ai/context')
      .then((res) => {
        if (alive && Array.isArray(res?.sources) && res.sources.length) {
          cachedSources = res.sources;
          setOptions(res.sources);
        }
      })
      .catch(() => { /* 保留本地全量默认列表 */ });
    return () => { alive = false; };
  }, [open]);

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
      const payload = { keys: picked, budget_chars: 6000 };
      if (kw.trim()) payload.query = kw.trim();
      const res = await api('POST', '/api/ai/context', payload);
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
          <Input
            size="small"
            allowClear
            prefix={<SearchOutlined style={{ color: 'var(--text3)' }} />}
            placeholder="可选关键词：精准召回相关笔记与记录"
            value={kw}
            onChange={(e) => setKw(e.target.value)}
            onPressEnter={apply}
            style={{ marginBottom: 6 }}
          />
          {options.map((opt) => (
            <label className="ai-ctx-item" key={opt.key}>
              <Checkbox checked={picked.includes(opt.key)} onChange={() => toggle(opt.key)}>
                {opt.label}
              </Checkbox>
            </label>
          ))}
          <div className="ai-ctx-preview">
            自动跳过 API Key、密码与敏感请求头，笔记将附带正文摘要并按预算截断。
          </div>
          <Button type="primary" size="small" loading={busy} onClick={apply}>
            插入到当前输入
          </Button>
        </div>
      )}
    >
      <Tooltip title="把待办、收件箱、笔记正文、开发日志、Git、GitHub 收藏或抓包异常作为 AI 上下文">
        <Button size={size} icon={<BranchesOutlined />} className="ai-ctx-trigger">
          {label}
        </Button>
      </Tooltip>
    </Popover>
  );
}
