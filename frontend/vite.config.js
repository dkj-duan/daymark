import { defineConfig } from 'vite';
import { resolve } from 'path';
import react from '@vitejs/plugin-react';

// 构建产物直接输出到 Python 服务的静态目录：
//   npm run build  →  vigil/static/  →  python vigil.py 即可访问
// 多页：主应用 index.html + 热键速记 quick.html + 剪贴板历史 clipboard.html
//       + 待办小窗 todo-quick.html + SSH 小窗 ssh-quick.html + IP 小窗 ip-quick.html
//       + 文件搜索 search-quick.html + 提醒 notify.html + 截图识字结果窗 ocr-panel.html
//       + 快速预览 preview.html + 钉图 pin.html
export default defineConfig({
  plugins: [react()],
  base: '/static/',
  build: {
    outDir: '../vigil/static',
    emptyOutDir: true,
    chunkSizeWarningLimit: 1200,
    rollupOptions: {
      input: {
        main: resolve(__dirname, 'index.html'),
        quick: resolve(__dirname, 'quick.html'),
        clipboard: resolve(__dirname, 'clipboard.html'),
        todoQuick: resolve(__dirname, 'todo-quick.html'),
        sshQuick: resolve(__dirname, 'ssh-quick.html'),
        ipQuick: resolve(__dirname, 'ip-quick.html'),
        searchQuick: resolve(__dirname, 'search-quick.html'),
        notify: resolve(__dirname, 'notify.html'),
        ocrPanel: resolve(__dirname, 'ocr-panel.html'),
        preview: resolve(__dirname, 'preview.html'),
        pin: resolve(__dirname, 'pin.html'),
      },
      output: {
        manualChunks(id) {
          if (!id.includes('node_modules')) return undefined;
          // React 核心与 Ant Design：避免 Rollup 把 commonjsHelpers 塞进 editor 造成循环分包
          if (
            id.includes('/react-dom/')
            || id.includes('/react/')
            || id.includes('/scheduler/')
            || id.includes('/use-sync-external-store/')
          ) {
            return 'vendor-react';
          }
          if (id.includes('/antd/') || id.includes('/@ant-design/') || id.includes('/rc-')) {
            return 'vendor-antd';
          }
          // CodeMirror 仅把核心底座打成轻量包；@codemirror/lang-*、@codemirror/language-data、
          // @codemirror/legacy-modes 与具体语言 @lezer/* 保留自然动态按需分包，彻底告别 1.7MB 巨包
          if (
            id.includes('/@uiw/react-codemirror/')
            || id.includes('/@codemirror/state/')
            || id.includes('/@codemirror/view/')
            || id.includes('/@codemirror/language/')
            || id.includes('/@codemirror/commands/')
            || id.includes('/@codemirror/search/')
            || id.includes('/@codemirror/autocomplete/')
            || id.includes('/@codemirror/lint/')
            || id.includes('/@lezer/common/')
            || id.includes('/@lezer/highlight/')
            || id.includes('/@lezer/lr/')
          ) {
            return 'vendor-cm-core';
          }
          if (id.includes('/@xterm/')) return 'vendor-xterm';
          // 语法高亮与富文本内核分开，且不再与 vendor-react 形成双向引用
          if (id.includes('/highlight.js/') || id.includes('/lowlight/')) {
            return 'vendor-highlight';
          }
          if (id.includes('/prosemirror-') || id.includes('/@tiptap/')) {
            return 'vendor-editor';
          }
          return undefined;
        },
      },
    },
  },
  server: {
    port: 5173,
    proxy: {
      '/api': 'http://127.0.0.1:8686',
      '/status': 'http://127.0.0.1:8686',
      '/badge': 'http://127.0.0.1:8686',
    },
  },
});
