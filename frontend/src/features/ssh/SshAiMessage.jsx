import React, { useEffect, useState } from 'react';
import { Button } from 'antd';
import { BookOutlined, InboxOutlined, SafetyCertificateOutlined } from '@ant-design/icons';
import { SshAiActionList } from './SshAiCollabCards.jsx';
import SshCommandCards from '../../components/SshCommandCards.jsx';

export function SshAiStreamBar({ label, startedAt }) {
  const [sec, setSec] = useState(0);
  useEffect(() => {
    if (!startedAt) return undefined;
    const tick = () => setSec(Math.max(0, Math.floor((Date.now() - startedAt) / 1000)));
    tick();
    const timer = setInterval(tick, 1000);
    return () => clearInterval(timer);
  }, [startedAt]);
  return (
    <div className="ssh-stream-bar" role="status">
      <span className="dot-pulse"><i /><i /><i /></span>
      <span className="ssh-stream-txt">{label || '正在分析…'}</span>
      {startedAt ? <span className="ssh-stream-sec">{sec}s</span> : null}
    </div>
  );
}

const SshAiMessage = React.memo(function SshAiMessage({
  item, sendToTerminal, terminalReady, onRunAnalyze, onAskImpact, onRemember, onSaveInbox,
  linkedMonitor, onReportMonitor,
}) {
  if (item.role === 'exec') {
    return (
      <div className="exec-row">
        <span className="cmd">▶ {item.content}</span>
        <span className={`st${item.status === 'error' ? ' err' : ''}`}>
          {item.status === 'running' ? '执行中…'
            : item.status === 'capturing' ? '等待输出…'
              : item.status === 'error' ? '执行失败'
                : item.status === 'cancelled' ? '已取消回传' : '✓ 已采集输出'}
        </span>
      </div>
    );
  }
  return (
    <div className={`bubble-row ${item.role}${item.error ? ' err' : ''}`}>
      <div className="bubble">
        {item.reasoning ? (
          <details className="think" open={!!item.streaming && !item.content}>
            <summary>思考过程 ▸</summary>
            <div className="think-body">{item.reasoning}</div>
          </details>
        ) : null}
        {item.actions?.length > 0 && (
          <SshAiActionList actions={item.actions} streaming={!!item.streaming} />
        )}
        {item.role === 'assistant' && item.content
          ? <SshCommandCards
            text={item.content}
            streaming={!!item.streaming}
            sendToTerminal={sendToTerminal}
            terminalReady={terminalReady && !item.streaming && !item.error}
            onRunAnalyze={terminalReady && !item.streaming && !item.error ? onRunAnalyze : undefined}
            onAskImpact={onAskImpact}
          />
          : item.role !== 'assistant'
            ? <span className="txt">{item.content}</span>
            : null}
        {item.streaming && (
          <SshAiStreamBar label={item.statusLabel || (item.content ? '正在输出…' : '正在分析…')} startedAt={item.startedAt} />
        )}
        {item.role === 'assistant' && !item.streaming && !item.error
          && String(item.content || '').trim() && (
          <div className="bubble-acts">
            <Button size="small" type="text" icon={<BookOutlined />}
              title="把这条结论记入主机画像，之后问答自动带上"
              onClick={() => onRemember(item.content)}>记入画像</Button>
            <Button size="small" type="text" icon={<InboxOutlined />}
              title="存入统一收件箱稍后整理"
              onClick={() => onSaveInbox?.(item.content)}>收件箱</Button>
            {linkedMonitor?.id && (
              <Button size="small" type="text" icon={<SafetyCertificateOutlined />}
                title={`将此结论回传到站点监控「${linkedMonitor.name || linkedMonitor.id}」并复核证书`}
                onClick={() => onReportMonitor?.(item.content)}>回传监控</Button>
            )}
          </div>
        )}
      </div>
    </div>
  );
});

export default SshAiMessage;
