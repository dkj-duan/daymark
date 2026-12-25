import React, { useState } from 'react';
import { App as AntApp, Input, Tag } from 'antd';
import {
  CheckOutlined, CloseOutlined, CopyOutlined, RobotOutlined,
} from '@ant-design/icons';
import { api } from '../../lib/api.js';
import AiContextPicker from '../../components/AiContextPicker.jsx';
import PromptSnippetPicker from '../../components/PromptSnippetPicker.jsx';
import AiProgress from '../../components/AiProgress.jsx';

const PRESETS = [
  { key: 'compress', label: '压缩篇幅' },
  { key: 'impact', label: '补强成果' },
  { key: 'split', label: '研发/协作' },
  { key: 'polish', label: '通顺润色' },
];

export default function RefinePanel({
  kind, period, md, llmCfg, useLlm, hasDraft, busy,
  onDraft, onApply, onDiscard, onCopy, onToggleDiff, diffView, onClose,
}) {
  const { message } = AntApp.useApp();
  const [instruction, setInstruction] = useState('');
  const [preset, setPreset] = useState('');
  const [refineBusy, setRefineBusy] = useState(false);
  const [chat, setChat] = useState([]);

  const runRefine = async (usePreset) => {
    const text = instruction.trim();
    if (!text && !usePreset) {
      message.warning('请填写要求，或点选上方预设');
      return;
    }
    setRefineBusy(true);
    try {
      const body = {
        kind,
        period,
        md: md || '',
        instruction: text,
        history: chat.slice(-40),
      };
      if (usePreset) body.preset = usePreset;
      const r = await api('POST', '/api/report/refine', body);
      if (!r.ok) message.error(r.error || '精修失败');
      else {
        onDraft(r.md);
        const label = text || PRESETS.find((p) => p.key === usePreset)?.label || '精修';
        setChat((c) => [...c,
          { role: 'user', content: label },
          { role: 'assistant', content: r.md.slice(0, 2000) }]);
        message.success('精修草稿已就绪，确认对比后再保存');
      }
    } catch (e) { message.error(e.message); }
    setRefineBusy(false);
  };

  return (
    <aside className="card gen-refine-panel report-refine" aria-label="AI 精修">
      <div className="grp-head">
        <span className="grp-title">
          <span className="ico ico-purple"><RobotOutlined /></span>
          AI 精修
        </span>
        <button type="button" className="grp-close" onClick={onClose} aria-label="关闭精修">
          <CloseOutlined />
        </button>
      </div>
      <p className="grp-hint">
        {!llmCfg ? '请先在设置 → AI 设置配置模型与密钥。'
          : !useLlm ? '精修依赖 AI 开关，请先打开报告头部的 AI。'
            : '改写当前报告，结果在正文区对比，确认后保存。'}
      </p>

      <div className="refine-presets">
        {PRESETS.map((p) => (
          <button
            key={p.key}
            type="button"
            className={`refine-chip${preset === p.key ? ' on' : ''}`}
            onClick={() => setPreset((cur) => (cur === p.key ? '' : p.key))}
          >
            {p.label}
          </button>
        ))}
        <AiContextPicker
          size="small"
          label="@ 引用"
          onInsert={(ctx) => setInstruction((prev) => `${prev ? `${prev}\n\n` : ''}${ctx}`.slice(0, 4000))}
        />
        <PromptSnippetPicker
          size="small"
          label="模板"
          onInsert={(txt) => setInstruction((prev) => `${prev ? `${prev}\n` : ''}${txt}`.slice(0, 4000))}
        />
      </div>

      <Input.TextArea
        rows={4}
        value={instruction}
        onChange={(e) => setInstruction(e.target.value)}
        placeholder="例如：简单总结本周期重点工作与风险（可点上方 @ 引用补齐本机数据）"
        maxLength={4000}
        className="refine-input"
      />

      <button
        type="button"
        className="gen-pill solid block"
        disabled={refineBusy || !llmCfg || !useLlm}
        onClick={() => runRefine(preset || undefined)}
      >
        <RobotOutlined />
        <span>{refineBusy ? '精修中…' : '开始精修'}</span>
      </button>

      <div className="refine-status">
        {refineBusy ? (
          <AiProgress variant="compact" />
        ) : hasDraft ? (
          <>
            <Tag color="purple">草稿就绪（未保存）</Tag>
            <div className="refine-status-actions">
              <button type="button" className="gen-pill solid sm" onClick={onApply} disabled={busy}>
                <CheckOutlined />
                <span>确认保存</span>
              </button>
              <button type="button" className="gen-icon-btn" onClick={onToggleDiff}>
                <span>{diffView ? '只看草稿' : '对比原文'}</span>
              </button>
              <button type="button" className="gen-icon-btn" onClick={onCopy}>
                <CopyOutlined />
                <span>复制</span>
              </button>
              <button type="button" className="gen-icon-btn" onClick={onDiscard}>
                <span>丢弃</span>
              </button>
            </div>
          </>
        ) : (
          <span className="refine-status-empty">
            精修结果先出草稿，对比原文确认后再保存
          </span>
        )}
      </div>
    </aside>
  );
}
