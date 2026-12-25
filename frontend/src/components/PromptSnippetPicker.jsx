import React, { useEffect, useState } from 'react';
import { App as AntApp, Button, Empty, Popover, Tag, Tooltip } from 'antd';
import { ThunderboltOutlined } from '@ant-design/icons';
import { api } from '../lib/api.js';

/** 跨场景 Prompt 片段快捷插入按钮（读取 /api/ai/prompts，无自定义时回退展示精选预设）。 */
export default function PromptSnippetPicker({ onInsert, size = 'small', label = '模板' }) {
  const { message } = AntApp.useApp();
  const [open, setOpen] = useState(false);
  const [items, setItems] = useState([]);
  const [presets, setPresets] = useState([]);
  const [loaded, setLoaded] = useState(false);

  const load = async () => {
    try {
      const res = await api('GET', '/api/ai/prompts');
      setItems(res.items || []);
      setPresets(res.presets || []);
      setLoaded(true);
    } catch {
      setLoaded(true);
    }
  };

  useEffect(() => {
    if (open && !loaded) load();
  }, [open, loaded]);

  useEffect(() => {
    const onChanged = () => { setLoaded(false); };
    window.addEventListener('daymark-prompts-changed', onChanged);
    return () => window.removeEventListener('daymark-prompts-changed', onChanged);
  }, []);

  const list = items.length ? items : presets;

  const pick = (item) => {
    onInsert?.(item.content, item);
    message.success(`已插入模板「${item.title}」`);
    setOpen(false);
  };

  return (
    <Popover
      open={open}
      onOpenChange={setOpen}
      trigger="click"
      placement="topLeft"
      title={items.length ? '插入常用 Prompt 片段' : '插入精选 Prompt 预设（可在 AI 设置自定义）'}
      content={(
        <div className="ai-prompt-pop">
          {list.length ? list.map((it) => (
            <button type="button" className="ai-prompt-opt" key={it.id} onClick={() => pick(it)}>
              <div className="ai-prompt-opt-head">
                <strong>{it.title}</strong>
                <Tag bordered={false}>{it.category}</Tag>
              </div>
              <span>{it.content}</span>
            </button>
          )) : <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="暂无可用模板" />}
        </div>
      )}
    >
      <Tooltip title="一键插入常用 Prompt 模板" mouseEnterDelay={0.15}>
        <Button size={size} icon={<ThunderboltOutlined />} className="ai-ctx-trigger">
          {label}
        </Button>
      </Tooltip>
    </Popover>
  );
}
