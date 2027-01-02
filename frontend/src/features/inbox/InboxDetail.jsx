import React, { useEffect, useMemo, useState } from 'react';
import { App, Button, Checkbox, Image, Input, Modal, Tooltip } from 'antd';
import {
  ArrowRightOutlined, AudioOutlined, CalendarOutlined, CheckCircleOutlined, CheckSquareOutlined,
  CodeOutlined, CopyOutlined, DeleteOutlined, FileOutlined, FilePdfOutlined, FileTextOutlined,
  FireOutlined, FolderOpenOutlined, FolderOutlined, GlobalOutlined, InboxOutlined, LinkOutlined,
  MobileOutlined, PaperClipOutlined, PictureOutlined, PlaySquareOutlined, RadarChartOutlined,
  ReloadOutlined, RobotOutlined, ShareAltOutlined, SnippetsOutlined, ThunderboltOutlined,
  VideoCameraOutlined,
} from '@ant-design/icons';
import dayjs from 'dayjs';
import { WorkspaceDetailHead } from '../../components/RecordWorkspace.jsx';
import DownloadButton from '../../components/DownloadButton.jsx';
import { fmtTime } from '../../lib/util.js';
import { api } from '../../lib/api.js';
import { suggestInboxActions } from './inboxSuggest.js';
import InboxContentView from './InboxContentView.jsx';

const SOURCES = {
  quick: { label: '速记', tone: 'cyan', icon: <ThunderboltOutlined /> },
  auto: { label: '自动化', tone: 'blue', icon: <ThunderboltOutlined /> },
  ocr: { label: '截图识字', tone: 'purple', icon: <PictureOutlined /> },
  clipboard: { label: '剪贴板', tone: 'blue', icon: <SnippetsOutlined /> },
  proxy: { label: '网络抓包', tone: 'blue', icon: <RadarChartOutlined /> },
  ssh: { label: 'SSH 终端', tone: 'indigo', icon: <CodeOutlined /> },
  trending: { label: 'GitHub 热榜', tone: 'purple', icon: <FireOutlined /> },
  github_radar: { label: '寻宝雷达', tone: 'purple', icon: <RadarChartOutlined /> },
  community: { label: '社区热榜', tone: 'purple', icon: <GlobalOutlined /> },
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

function fmtFileSize(bytes) {
  const n = Number(bytes || 0);
  if (!n) return '';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1024 * 1024 * 1024) return `${(n / (1024 * 1024)).toFixed(1)} MB`;
  return `${(n / (1024 * 1024 * 1024)).toFixed(2)} GB`;
}

function workbenchForFile(file) {
  if (!file?.exists || !file?.path) return null;
  const q = encodeURIComponent(file.path);
  if (file.kind === 'image') return { label: '图片工作台', route: `#/images?in=${q}` };
  if (file.kind === 'pdf') return { label: 'PDF 工具', route: `#/pdfs?in=${q}` };
  if (file.kind === 'video') return { label: '视频工作台', route: `#/videos?in=${q}` };
  if (file.kind === 'audio') return { label: '音频工作台', route: `#/audio?in=${q}` };
  return null;
}

function fileIconFor(kind) {
  if (kind === 'image') return <PictureOutlined />;
  if (kind === 'video') return <VideoCameraOutlined />;
  if (kind === 'audio') return <AudioOutlined />;
  if (kind === 'pdf') return <FilePdfOutlined />;
  return <FileOutlined />;
}

function isOnlyPathBody(rawBody, localFiles) {
  if (!rawBody || !localFiles?.length) return false;
  const pathSet = new Set(localFiles.map((f) => String(f.path || '').trim().toLowerCase()));
  const lines = String(rawBody).split(/\r?\n/).map((l) => l.trim()).filter(Boolean);
  if (!lines.length) return true;
  return lines.every((line) => {
    const clean = line.replace(/^文件路径[：:]\s*/, '').trim().toLowerCase();
    return pathSet.has(clean) || /^目标工作台[：:]/.test(line) || line === '文件路径：';
  });
}

