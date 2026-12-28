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
          if (id.includes('/react-dom/') || id.includes('/react/') || id.includes('/scheduler/')) {
            return 'vendor-react';
          }
          if (id.includes('/antd/') || id.includes('/@ant-design/') || id.includes('/rc-')) {
            return 'vendor-antd';
          }
          if (id.includes('/@codemirror/') || id.includes('/@uiw/react-codemirror/') || id.includes('/@lezer/')) {
            return 'vendor-codemirror';
          }
          if (id.includes('/@xterm/')) return 'vendor-xterm';
          if (id.includes('/prosemirror-') || id.includes('/lowlight/') || id.includes('/highlight.js/')) {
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
