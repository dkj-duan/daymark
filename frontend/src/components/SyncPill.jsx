import React, { useEffect, useState } from 'react';
import { Button } from 'antd';
import { CheckOutlined, CloudSyncOutlined, LoadingOutlined } from '@ant-design/icons';
import { api } from '../lib/api.js';

/* 顶栏「动态岛」同步胶囊（交互参考 Bencho 的 Dynamic island）：
   平时隐藏；轮询发现同步在跑就弹出胶囊显示阶段与进度，点击展开
   详情面板（最近上传/拉取/错误 + 前往设置）；结束后短暂打勾再收起。
   自动同步在后台跑时，这里是它唯一的可见出口。 */

const POLL_MS = 3000;
const DONE_HOLD_MS = 4000;

const KIND_TEXT = { push: '正在上传', pull: '正在拉取', download: '补拉附件', upload: '上传附件' };

export default function SyncPill({ go }) {
  const [st, setSt] = useState(null);
  const [open, setOpen] = useState(false);

  useEffect(() => {
    let alive = true;
    const load = async () => {
      try {
        const d = await api('GET', '/api/sync/status');
        if (alive) setSt(d);
      } catch { /* 本地接口，失败下轮再试 */ }
    };
    load();
    const id = window.setInterval(load, POLL_MS);
    return () => { alive = false; window.clearInterval(id); };
  }, []);

  if (!st) return null;

  const p = st.progress || {};
  const running = p.status === 'running';
  /* 结束后的短暂保持态：done 打勾 / error 红点，几秒后消失，让人看见结果 */
  const fresh = (p.updated_at || 0) > Date.now() - DONE_HOLD_MS - 2000;
  const justDone = p.status === 'done' && fresh;
  const justError = p.status === 'error' && fresh;

  if (!running && !justDone && !justError) return null;

  const kindText = KIND_TEXT[p.kind] || '同步中';
  const short = running
    ? (p.percent ? `${kindText} ${p.percent}%` : kindText)
    : justDone ? '同步完成' : '同步失败';

  return (
    <div className={`sync-pill${open ? ' open' : ''}`}>
      <button
        type="button"
        className={`sync-pill-main${justError ? ' err' : ''}`}
        aria-label="同步状态"
        onClick={() => setOpen((v) => !v)}
      >
        {running
          ? <LoadingOutlined className="sync-pill-ico spin" />
          : <CheckOutlined className={`sync-pill-ico ${justError ? 'err' : 'ok'}`} />}
        <span className="sync-pill-text">{short}</span>
      </button>
      {open && (
        <div className="sync-pop card" role="dialog" aria-label="同步详情">
          <div className="sync-pop-row">
            <span>阶段</span><b>{p.phase || '—'}</b>
          </div>
          <div className="sync-pop-row">
            <span>详情</span><b>{p.message || '—'}</b>
          </div>
          <div className="sync-pop-row">
            <span>最近上传</span>
            <b>{st.last_push_at ? new Date(st.last_push_at).toLocaleTimeString() : '从未'}</b>
          </div>
          <div className="sync-pop-row">
            <span>最近拉取</span>
            <b>{st.last_pull_at ? new Date(st.last_pull_at).toLocaleTimeString() : '从未'}</b>
          </div>
          {st.last_error && (
            <div className="sync-pop-row err">
              <span>错误</span><b>{st.last_error}</b>
            </div>
          )}
          <Button
            size="small"
            type="text"
            icon={<CloudSyncOutlined />}
            onClick={() => go('#/settings?section=sync')}
          >
            前往云同步设置
          </Button>
        </div>
      )}
    </div>
  );
}
