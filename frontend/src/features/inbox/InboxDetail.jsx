import React, { useEffect, useMemo, useState } from 'react';
import { App, Button, Checkbox, Image, Input, Modal, Tooltip } from 'antd';
import {
  ArrowRightOutlined, CalendarOutlined, CheckCircleOutlined, CheckSquareOutlined, CodeOutlined,
  CopyOutlined, DeleteOutlined, FileTextOutlined, FireOutlined, FolderOutlined, GlobalOutlined,
  InboxOutlined, LinkOutlined, MobileOutlined, PaperClipOutlined, PictureOutlined,
  RadarChartOutlined, ReloadOutlined, RobotOutlined, ShareAltOutlined, SnippetsOutlined,
  ThunderboltOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { WorkspaceDetailHead } from '../../components/RecordWorkspace.jsx';
import DownloadButton from '../../components/DownloadButton.jsx';
import { fmtTime } from '../../lib/util.js';
import { api } from '../../lib/api.js';
import { suggestInboxActions } from './inboxSuggest.js';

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

const URL_RE = /https?:\/\/[^\s<>"'()（）\u4e00-\u9fa5]+/gi;

function extractUrls(text) {
  if (!text) return [];
  const seen = new Set();
  const list = [];
  for (const raw of String(text).match(URL_RE) || []) {
    const clean = raw.replace(/[.,;:!?，。；：！？]+$/, '');
    if (clean && !seen.has(clean)) {
      seen.add(clean);
      list.push(clean);
      if (list.length >= 6) break;
    }
  }
  return list;
}

function targetRoute(item) {
  const target = encodeURIComponent(item.target_id);
  if (item.target_kind === 'note') return `#/notes/${target}`;
  if (item.target_kind === 'todo') return `#/todo?focus=${target}`;
  if (item.target_kind === 'countdown') return '#/countdown';
  return `#/daily?day=${dayjs(item.updated_at).format('YYYY-MM-DD')}&focus=entry-${target}`;
}

function InboxAttachments({ itemId, assets }) {
  return (
    <section className="ib-attachments">
      <h3><PaperClipOutlined /> 附带图片 <span>{assets.length} 张</span></h3>
      <Image.PreviewGroup>
        <div className="ib-gallery">
          {assets.map((asset) => {
            const route = `/api/inbox/${itemId}/assets/${asset.position}`;
            return (
              <figure key={asset.position}>
                <Image alt={asset.name} src={`/api/notes/file/${asset.sha256}`} loading="lazy" />
                <figcaption>
                  <span title={asset.name}>{asset.name}</span>
                  <DownloadButton href={`${route}/download`} saveUrl={`${route}/save`} name={asset.name} />
                </figcaption>
              </figure>
            );
          })}
        </div>
      </Image.PreviewGroup>
    </section>
  );
}

export default function InboxDetail({ item, working, onOrganize, onDelete, go }) {
  const { message } = App.useApp();
  const [aiBusy, setAiBusy] = useState(false);
  const [aiHint, setAiHint] = useState(null);
  const [useAiTitle, setUseAiTitle] = useState(true);
  const [customTitle, setCustomTitle] = useState('');

  useEffect(() => {
    setAiHint(null);
    setUseAiTitle(true);
    setCustomTitle('');
  }, [item?.id]);

  const assets = item.assets || [];
  const rawBody = (item.body || '').trim();
  const bodyText = rawBody || (!assets.length ? (item.title || '').trim() : '');
  const urls = useMemo(() => extractUrls(`${item.title || ''}\n${item.body || ''}`), [item.title, item.body]);
  const localSuggestions = useMemo(
    () => (item.state === 'pending' ? suggestInboxActions(item) : []),
    [item],
  );
  const lineCount = bodyText ? bodyText.split(/\r?\n/).length : 0;
  const charCount = bodyText.length;

  const runLocalSuggestion = async (s) => {
    if (s.kind === 'note') {
      const title = `${s.titlePrefix || ''}${item.title || '排障记录'}`.slice(0, 100);
      onOrganize('note', title);
      return;
    }
    if (s.kind === 'todo' || s.kind === 'countdown') {
      onOrganize(s.kind, '');
      return;
    }
    if (s.kind === 'ai') {
      window.dispatchEvent(new CustomEvent('vigil-open-history-qa', { detail: { question: s.prompt } }));
      return;
    }
    if (s.kind === 'monitor' && s.url) {
      try {
        let hostName = s.url;
        try { hostName = new URL(s.url).host || s.url; } catch { /* ignore */ }
        await api('POST', '/api/monitors', {
          name: `收件监控 ${hostName}`.slice(0, 48),
          type: 'http',
          target: s.url,
          config: { method: 'GET', interval: 60, timeout: 10 },
        });
        message.success(`已将 ${hostName} 加入站点监控`);
      } catch (e) {
        message.error(e.message || '加入站点监控失败');
      }
    }
  };

  const copyText = async (text, label = '已复制到剪贴板') => {
    try {
      await navigator.clipboard.writeText(text);
      message.success(label);
    } catch {
      message.warning('复制失败，请手动选中复制');
    }
  };

  const runAiClassify = async () => {
    setAiBusy(true);
    try {
      const res = await api('POST', `/api/inbox/${item.id}/ai-summary`, {});
      setAiHint(res);
      setCustomTitle(res.suggested_title || item.title || '');
      setUseAiTitle(!!res.suggested_title && res.suggested_title !== item.title);
    } catch (e) {
      message.error(e.message || 'AI 归类失败');
    } finally {
      setAiBusy(false);
    }
  };

  const submitOrganize = (dest, preferSuggested = false) => {
    const titleOverride = (preferSuggested || useAiTitle) && aiHint && customTitle.trim()
      ? customTitle.trim()
      : '';
    onOrganize(dest, titleOverride);
  };

  const source = inboxSource(item);
  const target = TARGETS[item.target_kind];
  const recommended = aiHint?.target || '';

  return (
    <>
      <WorkspaceDetailHead
        icon={source.icon}
        tone={source.tone}
        title={item.title}
        subtitle={`${source.label} · ${fmtTime(item.created_at)}${charCount ? ` · ${charCount} 字` : ''}`}
        status={(
          <div className="ib-head-right">
            {bodyText && (
              <Tooltip title="复制原文" mouseEnterDelay={0.15}>
                <Button size="small" type="text" icon={<CopyOutlined />} onClick={() => copyText(bodyText)} />
              </Tooltip>
            )}
            <span className="ib-state" data-state={item.state}>{STATES[item.state]}</span>
          </div>
        )}
      />

      <div className="rw-detail-body ib-detail-body">
        {bodyText && (
          <section className="ib-copy-card">
            <div className="ib-copy-head">
              <span className="ib-copy-label">
                原文内容
                <em>{charCount} 字{lineCount > 1 ? ` · ${lineCount} 行` : ''}</em>
              </span>
              <Button size="small" type="text" icon={<CopyOutlined />} onClick={() => copyText(bodyText)}>
                复制
              </Button>
            </div>
            <div className="ib-copy-body">{bodyText}</div>
            {urls.length > 0 && (
              <div className="ib-links">
                <span className="ib-links-label"><LinkOutlined /> 识别到链接</span>
                <div className="ib-links-list">
                  {urls.map((url) => (
                    <div className="ib-link-chip" key={url}>
                      <a href={url} target="_blank" rel="noopener noreferrer" title={url}>{url}</a>
                      <Tooltip title="复制链接" mouseEnterDelay={0.15}>
                        <button
                          type="button"
                          className="ib-link-copy"
                          aria-label="复制链接"
                          onClick={() => copyText(url, '链接已复制')}
                        >
                          <CopyOutlined />
                        </button>
                      </Tooltip>
                    </div>
                  ))}
                </div>
              </div>
            )}
          </section>
        )}

        {!!assets.length && <InboxAttachments itemId={item.id} assets={assets} />}

        {localSuggestions.length > 0 && (
          <section className="ib-ai-bar" style={{ marginBottom: 10 }}>
            <div className="ib-ai-bar-info">
              <span className="ib-ai-bar-ico"><ThunderboltOutlined /></span>
              <div>
                <strong>智能分流建议（本地秒推）</strong>
                <span>{localSuggestions.map((s) => s.reason).join(' · ')}</span>
              </div>
            </div>
            <div style={{ display: 'flex', gap: 6, flexWrap: 'wrap' }}>
              {localSuggestions.map((s) => (
                <Button
                  key={s.id}
                  size="small"
                  type={s.id === 'troubleshoot_note' || s.id === 'to_todo' ? 'primary' : 'default'}
                  ghost={s.id === 'troubleshoot_note' || s.id === 'to_todo'}
                  disabled={!!working}
                  onClick={() => runLocalSuggestion(s)}
                >
                  {s.label}
                </Button>
              ))}
            </div>
          </section>
        )}

        {item.state === 'pending' && (
          aiHint ? (
            <section className="ib-ai-card">
              <div className="ib-ai-head">
                <div className="ib-ai-head-left">
                  <span className="ib-ai-badge"><RobotOutlined /> AI 归类建议</span>
                  <span className="ib-ai-rec">
                    推荐转为 <b>{TARGETS[aiHint.target] || aiHint.target}</b>
                  </span>
                  {aiHint.model && <span className="ib-ai-model">{aiHint.model}</span>}
                </div>
                <div className="ib-ai-head-acts">
                  <Tooltip title="重新分析" mouseEnterDelay={0.15}>
                    <Button
                      size="small"
                      type="text"
                      icon={<ReloadOutlined />}
                      loading={aiBusy}
                      onClick={runAiClassify}
                    />
                  </Tooltip>
                  <Button
                    size="small"
                    type="primary"
                    disabled={!!working}
                    loading={working === aiHint.target}
                    onClick={() => submitOrganize(aiHint.target, true)}
                  >
                    采纳 · 转为{TARGETS[aiHint.target] || '目标'}
                  </Button>
                </div>
              </div>
              {aiHint.summary && <div className="ib-ai-summary">{aiHint.summary}</div>}
              {aiHint.reason && <div className="ib-ai-reason">理由：{aiHint.reason}</div>}
              {aiHint.suggested_title && (
                <div className="ib-ai-title-edit">
                  <Checkbox checked={useAiTitle} onChange={(e) => setUseAiTitle(e.target.checked)}>
                    转存时使用建议标题
                  </Checkbox>
                  <Input
                    size="small"
                    value={customTitle}
                    disabled={!useAiTitle}
                    maxLength={100}
                    onChange={(e) => setCustomTitle(e.target.value)}
                    placeholder="输入转存标题"
                  />
                </div>
              )}
            </section>
          ) : (
            <section className="ib-ai-bar">
              <div className="ib-ai-bar-info">
                <span className="ib-ai-bar-ico"><RobotOutlined /></span>
                <div>
                  <strong>AI 智能归类助手</strong>
                  <span>自动提炼摘要、润色标题并推荐最佳整理去向</span>
                </div>
              </div>
              <Button
                type="primary"
                ghost
                icon={<RobotOutlined />}
                disabled={!!working || aiBusy}
                loading={aiBusy}
                onClick={runAiClassify}
              >
                {aiBusy ? '分析中…' : 'AI 归类'}
              </Button>
            </section>
          )
        )}

        {item.state === 'processed' && target && (
          <section className="ib-done-card">
            <div className="ib-done-info">
              <CheckCircleOutlined />
              <span>这条收件已整理为 <b>{target}</b>，原件继续在此留档。</span>
            </div>
            <Button size="small" type="primary" icon={<ArrowRightOutlined />} onClick={() => go(targetRoute(item))}>
              查看{target}
            </Button>
          </section>
        )}
      </div>

      <footer className="rw-action-bar ib-action-bar">
        {item.state === 'pending' && (
          <div className="ib-dest-group">
            <span className="ib-dest-label">整理到</span>
            <Button
              type={(!recommended || recommended === 'note') ? 'primary' : 'default'}
              icon={<FileTextOutlined />}
              disabled={!!working}
              loading={working === 'note'}
              onClick={() => submitOrganize('note')}
            >
              笔记{recommended === 'note' ? ' · 推荐' : ''}
            </Button>
            <Button
              type={recommended === 'todo' ? 'primary' : 'default'}
              icon={<CheckSquareOutlined />}
              disabled={!!working}
              loading={working === 'todo'}
              onClick={() => submitOrganize('todo')}
            >
              待办{recommended === 'todo' ? ' · 推荐' : ''}
            </Button>
            <Button
              type={recommended === 'report' ? 'primary' : 'default'}
              icon={<SnippetsOutlined />}
              disabled={!!working}
              loading={working === 'report'}
              onClick={() => submitOrganize('report')}
            >
              今日日报{recommended === 'report' ? ' · 推荐' : ''}
            </Button>
            <Button
              type={recommended === 'countdown' ? 'primary' : 'default'}
              icon={<CalendarOutlined />}
              disabled={!!working}
              loading={working === 'countdown'}
              onClick={() => submitOrganize('countdown')}
            >
              倒数日{recommended === 'countdown' ? ' · 推荐' : ''}
            </Button>
          </div>
        )}
        {item.state === 'processed' && target && (
          <Button type="primary" icon={<ArrowRightOutlined />} onClick={() => go(targetRoute(item))}>
            查看{target}
          </Button>
        )}
        <div className="ib-util-group">
          {item.state === 'pending' && (
            <Tooltip title="不转存，直接移入已归档" mouseEnterDelay={0.15}>
              <Button
                className="ib-archive"
                type="text"
                icon={<FolderOutlined />}
                disabled={!!working}
                loading={working === 'archive'}
                onClick={() => onOrganize('archive')}
              >
                归档
              </Button>
            </Tooltip>
          )}
          <Button
            className="ib-delete"
            type="text"
            danger
            icon={<DeleteOutlined />}
            disabled={!!working}
            onClick={onDelete}
          >
            删除
          </Button>
        </div>
      </footer>
    </>
  );
}

export function InboxDraftDialog({ open, working, draft, onDraft, onClose, onCreate }) {
  return (
    <Modal
      title="新建速记"
      open={open}
      onCancel={onClose}
      onOk={onCreate}
      confirmLoading={working}
      closable={!working}
      maskClosable={!working}
      keyboard={!working}
      okText="存入收件箱"
      okButtonProps={{ disabled: !draft.trim() }}
    >
      <Input.TextArea
        autoFocus
        value={draft}
        onChange={(event) => onDraft(event.target.value)}
        onKeyDown={(event) => {
          if ((event.ctrlKey || event.metaKey) && event.key === 'Enter' && draft.trim() && !working) {
            event.preventDefault();
            onCreate();
          }
        }}
        autoSize={{ minRows: 5, maxRows: 12 }}
        maxLength={100000}
        aria-label="速记内容"
        placeholder="写下想法、链接、待办或临时片段（Ctrl + Enter 快速存入）"
      />
    </Modal>
  );
}
