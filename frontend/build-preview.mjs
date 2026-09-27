/* 文件库预览打包：真实 UploadPage（React + antd）→ ../upload-preview.js/.css
   用法：cd frontend && node build-preview.mjs */
import { build } from 'esbuild';

await build({
  entryPoints: ['src/preview-upload.jsx'],
  bundle: true,
  minify: true,
  format: 'iife',
  jsx: 'automatic',
  define: { 'process.env.NODE_ENV': '"production"' },
  loader: { '.js': 'jsx' },
  outfile: '../upload-preview.js',
  logLevel: 'info',
});
