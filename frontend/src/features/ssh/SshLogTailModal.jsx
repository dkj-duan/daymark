import React, { useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Input, Modal, Radio, Spin, Tag } from 'antd';
import {
  ClearOutlined, FileSearchOutlined, PauseCircleOutlined,
  PlayCircleOutlined, RobotOutlined, SearchOutlined,
} from '@ant-design/icons';
import { api } from '../../lib/api.js';

const ERR_RE = /\b(error|fatal|panic|exception|traceback|oom|killed|502|503|504|refused|denied)\b|失败|异常|报错/i;
const WARN_RE = /\b(warn|warning|timeout|retry|deprecated)\b|警告|超时/i;

function lineTone(txt) {
  if (ERR_RE.test(txt)) return 'is-err';
  if (WARN_RE.test(txt)) return 'is-warn';
  return '';
}

/**
 * SSH 远端日志实时尾随（tail -f）与远端文件/内容搜索弹窗。
 * - target.kind === 'tail'   : { kind: 'tail', sessionId, path, label }
 * - target.kind === 'search' : { kind: 'search', sessionId, baseDir, label }
 */
export default function SshLogTailModal({
  target,
  onClose,
  onAskAi,
  onOpenDir,
  onTailPath,
}) {
  const { message } = AntApp.useApp();
  const isTail = target?.kind === 'tail';

  // Tail 状态
  const [tailId, setTailId] = useState('');
  const [tailStatus, setTailStatus] = useState('idle');
  const [lines, setLines] = useState([]);
  const [keyword, setKeyword] = useState('');
  const [paused, setPaused] = useState(false);
  const seqRef = useRef(0);
  const pausedRef = useRef(false);
  pausedRef.current = paused;
  const tailIdRef = useRef('');
  tailIdRef.current = tailId;
  const paneRef = useRef(null);

  // Search 状态
  const [searchMode, setSearchMode] = useState('name');
  const [searchDir, setSearchDir] = useState('/');
  const [searchQuery, setSearchQuery] = useState('');
  const [searchBusy, setSearchBusy] = useState(false);
  const [searchItems, setSearchItems] = useState([]);
  const [searchRan, setSearchRan] = useState(false);

  // 启动/停止 tail
  useEffect(() => {
    if (!target) return undefined;
    if (target.kind === 'search') {
      setSearchDir(target.baseDir || '/');
      setSearchQuery('');
      setSearchItems([]);
      setSearchRan(false);
      return undefined;
    }
    let alive = true;
    let pollTimer = null;
    seqRef.current = 0;
    setLines([]);
    setKeyword('');
    setPaused(false);
    setTailStatus('starting');

    (async () => {
      try {
        const res = await api('POST', '/api/ssh/log-tail/start', {
          session_id: target.sessionId,
          path: target.path,
          lines: 120,
        });
        if (!alive) {
          api('POST', '/api/ssh/log-tail/stop', { tail_id: res.tail_id }).catch(() => {});
          return;
        }
        setTailId(res.tail_id);
        setTailStatus('running');
        const tick = async () => {
          if (!alive) return;
          if (!pausedRef.current) {
            try {
              const r = await api(
                'GET',
                `/api/ssh/log-tail/read?tail_id=${encodeURIComponent(res.tail_id)}&since=${seqRef.current}`,
              );
              if (!alive) return;
              if (r.last_seq > seqRef.current) seqRef.current = r.last_seq;
              if (r.lines?.length) {
                setLines((prev) => {
                  const next = [...prev, ...r.lines];
                  return next.length > 1500 ? next.slice(-1500) : next;
                });
                requestAnimationFrame(() => {
                  const el = paneRef.current;
                  if (el) el.scrollTop = el.scrollHeight;
                });
              }
              setTailStatus(r.status || 'running');
              if (r.status !== 'running') return;
            } catch {
              if (!alive) return;
              setTailStatus('stopped');
              return;
            }
          }
          pollTimer = setTimeout(tick, 900);
        };
        tick();
      } catch (e) {
        if (alive) {
          setTailStatus('error');
          message.error(e.message || '启动日志尾随失败');
        }
      }
    })();

    return () => {
      alive = false;
      if (pollTimer) clearTimeout(pollTimer);
      if (tailIdRef.current) {
        api('POST', '/api/ssh/log-tail/stop', { tail_id: tailIdRef.current }).catch(() => {});
      }
      setTailId('');
    };
  }, [target, message]);

  const filteredLines = keyword.trim()
    ? lines.filter((it) => it.text.toLowerCase().includes(keyword.trim().toLowerCase()))
    : lines;

  const sendTailToAi = () => {
    const snippet = filteredLines.slice(-80).map((it) => it.text).join('\n');
    if (!snippet.trim()) { message.warning('暂无日志内容可分析'); return; }
    onAskAi?.(`请分析远端日志 \`${target.path}\` 的近期片段（已脱敏），定位异常并给处理建议：\n\`\`\`text\n${snippet.slice(-6000)}\n\`\`\``);
    onClose?.();
  };

  const runSearch = async () => {
    const q = searchQuery.trim();
    if (!q || !target?.sessionId) { message.warning('请输入搜索关键词'); return; }
    setSearchBusy(true);
    setSearchRan(true);
    try {
      const res = await api('POST', '/api/ssh/sftp/search', {
        session_id: target.sessionId,
        base_dir: searchDir.trim() || '/',
        query: q,
        mode: searchMode,
      });
      setSearchItems(res?.items || []);
    } catch (e) {
      message.error(e.message || '远端搜索失败');
    } finally {
      setSearchBusy(false);
    }
  };

  return (
    <Modal
      open={!!target}
      onCancel={onClose}
      width={780}
      centered
      destroyOnClose
      className="ssh-tail-modal"
      title={isTail ? (
        <div className="ssh-tail-title">
          <FileSearchOutlined style={{ color: 'var(--primary)' }} />
          <span>实时日志追踪</span>
          <code title={target?.path}>{target?.path}</code>
          <Tag color={tailStatus === 'running' ? 'processing' : 'default'}>
            {tailStatus === 'running' ? (paused ? '已暂停' : '实时追踪中') : tailStatus === 'starting' ? '连接中…' : '已停止'}
          </Tag>
        </div>
      ) : (
        <div className="ssh-tail-title">
          <SearchOutlined style={{ color: 'var(--primary)' }} />
          <span>远端文件 / 内容搜索</span>
          <span className="sub">{target?.label || ''}</span>
        </div>
      )}
      footer={isTail ? (
        <div className="xh-foot">
          <span style={{ fontSize: 12, color: 'var(--text3)' }}>
            共 {filteredLines.length} 行（已自动脱敏，支持关键词过滤与错误高亮）
          </span>
          <div className="xh-foot-right">
            {onAskAi && (
              <Button icon={<RobotOutlined />} onClick={sendTailToAi}>
                发给 AI 分析
              </Button>
            )}
            <Button type="primary" onClick={onClose}>关闭</Button>
          </div>
        </div>
      ) : (
        <Button onClick={onClose}>关闭</Button>
      )}
    >
      {isTail ? (
        <div className="ssh-tail-body">
          <div className="ssh-tail-bar">
            <Input
              size="small"
              allowClear
              prefix={<SearchOutlined />}
              placeholder="实时过滤关键词（如 ERROR / 502 / timeout）"
              value={keyword}
              onChange={(e) => setKeyword(e.target.value)}
            />
            <Button
              size="small"
              icon={paused ? <PlayCircleOutlined /> : <PauseCircleOutlined />}
              onClick={() => setPaused((v) => !v)}
            >
              {paused ? '继续' : '暂停'}
            </Button>
            <Button size="small" icon={<ClearOutlined />} onClick={() => setLines([])}>
              清屏
            </Button>
          </div>
          <div className="ssh-tail-pane" ref={paneRef}>
            {tailStatus === 'starting' && !lines.length ? (
              <div className="xh-pane-empty"><Spin size="small" /> 正在连接日志流…</div>
            ) : !filteredLines.length ? (
              <div className="xh-pane-empty">暂无匹配的日志行</div>
            ) : filteredLines.map((it) => (
              <div key={it.seq} className={`ssh-tail-ln ${lineTone(it.text)}`}>
                <span className="n">{it.seq}</span>
                <span className="t">{it.text}</span>
              </div>
            ))}
          </div>
        </div>
      ) : (
        <div className="ssh-tail-body">
          <div className="ssh-tail-bar">
            <Radio.Group
              size="small"
              value={searchMode}
              optionType="button"
              buttonStyle="solid"
              onChange={(e) => setSearchMode(e.target.value)}
              options={[
                { value: 'name', label: '按文件名' },
                { value: 'content', label: '按文件内容' },
              ]}
            />
            <Input
              size="small"
              style={{ width: 170 }}
              value={searchDir}
              placeholder="搜索根目录"
              onChange={(e) => setSearchDir(e.target.value)}
            />
            <Input
              size="small"
              style={{ flex: 1 }}
              value={searchQuery}
              placeholder={searchMode === 'name' ? '文件名关键词，如 *.conf / nginx' : '内容关键词（grep -F），如 upstream'}
              onChange={(e) => setSearchQuery(e.target.value)}
              onPressEnter={runSearch}
            />
            <Button size="small" type="primary" loading={searchBusy} onClick={runSearch}>
              搜索
            </Button>
          </div>
          <div className="ssh-search-list">
            {searchBusy ? (
              <div className="xh-pane-empty"><Spin size="small" /> 正在远端搜索…</div>
            ) : !searchItems.length ? (
              <div className="xh-pane-empty">{searchRan ? '未找到匹配项' : '输入关键词后按 Enter 搜索（只读、自动忽略 .git / node_modules）'}</div>
            ) : searchItems.map((it, idx) => {
              const dir = it.path.slice(0, Math.max(1, it.path.lastIndexOf('/')));
              return (
                <div key={`${it.path}-${it.line}-${idx}`} className="ssh-search-item">
                  <div className="ssh-search-item-head">
                    <code title={it.path}>{it.path}{it.line ? `:${it.line}` : ''}</code>
                    <span className="acts">
                      <Button size="small" type="link" onClick={() => { onOpenDir?.(dir); onClose?.(); }}>
                        定位目录
                      </Button>
                      <Button size="small" type="link" onClick={() => onTailPath?.(it.path)}>
                        尾随日志
                      </Button>
                    </span>
                  </div>
                  {it.snippet && <pre className="ssh-search-snip">{it.snippet}</pre>}
                </div>
              );
            })}
          </div>
        </div>
      )}
    </Modal>
  );
}
