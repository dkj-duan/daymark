/* 远端目录树（文件页签左栏，FinalShell 式）：
   - 只画目录（文件在右侧表格里看），根 '/' 固定在最上；
   - 展开时才向后端要子目录（懒加载 + 按路径缓存，避免一次抖出整盘）；
   - 当前路径的祖先链自动展开并高亮，双击右侧表格进目录时树跟着走；
   - 读取失败在节点下就地显示原因（不许静默——树空着会让人以为盘里没东西）。 */
import React, { useCallback, useEffect, useRef, useState } from 'react';
import { LoadingOutlined } from '@ant-design/icons';
import { api } from '../../lib/api.js';
import { joinRemote, normRemote } from './sftpFs.js';

export default function SshFileTree({ sessionId, curPath, onNavigate }) {
  const [cache, setCache] = useState({});        // path -> {loading, error, dirs:[{name,path}]}
  const [open, setOpen] = useState(() => new Set(['/']));
  const cacheRef = useRef(cache);
  cacheRef.current = cache;
  const sidRef = useRef(sessionId);
  sidRef.current = sessionId;

  /* 同步写缓存：ref 立刻生效（同帧里的第二处 loadDirs 能看见 loading 标记，
     不会重复发请求），state 负责渲染 */
  const put = useCallback((path, value) => {
    cacheRef.current = { ...cacheRef.current, [path]: value };
    setCache(cacheRef.current);
  }, []);

  const loadDirs = useCallback(async (path) => {
    if (!sessionId) return;
    const p = normRemote(path);
    const cur = cacheRef.current[p];
    if (cur?.loading) return;
    const sidAt = sessionId;             // 请求发出时的会话（回来时会话可能已换）
    put(p, { ...(cur || { dirs: [] }), loading: true, error: '' });
    try {
      const d = await api('GET',
        `/api/ssh/sftp/list?session_id=${encodeURIComponent(sessionId)}&path=${encodeURIComponent(p)}`);
      if (sidRef.current !== sidAt) return;   // 会话已切换：旧机器的目录绝不落到新树
      const dirs = (d.entries || [])
        .filter((e) => e.is_dir)
        .map((e) => ({ name: e.name, path: joinRemote(p, e.name) }));
      put(p, { loading: false, error: '', dirs });
    } catch (e) {
      if (sidRef.current !== sidAt) return;
      put(p, { loading: false, error: e.message || '读取失败', dirs: [] });
    }
  }, [sessionId, put]);

  /* 换会话：整棵树重来（旧缓存是另一台机器的目录，绝不能串用）并立即拉根 */
  useEffect(() => {
    cacheRef.current = {};
    setCache({});
    setOpen(new Set(['/']));
    if (sessionId) loadDirs('/');
  }, [sessionId, loadDirs]);

  /* 当前路径的祖先链必须展开并加载：/home/weida → 展开 /、/home、/home/weida */
  useEffect(() => {
    const chain = ['/'];
    const parts = normRemote(curPath).split('/').filter(Boolean);
    let acc = '';
    for (const part of parts) {
      acc += `/${part}`;
      chain.push(acc);
    }
    setOpen((prev) => {
      const next = new Set(prev);
      chain.forEach((p) => next.add(p));
      return next;
    });
    chain.forEach((p) => {
      const st = cacheRef.current[p];
      if (!st) loadDirs(p);
    });
  }, [curPath, sessionId, loadDirs]);

  const toggle = (path) => {
    setOpen((prev) => {
      const next = new Set(prev);
      if (next.has(path)) next.delete(path);
      else {
        next.add(path);
        if (!cacheRef.current[path]) loadDirs(path);
      }
      return next;
    });
  };

  const renderLevel = (path, depth) => {
    const st = cache[path] || {};
    const dirs = st.dirs || [];
    return (
      <>
        {st.loading && !dirs.length && (
          <div className="ssh-tr-hint" style={{ paddingLeft: depth * 14 + 22 }}>
            <LoadingOutlined /> 读取…
          </div>
        )}
        {st.error && (
          <div className="ssh-tr-err" style={{ paddingLeft: depth * 14 + 22 }}
            title={st.error}>
            {st.error}
          </div>
        )}
        {!st.loading && !st.error && dirs.length === 0 && depth > 0 && (
          <div className="ssh-tr-hint" style={{ paddingLeft: depth * 14 + 22 }}>无子目录</div>
        )}
        {dirs.map((d) => {
          const expanded = open.has(d.path);
          const active = normRemote(curPath) === d.path;
          return (
            <React.Fragment key={d.path}>
              <div className={`ssh-tr-row${active ? ' on' : ''}`}
                style={{ paddingLeft: depth * 14 + 4 }}>
                <button type="button"
                  className={`ssh-tr-caret${expanded ? ' open' : ''}`}
                  onClick={(e) => { e.stopPropagation(); toggle(d.path); }}
                  aria-label={expanded ? '收起' : '展开'} />
                <button type="button" className="ssh-tr-name"
                  onClick={() => onNavigate(d.path)} title={d.path}>
                  {d.name}
                </button>
              </div>
              {expanded && renderLevel(d.path, depth + 1)}
            </React.Fragment>
          );
        })}
      </>
    );
  };

  const rootActive = normRemote(curPath) === '/';
  return (
    <div className="ssh-tr ssh-scroll" role="tree" aria-label="远端目录">
      <div className={`ssh-tr-row root${rootActive ? ' on' : ''}`}>
        <button type="button"
          className={`ssh-tr-caret${open.has('/') ? ' open' : ''}`}
          onClick={() => toggle('/')} aria-label={open.has('/') ? '收起' : '展开'} />
        <button type="button" className="ssh-tr-name" onClick={() => onNavigate('/')} title="/">
          根目录 /
        </button>
      </div>
      {open.has('/') && renderLevel('/', 1)}
    </div>
  );
}
