/* SSH 页两段式 + EyeTracker 悬浮球 · 浏览器预览入口
 * 打包真实组件与样式（src/EyeTracker.jsx、src/styles/ssh.css），
 * 用假数据演示「连接列表 → 终端面板」与 AI 悬浮框，不接后端。
 * 产物：cwd/index.html + app.js + app.css（esbuild 打出）。 */
import React, { useState } from 'react';
import { createRoot } from 'react-dom/client';
import { EyeTracker } from './src/EyeTracker.jsx';
import './src/styles/base.css';
import './src/styles/ssh.css';
import './preview.css';

const HOSTS = [
  { id: 1, name: '生产机', host: '115.190.239.218', user: 'root', port: 22, connected: true },
  { id: 2, name: '测试机', host: '106.15.104.171', user: 'root', port: 22, connected: false },
  { id: 3, name: '边缘节点', host: '43.140.243.171', user: 'root', port: 2222, connected: false },
];

const SNIPS = [
  ['磁盘', 'df -h'], ['内存', 'free -m'], ['端口监听', 'ss -tlnp'], ['最近日志', 'journalctl -n 100'],
];

const TERM_LINES = [
  { p: '[root@iv-yebm8mxla8cva4i3n0b4 ~]#', c: ' df -h' },
  { t: 'Filesystem      Size  Used Avail Use% Mounted on' },
  { t: '/dev/vda1        40G  4.2G   34G  11% /' },
  { t: '' },
  { p: '[root@iv-yebm8mxla8cva4i3n0b4 ~]#', c: ' free -m' },
  { t: '               total        used        free      shared' },
  { t: 'Mem:            7701         827        4012         61' },
  { t: '' },
  { p: '[root@iv-yebm8mxla8cva4i3n0b4 ~]#', c: '', cursor: true },
];

function Gate({ onConnect, onEnter }) {
  return (
    <div className="ssh-gate ssh-scroll">
      <div className="ssh-gate-head">
        <span className="ssh-gate-ico">&gt;_</span>
        <div className="ssh-gate-txt">
          <b>SSH 终端</b>
          <span>3 台主机 · 选一台开始</span>
        </div>
        <div className="ssh-gate-acts">
          <button className="ant-btn ant-btn-sm ant-btn-primary demo-btn primary">新建连接</button>
        </div>
      </div>

      <button type="button" className="ssh-gate-resume" onClick={onEnter}>
        <span className="dot" />
        <span className="txt">
          <b>1 个会话在线</b>
          <em>生产机</em>
        </span>
        <span className="go">进入终端 →</span>
      </button>

      <div className="ssh-gate-list">
        {HOSTS.map((h) => (
          <div key={h.id} className={`ssh-gate-host${h.connected ? ' connected' : ''}`}
            onClick={h.connected ? onEnter : onConnect}>
            <span className="ssh-avatar">{h.name[0]}</span>
            <div className="info">
              <div className="nm">
                {h.name}
                {h.connected && <em className="ssh-pill on">已连接</em>}
              </div>
              <div className="sub">{h.user}@{h.host}:{h.port}</div>
            </div>
            <span className="acts">
              <button className="ant-btn ant-btn-sm ant-btn-text demo-btn">编辑</button>
              <button className="ant-btn ant-btn-sm ant-btn-text demo-btn danger">删除</button>
            </span>
            <span className="go">{h.connected ? '进入' : '连接'}</span>
          </div>
        ))}
      </div>

      <p className="ssh-gate-foot">支持密码 / 私钥登录 · 会话保活 · 断线提示 · SFTP 文件互传</p>
    </div>
  );
}

function TermMock({ onBack }) {
  return (
    <div className="ssh-window">
      <div className="ssh-titlebar">
        <span className="mac-dots" aria-hidden="true"><i /><i /><i /></span>
        <span className="ssh-win-title">生产机</span>
        <div className="ssh-tab-list">
          <span className="ssh-tab on">
            <span className="ssh-tab-dot live" />
            <span className="t">生产机</span>
            <span className="x">×</span>
          </span>
          <span className="ssh-tab">
            <span className="ssh-tab-dot" />
            <span className="t">测试机</span>
          </span>
        </div>
        <div className="ssh-tb-acts">
          <button className="ant-btn ant-btn-sm ant-btn-text demo-btn back" onClick={onBack}>← 列表</button>
          <button className="ant-btn ant-btn-sm ant-btn-text demo-btn on">SFTP</button>
          <button className="ant-btn ant-btn-sm ant-btn-text demo-btn">AI</button>
        </div>
      </div>

      <div className="ssh-cols">
        <aside className="ssh-side ssh-scroll">
          <section className="ssh-side-sec">
            <div className="ssh-grp"><span>主机</span></div>
            <div className="ssh-hosts">
              {HOSTS.map((h) => (
                <div key={h.id} className={`ssh-host${h.connected ? ' on' : ''}`}>
                  <span className="ssh-avatar">{h.name[0]}</span>
                  <div className="info">
                    <div className="nm">{h.name}</div>
                    <div className="sub">{h.user}@{h.host}</div>
                  </div>
                </div>
              ))}
            </div>
          </section>
          <section className="ssh-side-sec">
            <div className="ssh-grp"><span>快捷命令</span></div>
            <div className="ssh-snips">
              {SNIPS.map(([n, c]) => (
                <button key={n} type="button" className="ssh-snip">
                  <span className="nm">{n}</span>
                  <span className="cmd">{c}</span>
                </button>
              ))}
            </div>
          </section>
        </aside>

        <main className="ssh-term-col">
          <div className="ssh-term-area">
            <div className="demo-term">
              {TERM_LINES.map((l, i) => (
                <div key={i}>
                  {l.p ? (<><span className="pr">{l.p}</span><span className="cmd">{l.c}</span></>) : l.t}
                  {l.cursor && <span className="cur" />}
                </div>
              ))}
            </div>
          </div>
          <div className="ssh-status">
            <span className="ssh-status-dot on" />
            <span className="ssh-status-label">生产机</span>
            <div className="spacer" />
            <span className="ssh-status-chip"><span>磁盘</span><em>4.2G/40G 11%</em></span>
            <span className="ssh-status-ai">AI 助手</span>
          </div>
        </main>

        <aside className="ssh-sftp">
          <div className="ssh-grp"><span>SFTP 文件</span></div>
          <div className="ssh-sftp-crumbs"><span className="crumb"><button className="on">根目录</button></span></div>
          <div className="ssh-sftp-empty">
            <span className="ico">☐</span>
            <span>目录为空</span>
          </div>
        </aside>
      </div>
    </div>
  );
}

