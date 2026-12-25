import React, { useState } from 'react';
import { App as AntApp, Button, Input, Tag, Tooltip } from 'antd';
import {
  CheckOutlined, ClearOutlined, CloseOutlined, CopyOutlined, RobotOutlined, ThunderboltOutlined,
} from '@ant-design/icons';
import { api } from '../../lib/api.js';
import AiContextPicker from '../../components/AiContextPicker.jsx';
import PromptSnippetPicker from '../../components/PromptSnippetPicker.jsx';
import AiProgress from '../../components/AiProgress.jsx';

const PRESETS = [
  { key: 'compress', label: '压缩篇幅', tip: '精简冗余描述，突出核心产出' },
  { key: 'impact', label: '补强成果', tip: '强化量化指标与业务价值表达' },
  { key: 'split', label: '研发/协作', tip: '按研发交付与跨团队协作重排结构' },
  { key: 'polish', label: '通顺润色', tip: '统一语气与书面表达，保留全部事实' },
];

const QUICK_PROMPTS = [
  { label: '补充下期计划', text: '在文末补充简洁务实的下周期工作计划与潜在风险提示。' },
  { label: '管理层汇报版', text: '改写为面向管理层的汇报口吻：结论先行，3 条核心进展 + 风险与支持需求。' },
];

export default function RefinePanel({
  kind, period, md, llmCfg, useLlm, hasDraft, busy,
  onEnableLlm, onDraft, onApply, onDiscard, onCopy, onToggleDiff, diffView, onClose,
}) {
  const { message } = AntApp.useApp();
  const [instruction, setInstruction] = useState('');
  const [preset, setPreset] = useState('');
  const [refineBusy, setRefineBusy] = useState(false);
  const [chat, setChat] = useState([]);

  const runRefine = async (usePreset, overrideText = null) => {
    const text = (overrideText !== null ? overrideText : instruction).trim();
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
        if (overrideText === null) setInstruction('');
        message.success('精修草稿已就绪，对比确认后再保存');
      }
    } catch (e) { message.error(e.message); }
    setRefineBusy(false);
  };

  const turns = chat.filter((m) => m.role === 'user');

  return (
    <aside className="card gen-refine-panel report-refine" aria-label="AI 精修">
      <div className="grp-head">
        <span className="grp-title">
          <span className="ico ico-purple"><RobotOutlined /></span>
          AI 精修
          {turns.length > 0 && <span className="refine-turn-badge">{turns.length} 轮</span>}
        </span>
        <div className="grp-head-r">
          {turns.length > 0 && (
            <Tooltip title="清空多轮精修上下文">
              <button
                type="button"
                className="grp-close"
                onClick={() => { setChat([]); message.info('已清空精修对话上下文'); }}
                aria-label="清空精修历史"
              >
                <ClearOutlined />
              </button>
            </Tooltip>
          )}
          <button type="button" className="grp-close" onClick={onClose} aria-label="关闭精修">
            <CloseOutlined />
          </button>
        </div>
      </div>

      {!llmCfg ? (
        <div className="refine-gate">
          <span>请先在「设置 → AI 设置」配置模型与密钥后再使用精修。</span>
          <Button size="small" type="link" onClick={() => { location.hash = '#/settings?section=llm'; }}>
            前往配置
          </Button>
        </div>
      ) : !useLlm ? (
        <div className="refine-gate">
          <span>当前报告类型的 AI 开关未开启。</span>
          {onEnableLlm && (
            <Button size="small" type="primary" ghost icon={<ThunderboltOutlined />} onClick={onEnableLlm}>
              一键开启 AI
            </Button>
          )}
        </div>
      ) : (
        <p className="grp-hint">
          点选预设（双击立即执行）或输入要求，结果在左侧对比确认后再保存。
        </p>
      )}

      <div className="refine-presets">
        {PRESETS.map((p) => (
          <Tooltip key={p.key} title={`${p.tip}（双击直接执行）`}>
            <button
              type="button"
              className={`refine-chip${preset === p.key ? ' on' : ''}`}
              disabled={refineBusy}
              onClick={() => setPreset((cur) => (cur === p.key ? '' : p.key))}
              onDoubleClick={() => {
                if (llmCfg && useLlm && !refineBusy) {
                  setPreset(p.key);
                  runRefine(p.key, '');
                }
              }}
            >
              {p.label}
            </button>
          </Tooltip>
        ))}
        {QUICK_PROMPTS.map((qp) => (
          <button
            key={qp.label}
            type="button"
            className="refine-chip is-soft"
            disabled={refineBusy}
            onClick={() => setInstruction((prev) => (prev ? `${prev}\n${qp.text}` : qp.text))}
          >
            + {qp.label}
          </button>
        ))}
      </div>

      <div className="refine-tools-row">
        <AiContextPicker
          size="small"
          label="@ 引用"
          onInsert={(ctx) => setInstruction((prev) => `${prev ? `${prev}\n\n` : ''}${ctx}`.slice(0, 4000))}
        />
        <PromptSnippetPicker
          size="small"
          label="模板"
          onInsert={(txt) => setInstruction((prev) => `${prev ? `${prev}\n\n` : ''}${txt}`.slice(0, 4000))}
        />
      </div>

      <Input.TextArea
        rows={4}
        value={instruction}
        onChange={(e) => setInstruction(e.target.value)}
        placeholder="输入精修要求，Ctrl+Enter 立即执行（可点上方 @ 引用补齐本机数据）"
        maxLength={4000}
        className="refine-input"
        onKeyDown={(e) => {
          if ((e.ctrlKey || e.metaKey) && e.key === 'Enter' && !refineBusy && llmCfg && useLlm) {
            e.preventDefault();
            runRefine(preset || undefined);
          }
        }}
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

      {turns.length > 0 && (
        <div className="refine-history">
          <div className="refine-history-head">本会话精修记录</div>
          {turns.slice(-4).map((t, i) => (
            <div key={i} className="refine-history-item" title={t.content}>
              <span>#{turns.length - Math.min(4, turns.length) + i + 1}</span>
              <em>{t.content}</em>
            </div>
          ))}
        </div>
      )}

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
