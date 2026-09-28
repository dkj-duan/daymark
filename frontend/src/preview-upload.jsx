/* 文件库预览入口：打包真实 UploadPage（React + antd）到根目录 index.html。
   网络层桩：fetch / XMLHttpRequest 被劫持为本地模拟数据——组件代码与
   应用内完全一致，不加任何 mock 分支。仅供设计预览，不参与 vite 构建。 */
import React from 'react';
import { createRoot } from 'react-dom/client';
import { App as AntApp, ConfigProvider, theme as antdTheme } from 'antd';
import zhCN from 'antd/locale/zh_CN';
import dayjs from 'dayjs';
import 'dayjs/locale/zh-cn';
import './styles/base.css';
import './styles/preview-harness.css';
import UploadPage from './pages/UploadPage.jsx';
import UploadProgressOverlay from './pages/upload/UploadProgressOverlay.jsx';
import { antdTheme as brandTheme, getStoredTheme } from './util.js';

dayjs.locale('zh-cn');

/* ---------------- 本地模拟后端 ---------------- */

function installMocks() {
  const now = Date.now();
  let seq = 1;
  let files = [
    {
      id: 'f01', name: '2026Q1-产品路线图.pptx', desc: '含三个季度里程碑与资源排期，全员同步用',
      size: 18_640_000, done: 18_640_000, progress: 100, state: 'done', error: '',
      url: 'https://daymark-demo.oss-cn-hangzhou.aliyuncs.com/demo/q1.pptx?sig=preview',
      key: 'daymark/default/uploads/2026/09/a1b2c3d4-2026Q1.pptx',
      created_at: now - 40 * 60 * 1000,
    },
    {
      id: 'f02', name: '发布会主视觉-横版.png', desc: '3840 宽主 KV，印刷用 CMYK 版本另存',
      size: 8_210_000, done: 8_210_000, progress: 100, state: 'done', error: '',
      url: 'https://daymark-demo.oss-cn-hangzhou.aliyuncs.com/demo/kv.png?sig=preview',
      key: 'daymark/default/uploads/2026/09/b2c3d4e5-发布会主视觉.png',
      created_at: now - 3 * 60 * 60 * 1000,
    },
    {
      id: 'f03', name: '周会录屏-0922.mp4', desc: '需求评审全程录屏，1.5 倍速看重点段落',
      size: 486_000_000, done: 486_000_000, progress: 100, state: 'done', error: '',
      url: 'https://daymark-demo.oss-cn-hangzhou.aliyuncs.com/demo/week.mp4?sig=preview',
      key: 'daymark/default/uploads/2026/09/c3d4e5f6-周会录屏.mp4',
      created_at: now - 8 * 60 * 60 * 1000,
    },
    {
      id: 'f04', name: '客户资料归档.zip', desc: '华东区三个客户的合同扫描件与报价单',
      size: 52_400_000, done: 52_400_000, progress: 100, state: 'done', error: '',
      url: 'https://daymark-demo.oss-cn-hangzhou.aliyuncs.com/demo/archive.zip?sig=preview',
      key: 'daymark/default/uploads/2026/08/d4e5f6a7-客户资料归档.zip',
      created_at: now - 2 * 86400 * 1000,
    },
    {
      id: 'f05', name: '接口文档-v3.2.md', desc: '网关鉴权与限流说明，已同步给外包团队',
      size: 86_000, done: 86_000, progress: 100, state: 'done', error: '',
      url: 'https://daymark-demo.oss-cn-hangzhou.aliyuncs.com/demo/api.md?sig=preview',
      key: 'daymark/default/uploads/2026/08/e5f6a7b8-接口文档.md',
      created_at: now - 3 * 86400 * 1000,
    },
    {
      id: 'f06', name: '旧版官网备份.tar.gz', desc: '迁移前的整站静态资源备份，回滚时用',
      size: 230_000_000, done: 230_000_000, progress: 100, state: 'done', error: '',
      url: 'https://daymark-demo.oss-cn-hangzhou.aliyuncs.com/demo/site.tar.gz?sig=preview',
      key: 'daymark/default/uploads/2026/08/f6a7b8c9-旧版官网备份.tar.gz',
      created_at: now - 5 * 86400 * 1000,
    },
    {
      id: 'f07', name: '团队合影-年会.jpg', desc: '前排左三是新同事，别再裁掉了',
      size: 6_400_000, done: 6_400_000, progress: 100, state: 'done', error: '',
      url: 'https://daymark-demo.oss-cn-hangzhou.aliyuncs.com/demo/team.jpg?sig=preview',
      key: 'daymark/default/uploads/2026/07/a7b8c9d0-团队合影.jpg',
      created_at: now - 9 * 86400 * 1000,
    },
    {
      id: 'f08', name: '数据库迁移脚本.sql', desc: '灰度库切主库的 DDL 全集，执行前先备份',
      size: 46_000, done: 0, progress: 42, state: 'uploading', error: '',
      url: '', key: 'daymark/default/uploads/2026/09/b8c9d0e1-迁移脚本.sql',
      created_at: now - 30 * 1000,
    },
    {
      id: 'f09', name: '旧备份-别用了.zip', desc: '2024 年的历史包，云端校验失败',
      size: 99_000_000, done: 0, progress: 0, state: 'error',
      error: '云端上传失败 403 AccessDenied：请检查 AccessKey 授权',
      url: '', key: 'daymark/default/uploads/2026/07/c9d0e1f2-旧备份.zip',
      created_at: now - 12 * 86400 * 1000,
    },
  ];

  // 演示：种子中的「上传中」条目自动推进到完成
  const seeded = files.find((f) => f.state === 'uploading');
  if (seeded) {
    const t = setInterval(() => {
      seeded.progress = Math.min(100, seeded.progress + 6);
      seeded.done = Math.round(seeded.size * seeded.progress / 100);
      if (seeded.progress >= 100) {
        seeded.state = 'done';
        seeded.url = `https://daymark-demo.oss-cn-hangzhou.aliyuncs.com/${seeded.key}?sig=preview`;
        clearInterval(t);
      }
    }, 500);
  }

  const json = (data, status = 200) => Promise.resolve(new Response(
    JSON.stringify(data), { status, headers: { 'Content-Type': 'application/json' } }));

  const origFetch = window.fetch.bind(window);
  window.fetch = (input, init = {}) => {
    const url = typeof input === 'string' ? input : input.url;
    const method = (init.method || 'GET').toUpperCase();
    if (url.startsWith('/api/upload/config')) {
      return json({
        configured: true, reason: '', bucket: 'daymark-demo',
        max_bytes: 107374182400,
      });
    }
    if (url.startsWith('/api/uploads')) {
      const id = url.split('/').pop();
      if (method === 'GET') return json({ files });
      if (method === 'PUT') {
        const f = files.find((x) => x.id === id);
        if (!f) return json({ error: '记录不存在' }, 404);
        const body = JSON.parse(init.body || '{}');
        if (body.name != null) f.name = body.name;
        if (body.desc != null) f.desc = body.desc;
        if (body.type != null) f.type = body.type;
        return json({ ok: true, file: f });
      }
      if (method === 'DELETE') {
        files = files.filter((x) => x.id !== id);
        return json({ ok: true });
      }
    }
    if (url.startsWith('/api/upload/cancel')) {
      const body = JSON.parse(init.body || '{}');
      const f = files.find((x) => x.id === body.job_id);
      if (f && f.state === 'uploading') { f.state = 'cancelled'; f.error = '已取消'; }
      return json({ ok: true });
    }
    return origFetch(input, init);
  };

  // POST /api/upload/file 走 XHR：模拟本机接收进度 + 后台 OSS 推进
  const XO = XMLHttpRequest.prototype;
  const origOpen = XO.open;
  const origSend = XO.send;
  XO.open = function (method, url, ...rest) {
    this.__mockUp = String(url).startsWith('/api/upload/file');
    this.__mockUrl = String(url);
    return origOpen.call(this, method, url, ...rest);
  };
  XO.send = function (body) {
    if (!this.__mockUp) return origSend.call(this, body);
    const self = this;
    const qs = new URLSearchParams(self.__mockUrl.split('?')[1] || '');
    const name = qs.get('name') || 'file';
    const desc = qs.get('desc') || '';
    const ftype = qs.get('type') || '';
    const size = (body && body.size) || 1024;
    const id = `mock-${seq++}`;
    let p = 0;
    const t = setInterval(() => {
      p = Math.min(100, p + 6 + Math.random() * 7);
      try { self.upload.onprogress?.({ lengthComputable: true, loaded: p, total: 100 }); } catch { /* noop */ }
      if (p < 100) return;
      clearInterval(t);
      const key = `daymark/default/uploads/2026/09/${Math.random().toString(16).slice(2, 10)}-${name}`;
      files.unshift({
        id, name, desc, type: ftype, size, done: 0, progress: 0,
        state: 'uploading', error: '', url: '', key, created_at: Date.now(),
      });
      Object.defineProperty(self, 'status', { value: 200 });
      Object.defineProperty(self, 'responseText', {
        value: JSON.stringify({ job_id: id, name, key, size }),
      });
      self.onload?.();
      let q = 0;
      const t2 = setInterval(() => {
        const f = files.find((x) => x.id === id);
        // 已被取消等终态：停止推进，避免覆盖状态
        if (!f || f.state !== 'uploading') { clearInterval(t2); return; }
        q = Math.min(100, q + 11);
        f.progress = q;
        f.done = Math.round(size * q / 100);
        if (q >= 100) {
          f.state = 'done';
          f.url = `https://daymark-demo.oss-cn-hangzhou.aliyuncs.com/${encodeURIComponent(key)}?sig=preview`;
          clearInterval(t2);
        }
      }, 280);
    }, 70);
    self.addEventListener('abort', () => clearInterval(t));
  };
}