function InboxTransferredFiles({ files, hasAssets, go }) {
  const { message } = App.useApp();
  const [busyPath, setBusyPath] = useState('');

  const openFile = async (f) => {
    setBusyPath(f.path);
    try {
      await api('POST', '/api/files/open', { path: f.path });
    } catch (e) {
      message.error(e.message || '打开文件失败');
    } finally {
      setBusyPath('');
    }
  };

  const revealFile = async (f) => {
    setBusyPath(f.path);
    try {
      await api('POST', '/api/files/reveal', { path: f.path });
    } catch (e) {
      message.error(e.message || '无法在资源管理器中定位');
    } finally {
      setBusyPath('');
    }
  };

  const inlineImages = hasAssets ? [] : files.filter((f) => f.exists && f.kind === 'image' && f.preview_url);

  return (
    <section className="ib-local-files">
      <h3><PaperClipOutlined /> 收到文件 <span>{files.length} 个</span></h3>
      {inlineImages.length > 0 && (
        <Image.PreviewGroup>
          <div className="ib-gallery ib-local-gallery">
            {inlineImages.map((f) => (
              <figure key={f.path}>
                <Image alt={f.name} src={f.preview_url} loading="lazy" />
                <figcaption>
                  <span title={f.name}>{f.name}</span>
                  <em>{fmtFileSize(f.size)}</em>
                </figcaption>
              </figure>
            ))}
          </div>
        </Image.PreviewGroup>
      )}
      <div className="ib-file-list">
        {files.map((f) => {
          const wb = workbenchForFile(f);
          return (
            <div className={`ib-file-card${f.exists ? '' : ' is-missing'}`} key={f.path}>
              <div className="ib-file-main">
                <span className={`ib-file-ico is-${f.kind}`}>{fileIconFor(f.kind)}</span>
                <div className="ib-file-meta">
                  <strong title={f.name}>{f.name}</strong>
                  <span>
                    {f.exists
                      ? `${f.ext || 'FILE'}${f.size ? ` · ${fmtFileSize(f.size)}` : ''}`
                      : '文件已移动或删除'}
                  </span>
                </div>
                <div className="ib-file-acts">
                  {f.exists && wb && (
                    <Button size="small" onClick={() => go(wb.route)}>
                      {wb.label}
                    </Button>
                  )}
                  {f.exists && (
                    <Button
                      size="small"
                      type="primary"
                      ghost
                      icon={<PlaySquareOutlined />}
                      loading={busyPath === f.path}
                      onClick={() => openFile(f)}
                    >
                      打开
                    </Button>
                  )}
                  {f.exists && (
                    <Tooltip title="在文件夹中显示">
                      <Button
                        size="small"
                        icon={<FolderOpenOutlined />}
                        onClick={() => revealFile(f)}
                      />
                    </Tooltip>
                  )}
                </div>
              </div>
              {f.exists && f.kind === 'video' && f.preview_url && (
                <video className="ib-file-media" controls preload="metadata" src={f.preview_url} />
              )}
              {f.exists && f.kind === 'audio' && f.preview_url && (
                <audio className="ib-file-audio" controls preload="metadata" src={f.preview_url} />
              )}
            </div>
          );
        })}
      </div>
    </section>
  );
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
  const localFiles = item.local_files || [];
  const rawBody = (item.body || '').trim();
  const hideRawPaths = localFiles.length > 0 && isOnlyPathBody(rawBody, localFiles);
  const bodyText = hideRawPaths ? '' : (rawBody || (!assets.length && !localFiles.length ? (item.title || '').trim() : ''));
  const urls = useMemo(() => extractUrls(`${item.title || ''}\n${item.body || ''}`), [item.title, item.body]);
  const localSuggestions = useMemo(
    () => (item.state === 'pending' ? suggestInboxActions(item) : []),
    [item],
  );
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
        {item.source === 'github_radar' && item.source_ref === '#/trending?tab=radar' && (
          <div>
            <Button icon={<RadarChartOutlined />} onClick={() => go(item.source_ref)}>打开寻宝雷达</Button>
          </div>
        )}
        {bodyText && (
          <section className="ib-copy-card">
            <InboxContentView text={bodyText} itemId={item.id} onCopy={copyText} />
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

        {!!localFiles.length && (
          <InboxTransferredFiles files={localFiles} hasAssets={assets.length > 0} go={go} />
        )}

        {localSuggestions.length > 0 && (
          <section className="ib-ai-bar is-local">
            <div className="ib-ai-bar-info">
              <span className="ib-ai-bar-ico"><ThunderboltOutlined /></span>
              <div>
                <strong>智能分流建议（本地秒推）</strong>
                <span>{localSuggestions.map((s) => s.reason).join(' · ')}</span>
              </div>
            </div>
            <div className="ib-local-acts">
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
