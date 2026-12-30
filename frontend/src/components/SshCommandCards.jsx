import React, { useState } from 'react';
import { App as AntApp, Button, Tooltip } from 'antd';
import {
  CopyOutlined, PlayCircleOutlined, PlusOutlined, QuestionCircleOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import { Markdown } from '../lib/markdown.jsx';
import { guardedSend } from '../features/ssh/sshGuard.js';

/* 「发送并分析」的卡片状态文案 */
const RUN_ST = {
  sending: '发送中…',
  capturing: '执行中，等输出…',
  analyzing: '回传分析中…',
  done: '✓ 已回传分析',
  error: '执行/分析失败',
};

/**
 * AI 回复的统一渲染：普通文本走 Markdown，```bash 代码块渲染成命令卡——
 * 复制 / 发送到终端 / 发送并分析（执行回传闭环）/ 存为快捷命令 / 预判影响。
 * 发送口都过危险命令护栏。主窗 AI 面板与快捷终端小窗共用这一份，别再分家。
 * onRunAnalyze(cmd, onStage) 由宿主提供（截取输出并回传 AI）；不传则不显示该键。
 */
export default function SshCommandCards({
  text, sendToTerminal, terminalReady, onAskImpact, onRunAnalyze, streaming = false,
  isProd = false, hostLabel = '',
}) {
  const { message, modal } = AntApp.useApp();
  const [runState, setRunState] = useState({});   // {块序号: 状态}

  const copy = (cmd) => {
    navigator.clipboard.writeText(cmd).then(
      () => message.success('已复制'),
      () => message.warning('复制失败'));
  };

  const saveSnip = async (cmd) => {
    try {
      await api('POST', '/api/ssh/snip/save',
        { name: cmd.slice(0, 24), command: cmd });
      message.success('已存为快捷命令（「命令」页签可改名）');
    } catch (e) {
      message.warning(e.message || '保存失败');
    }
  };

  const runAnalyze = async (i, cmd) => {
    setRunState((s) => ({ ...s, [i]: 'sending' }));
    try {
      await onRunAnalyze(cmd, (stage) => setRunState((s) => ({ ...s, [i]: stage })));
      setRunState((s) => ({ ...s, [i]: 'done' }));
    } catch (e) {
      setRunState((s) => ({ ...s, [i]: 'error' }));
    }
  };

  const parts = String(text || '').split(/```(?:bash|sh|shell)?\n?/);
  const unclosedTail = streaming && parts.length % 2 === 0;
  return parts.map((part, i) => {
    if (i % 2 === 1) {
      const cmd = part.trim();
      const st = runState[i];
      const isLiveTail = unclosedTail && i === parts.length - 1;
      if (isLiveTail) {
        return (
          <div key={i} className="code-card is-streaming">
            <div className="code-head">
              <span className="lang">bash</span>
              <span className="run-st">生成中…</span>
            </div>
            <pre>{part.replace(/^\n/, '')}</pre>
          </div>
        );
      }
      return (
        <div key={i} className="code-card">
          <div className="code-head">
            <span className="lang">bash</span>
            {st && <span className={`run-st${st === 'error' ? ' err' : ''}`}>{RUN_ST[st]}</span>}
            <div className="ops">
              <Tooltip title="复制">
                <Button size="small" type="text" icon={<CopyOutlined />}
                  onClick={() => copy(cmd)} />
              </Tooltip>
              <Tooltip title="发送到终端（发送前自动检查危险命令）">
                <Button size="small" type="text" icon={<PlayCircleOutlined />}
                  disabled={!terminalReady}
                  onClick={() => guardedSend({
                    api, modal, command: cmd, isProd, hostLabel,
                    send: (t) => {
                      if (sendToTerminal(t) !== false) message.success('已发送到终端');
                    },
                  })} />
              </Tooltip>
              {onRunAnalyze && (
                <Tooltip title="发送并分析：执行这条命令，自动截取输出回传 AI 分析">
                  <Button size="small" type="text" icon={<ThunderboltOutlined />}
                    disabled={!terminalReady || (st && st !== 'done' && st !== 'error')}
                    onClick={() => guardedSend({
                      api, modal, command: cmd, isProd, hostLabel,
                      send: () => runAnalyze(i, cmd),
                    })} />
                </Tooltip>
              )}
              <Tooltip title="存为快捷命令">
                <Button size="small" type="text" icon={<PlusOutlined />}
                  onClick={() => saveSnip(cmd)} />
              </Tooltip>
              {onAskImpact && (
                <Tooltip title="让 AI 预判这条命令的影响与风险">
                  <Button size="small" type="text" icon={<QuestionCircleOutlined />}
                    onClick={() => onAskImpact(cmd)} />
                </Tooltip>
              )}
            </div>
          </div>
          <pre>{cmd}</pre>
        </div>
      );
    }
    if (!String(part).trim()) return null;
    return (
      <div key={i} className="ai-text">
        <Markdown text={part} />
      </div>
    );
  });
}
