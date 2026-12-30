import React, { useEffect, useState } from 'react';
import { App as AntApp, Modal } from 'antd';
import {
  BookOutlined, BulbOutlined, CopyOutlined, DownOutlined, InboxOutlined,
  LoadingOutlined, PaperClipOutlined, RightOutlined, RobotOutlined,
  SafetyCertificateOutlined,
} from '@ant-design/icons';
import { SshAiActionList } from './SshAiCollabCards.jsx';
import SshCommandCards from '../../components/SshCommandCards.jsx';
import AiErrorBox from '../../components/AiErrorBox.jsx';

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
    <span className="ssh-ai-head-status is-busy" role="status">
      <LoadingOutlined spin />
      <span>{label || '正在分析…'}</span>
      {startedAt ? <span className="ssh-stream-sec">{sec}s</span> : null}
    </span>
  );
}

const SshAiMessage = React.memo(function SshAiMessage({
  item, sendToTerminal, terminalReady, onRunAnalyze, onAskImpact, onRemember, onSaveInbox,
  linkedMonitor, onReportMonitor, isProd = false, hostLabel = '',
}) {
  const { message } = AntApp.useApp();
  const [zoomImg, setZoomImg] = useState(null);
  const [reasonOpen, setReasonOpen] = useState(false);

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

  const atts = Array.isArray(item.attachments) ? item.attachments : [];
  const showReason = reasonOpen;

  const copyContent = async () => {
    if (!item.content) return;
    try {
      await navigator.clipboard.writeText(item.content);
      message.success('已复制回答');
    } catch {
      message.warning('复制失败');
    }
  };

  if (item.role === 'user') {
    return (
      <div className="bubble-row user">
        <div className="ssh-ai-user-col">
          {atts.length > 0 && (
            <div className="ssh-ai-msg-atts">
              {atts.map((a, idx) => (
                a.kind === 'image' && a.data_url ? (
                  <button
                    key={a.id || `${a.name}-${idx}`}
                    type="button"
                    className="ssh-ai-msg-img-btn"
                    title={`点击查看大图：${a.name}`}
                    onClick={() => setZoomImg(a)}
                  >
                    <img src={a.data_url} alt={a.name} />
                  </button>
                ) : (
                  <span key={a.id || `${a.name}-${idx}`} className="ssh-ai-msg-file">
                    <PaperClipOutlined /> {a.name}
                  </span>
                )
              ))}
            </div>
          )}
          <div className="ssh-ai-user-bubble">{item.content}</div>
        </div>
        <Modal
          open={!!zoomImg}
          onCancel={() => setZoomImg(null)}
          footer={null}
          title={zoomImg ? zoomImg.name : ''}
          width={760}
          centered
        >
          {zoomImg && (
            <div className="ssh-ai-img-modal">
              <img src={zoomImg.data_url} alt={zoomImg.name} />
            </div>
          )}
        </Modal>
      </div>
    );
  }

  return (
    <div className={`bubble-row assistant${item.error ? ' err' : ''}`}>
      <div className="ssh-ai-msg-head">
        <span className="ssh-ai-msg-avatar"><RobotOutlined /></span>
        {item.streaming ? (
          <SshAiStreamBar
            label={item.statusLabel || (item.content ? '正在输出…' : '正在分析…')}
            startedAt={item.startedAt}
          />
        ) : (
          <span className="ssh-ai-head-status">AI 运维助手</span>
        )}
        {item.reasoning ? (
          <button
            type="button"
            className="ssh-ai-inline-btn"
            aria-expanded={showReason}
            onClick={() => setReasonOpen((v) => !v)}
          >
            {showReason ? <DownOutlined /> : <RightOutlined />}
            <span>思考过程</span>
          </button>
        ) : null}
      </div>

      {item.reasoning && showReason && (
        <div className="ssh-ai-reasoning">{item.reasoning}</div>
      )}

      {item.actions?.length > 0 && (
        <div className="ssh-ai-msg-body">
          <SshAiActionList actions={item.actions} streaming={!!item.streaming} />
        </div>
      )}

      {item.error ? (
        <AiErrorBox text={item.content} className="ssh-ai-err" />
      ) : item.content ? (
        <div className="ssh-ai-msg-body ssh-ai-prose">
          <SshCommandCards
            text={item.content}
            streaming={!!item.streaming}
            sendToTerminal={sendToTerminal}
            terminalReady={terminalReady && !item.streaming && !item.error}
            onRunAnalyze={terminalReady && !item.streaming && !item.error ? onRunAnalyze : undefined}
            onAskImpact={onAskImpact}
            isProd={isProd}
            hostLabel={hostLabel}
          />
        </div>
      ) : null}

      {!item.streaming && !item.error && String(item.content || '').trim() && (
        <div className="ssh-ai-msg-acts">
          <button type="button" className="ssh-ai-act-btn" onClick={copyContent}>
            <CopyOutlined /> 复制
          </button>
          <button
            type="button"
            className="ssh-ai-act-btn"
            title="把这条结论记入主机画像，之后问答自动带上"
            onClick={() => onRemember(item.content)}
          >
            <BookOutlined /> 记入画像
          </button>
          <button
            type="button"
            className="ssh-ai-act-btn"
            title="存入统一收件箱稍后整理"
            onClick={() => onSaveInbox?.(item.content)}
          >
            <InboxOutlined /> 收件箱
          </button>
          {linkedMonitor?.id && (
            <button
              type="button"
              className="ssh-ai-act-btn"
              title={`将此结论回传到站点监控「${linkedMonitor.name || linkedMonitor.id}」并复核证书`}
              onClick={() => onReportMonitor?.(item.content)}
            >
              <SafetyCertificateOutlined /> 回传监控
            </button>
          )}
        </div>
      )}
    </div>
  );
});

export default SshAiMessage;
