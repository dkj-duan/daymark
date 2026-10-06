/* SSH 页三栏工作台 + EyeTracker 悬浮球 · 浏览器预览入口
 * 打包真实组件与样式（src/EyeTracker.jsx、src/styles/ssh.css），
 * 用假数据演示三栏布局（左主机 | 中终端 | 右信息占位）与 AI 悬浮框，不接后端。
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

function Rail() {
  return (
    <aside className="ssh-rail ssh-scroll">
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
  );
}

function Main() {
  const [sftp, setSftp] = useState(false);
  return (
    <main className="ssh-main">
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
        <button type="button" className="ssh-tab-add">+</button>
      </div>
      <div className="ssh-toolbar">
        <button type="button" className="ant-btn ant-btn-sm ant-btn-text demo-btn">新建会话</button>
        <button type="button" className="ant-btn ant-btn-sm ant-btn-text demo-btn">断开</button>
        <button type="button" className="ant-btn ant-btn-sm ant-btn-text demo-btn" disabled>重连</button>
        <button type="button"
          className={`ant-btn ant-btn-sm ant-btn-text demo-btn${sftp ? ' on' : ''}`}
          onClick={() => setSftp((v) => !v)}>SFTP</button>
        <button type="button" className="ant-btn ant-btn-sm ant-btn-text demo-btn" disabled>端口转发</button>
        <button type="button" className="ant-btn ant-btn-sm ant-btn-text demo-btn" disabled>设置</button>
        <div className="spacer" />
        <button type="button" className="ant-btn ant-btn-sm ant-btn-text demo-btn">AI</button>
      </div>
      <div className="ssh-term-area">
        <div className="demo-term">
          {TERM_LINES.map((l, i) => (
            <div key={i}>
              {l.p ? (<><span className="pr">{l.p}</span><span className="cmd">{l.c}</span></>) : l.t}
              {l.cursor && <span className="cur" />}
            </div>
          ))}
        </div>
        {sftp && (
          <div className="ssh-sftp-overlay">
            <div className="ssh-grp"><span>SFTP 文件</span></div>
            <div className="ssh-sftp-crumbs"><span className="crumb"><button className="on">根目录</button></span></div>
            <div className="ssh-sftp-empty">
              <span>目录为空</span>
            </div>
          </div>
        )}
      </div>
      <div className="ssh-status">
        <span className="ssh-status-dot on" />
        <span className="ssh-status-label">生产机</span>
        <div className="spacer" />
        <span className="ssh-status-chip"><span>磁盘</span><em>4.2G/40G 11%</em></span>
        <span className="ssh-status-ai">AI 助手</span>
      </div>
      <div className="ssh-cmdbar-slot" />
    </main>
  );
}

function Panel() {
  return (
    <aside className="ssh-panel ssh-scroll">
      <div className="ssh-panel-placeholder">主机信息 · 快捷命令 · 连接统计</div>
    </aside>
  );
}

function App() {
  const [ai, setAi] = useState(false);
  return (
    <div className="page-screen ssh-screen">
      <Rail />
      <Main />
      <Panel />

      <button type="button" className={`ssh-ai-fab${ai ? ' hide' : ''}`}
        onClick={() => setAi(true)} aria-label="AI 运维助手">
        <EyeTracker size={44} shape="Cube" eyes="Slant" follow={75} bounce={40} />
      </button>

      <div className={`ssh-ai-panel${ai ? ' open' : ''}`}>
        <div className="ssh-ai-head">
          <span className="ssh-ai-avatar">
            <EyeTracker size={30} shape="Cube" eyes="Slant" follow={70} />
          </span>
          <div className="ssh-ai-title">
            <b>AI 运维助手</b>
            <span>生产机</span>
          </div>
          <button className="ant-btn ant-btn-sm ant-btn-text demo-btn" onClick={() => setAi(false)}>✕</button>
        </div>
        <div className="ssh-ai-list ssh-scroll">
          <div className="ssh-ai-welcome">
            <span className="icon"><EyeTracker size={40} shape="Cube" eyes="Slant" idle /></span>
            <p>遇到问题，先问 AI</p>
            <span>描述现象让 AI 帮你排查；勾选「附终端输出」AI 能看到你的屏幕；建议的命令可一键发送到终端执行</span>
          </div>
          <div className="bubble-row user">
            <div className="bubble"><span className="txt">磁盘满了怎么快速定位？</span></div>
          </div>
          <div className="bubble-row assistant">
            <span className="bub-avatar">
              <EyeTracker size={26} shape="Cube" eyes="Slant" follow={70} />
            </span>
            <div className="bubble">
              <details className="think"><summary>思考过程 ▸</summary>
                <div className="think-body">先看 df -h 找到占用高的分区…</div>
              </details>
              <div className="code-card">
                <div className="code-head">
                  <span className="lang">bash</span>
                  <div className="ops">
                    <button className="ant-btn ant-btn-sm ant-btn-text demo-btn" title="复制">⧉</button>
                    <button className="ant-btn ant-btn-sm ant-btn-text demo-btn" title="发送到终端">▶</button>
                  </div>
                </div>
                <pre>df -h</pre>
              </div>
            </div>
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
