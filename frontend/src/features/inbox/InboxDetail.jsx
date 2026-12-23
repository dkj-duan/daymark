import React, { useEffect, useState } from 'react';
import { App, Button, Image, Input, Modal } from 'antd';
import {
  ArrowRightOutlined, CalendarOutlined, CheckSquareOutlined, CodeOutlined, DeleteOutlined,
  FileTextOutlined, FireOutlined, FolderOutlined, GlobalOutlined, InboxOutlined,
  MobileOutlined, PaperClipOutlined, PictureOutlined, RadarChartOutlined, RobotOutlined,
  ShareAltOutlined, SnippetsOutlined, ThunderboltOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { WorkspaceDetailHead } from '../../components/RecordWorkspace.jsx';
import DownloadButton from '../../components/DownloadButton.jsx';
import { fmtTime } from '../../lib/util.js';
import { api } from '../../lib/api.js';

const SOURCES = {
  quick: { label: '速记', tone: 'cyan', icon: <ThunderboltOutlined /> },
  ocr: { label: '截图识字', tone: 'purple', icon: <PictureOutlined /> },
  clipboard: { label: '剪贴板', tone: 'blue', icon: <SnippetsOutlined /> },
  proxy: { label: '网络抓包', tone: 'blue', icon: <RadarChartOutlined /> },
  ssh: { label: 'SSH 终端', tone: 'indigo', icon: <CodeOutlined /> },
  trending: { label: 'GitHub 热榜', tone: 'purple', icon: <FireOutlined /> },
  lan: { label: '局域网接收', tone: 'cyan', icon: <ShareAltOutlined /> },
  mshare: { label: '手机传文件', tone: 'indigo', icon: <MobileOutlined /> },
  site: { label: '站点监控', tone: 'orange', icon: <GlobalOutlined /> },
};
const FALLBACK_SOURCE = { label: '本机收件', tone: 'blue', icon: <InboxOutlined /> };
const STATES = { pending: '待整理', processed: '已转存', archived: '已归档' };
export const TARGETS = { note: '笔记', todo: '待办', report: '日报', countdown: '倒数日' };
export const inboxSource = (item) => SOURCES[item.source] ?? FALLBACK_SOURCE;

function targetRoute(item) {
  const target = encodeURIComponent(item.target_id);
  if (item.target_kind === 'note') return `#/notes/${target}`;
  if (item.target_kind === 'todo') return `#/todo?focus=${target}`;
  if (item.target_kind === 'countdown') return '#/countdown';
  return `#/daily?day=${dayjs(item.updated_at).format('YYYY-MM-DD')}&focus=entry-${target}`;
}

function InboxAttachments({ itemId, assets }) {
  return <section className="ib-attachments">
    <h3><PaperClipOutlined /> 原图 <span>{assets.length} 张</span></h3>
    <Image.PreviewGroup>
      <div className="ib-gallery">
        {assets.map((asset) => {
          const route = `/api/inbox/${itemId}/assets/${asset.position}`;
          return <figure key={asset.position}>
            <Image alt={asset.name} src={`/api/notes/file/${asset.sha256}`} loading="lazy" />
            <figcaption><span title={asset.name}>{asset.name}</span>
              <DownloadButton href={`${route}/download`} saveUrl={`${route}/save`} name={asset.name} />
            </figcaption>
          </figure>;
        })}
      </div>
    </Image.PreviewGroup>
  </section>;
}

export default function InboxDetail({ item, working, onOrganize, onDelete, go }) {
  const { message } = App.useApp();
  const [aiBusy, setAiBusy] = useState(false);
  const [aiHint, setAiHint] = useState(null);
  useEffect(() => { setAiHint(null); }, [item?.id]);
  const runAiClassify = async () => {
    setAiBusy(true);
    try {
      const res = await api('POST', `/api/inbox/${item.id}/ai-summary`, {});
      setAiHint(res);
    } catch (e) {
      message.error(e.message || 'AI 归类失败');
    } finally {
      setAiBusy(false);
    }
  };
  const source = inboxSource(item);
  const assets = item.assets || [];
  const target = TARGETS[item.target_kind];
  return <>
    <WorkspaceDetailHead icon={source.icon} tone={source.tone} title={item.title}
      subtitle={`${source.label} · ${fmtTime(item.created_at)}`}
      status={<span className="ib-state" data-state={item.state}>{STATES[item.state]}</span>} />
    <div className="rw-detail-body">
      {aiHint && (
        <div className="ib-ai-card">
          <div className="ib-ai-head">
            <span><RobotOutlined /> AI 建议：转为<b>{TARGETS[aiHint.target] || aiHint.target}</b></span>
            <Button size="small" type="primary" disabled={!!working} onClick={() => onOrganize(aiHint.target)}>
              一键转为{TARGETS[aiHint.target] || '目标'}
            </Button>
          </div>
          {aiHint.summary && <div className="ib-ai-summary">{aiHint.summary}</div>}
          {aiHint.reason && <div className="ib-ai-reason">{aiHint.reason}</div>}
        </div>
      )}
      {item.body && item.body !== item.title && <div className="ib-copy">{item.body}</div>}
      {!!assets.length && <InboxAttachments itemId={item.id} assets={assets} />}
    </div>
    <footer className="rw-action-bar">
      {item.state === 'pending' && <>
      <Button icon={<RobotOutlined />} disabled={!!working || aiBusy} loading={aiBusy}
        onClick={runAiClassify}>AI 归类</Button>
      <Button type="primary" icon={<FileTextOutlined />} disabled={!!working} loading={working === 'note'}
        onClick={() => onOrganize('note')}>转为笔记</Button>
      <Button icon={<CheckSquareOutlined />} disabled={!!working} loading={working === 'todo'}
        onClick={() => onOrganize('todo')}>转为待办</Button>
      <Button icon={<SnippetsOutlined />} disabled={!!working} loading={working === 'report'}
        onClick={() => onOrganize('report')}>记入今日日报</Button>
      <Button icon={<CalendarOutlined />} disabled={!!working} loading={working === 'countdown'}
        onClick={() => onOrganize('countdown')}>转为倒数日</Button>
      <Button className="ib-archive" type="text" icon={<FolderOutlined />} disabled={!!working}
        loading={working === 'archive'} onClick={() => onOrganize('archive')}>归档</Button>
      </>}
      {item.state === 'processed' && target
        && <Button type="primary" icon={<ArrowRightOutlined />} onClick={() => go(targetRoute(item))}>查看{target}</Button>}
      <Button className="ib-delete" type="text" danger icon={<DeleteOutlined />} disabled={!!working}
        onClick={onDelete}>删除</Button>
    </footer>
  </>;
}

export function InboxDraftDialog({ open, working, draft, onDraft, onClose, onCreate }) {
  return <Modal title="新建速记" open={open} onCancel={onClose} onOk={onCreate}
    confirmLoading={working} closable={!working} maskClosable={!working} keyboard={!working}
    okText="存入收件箱" okButtonProps={{ disabled: !draft.trim() }}>
    <Input.TextArea autoFocus value={draft} onChange={(event) => onDraft(event.target.value)}
      autoSize={{ minRows: 5, maxRows: 12 }} maxLength={100000} aria-label="速记内容" placeholder="写下要稍后整理的内容" />
  </Modal>;
}
