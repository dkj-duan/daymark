import { defineConfig } from 'vite';
import react from '@vitejs/plugin-react';

// 构建产物直接输出到 Python 服务的静态目录：
//   npm run build  →  vigil/static/  →  python vigil.py 即可访问
// 开发时：python vigil.py 起后端，npm run dev 起前端（已代理 /api 等请求）
export default defineConfig({
  plugins: [react()],
  base: '/static/',
  build: {
    outDir: '../vigil/static',
    emptyOutDir: true,
    chunkSizeWarningLimit: 2000,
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