/* ---------------- 挂载 ---------------- */

installMocks();

const mode = getStoredTheme();
document.documentElement.dataset.theme = mode;
document.title = '日迹 · 文件库（预览）';

// 预览专用：深浅色切换浮钮
const toggle = document.createElement('button');
toggle.type = 'button';
toggle.textContent = mode === 'dark' ? '切浅色' : '切深色';
toggle.style.cssText = [
  'position:fixed', 'right:18px', 'bottom:18px', 'z-index:9999',
  'padding:7px 14px', 'border-radius:999px', 'border:1px solid var(--border)',
  'background:var(--card)', 'color:var(--text2)', 'font-size:12.5px',
  'cursor:pointer', 'box-shadow:var(--shadow-2)',
].join(';');
toggle.onclick = () => {
  localStorage.setItem('vigil_theme', mode === 'dark' ? 'light' : 'dark');
  window.location.reload();
};
document.body.appendChild(toggle);

const isDark = mode === 'dark';

createRoot(document.getElementById('root')).render(
  <ConfigProvider
    locale={zhCN}
    theme={brandTheme(mode, {
      algorithm: isDark ? antdTheme.darkAlgorithm : antdTheme.defaultAlgorithm,
    })}
  >
    <AntApp>
      <UploadPage go={(h) => { window.location.hash = h; }} />
      {/* 与 App.jsx 相同：全局上传进度浮层 */}
      <UploadProgressOverlay />
    </AntApp>
  </ConfigProvider>,
);