function AiPanel({ onClose }) {
  return (
    <div className="ssh-ai-panel open demo-panel">
      <div className="ssh-ai-head">
        <span className="ssh-ai-avatar">
          <EyeTracker size={30} shape="Ball" eyes="Dots" follow={70} />
        </span>
        <div className="ssh-ai-title">
          <b>AI 运维助手</b>
          <span>生产机</span>
        </div>
        <button className="ant-btn ant-btn-sm ant-btn-text demo-btn" onClick={onClose}>✕</button>
      </div>
      <div className="ssh-ai-list ssh-scroll">
        <div className="ssh-ai-welcome">
          <span className="icon">🤖</span>
          <p>遇到问题，先问 AI</p>
          <span>描述现象让 AI 帮你排查；勾选「附终端输出」AI 能看到你的屏幕；建议的命令可一键发送到终端执行</span>
        </div>
      </div>
      <div className="ssh-ai-chips">
        {['磁盘满了怎么快速定位？', '服务起不来怎么排查？', '看下最近的报错日志'].map((c) => (
          <button key={c} type="button">{c}</button>
        ))}
      </div>
      <div className="ssh-ai-input">
        <div className="ssh-ai-input-row">
          <textarea className="demo-textarea" placeholder="描述问题，如：磁盘占用过高怎么排查" rows={1} />
          <button className="ant-btn ant-btn-sm ant-btn-primary demo-btn primary send">发送</button>
        </div>
        <div className="ssh-ai-hint">Enter 发送 · Shift+Enter 换行 · Esc 关闭</div>
      </div>
    </div>
  );
}

function App() {
  const [stage, setStage] = useState('list');
  const [ai, setAi] = useState(false);
  return (
    <div className={`page-screen ssh-screen stage-${stage}`}>
      {stage === 'list'
        ? <Gate onConnect={() => setStage('term')} onEnter={() => setStage('term')} />
        : <TermMock onBack={() => setStage('list')} />}

      <button type="button" className={`ssh-ai-fab${ai ? ' hide' : ''}`}
        onClick={() => setAi(true)} aria-label="AI 运维助手">
        <EyeTracker size={44} shape="Cube" eyes="Slant" follow={75} bounce={40} />
      </button>

      <div className={`ssh-ai-panel${ai ? '' : ' off'}`}>
        <div className="ssh-ai-head">
          <span className="ssh-ai-avatar">
            <EyeTracker size={30} shape="Ball" eyes="Dots" follow={70} />
          </span>
          <div className="ssh-ai-title">
            <b>AI 运维助手</b>
            <span>{stage === 'term' ? '生产机' : '未连接终端'}</span>
          </div>
          <button className="ant-btn ant-btn-sm ant-btn-text demo-btn" onClick={() => setAi(false)}>✕</button>
        </div>
        <div className="ssh-ai-list ssh-scroll">
          <div className="ssh-ai-welcome">
            <span className="icon"><EyeTracker size={40} shape="Cube" eyes="Slant" idle /></span>
            <p>遇到问题，先问 AI</p>
            <span>描述现象让 AI 帮你排查；勾选「附终端输出」AI 能看到你的屏幕；建议的命令可一键发送到终端执行</span>
          </div>
        </div>
        <div className="ssh-ai-chips">
          {['磁盘满了怎么快速定位？', '服务起不来怎么排查？', '看下最近的报错日志', '端口被占用怎么查？'].map((c) => (
            <button key={c} type="button" disabled>{c}</button>
          ))}
        </div>
        <div className="ssh-ai-input">
          <div className="ssh-ai-input-row">
            <textarea className="demo-textarea" placeholder="描述问题，如：磁盘占用过高怎么排查" rows={1} />
            <button className="ant-btn ant-btn-sm ant-btn-primary demo-btn primary send" disabled>发送</button>
          </div>
          <div className="ssh-ai-hint">Enter 发送 · Shift+Enter 换行 · Esc 关闭</div>
        </div>
      </div>
    </div>
  );
}

createRoot(document.getElementById('root')).render(<App />);
