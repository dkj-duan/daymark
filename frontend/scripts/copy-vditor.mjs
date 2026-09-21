/* 把 vditor 的 dist 静态资源拷进后端静态目录。
   vditor 运行时会按 ${cdn}/dist/... 懒加载高亮、语言包、emoji 等，
   cdn 配置为 '/static/vditor'，所以这里要落位到 vigil/static/vditor/dist。
   只保留运行时真正会请求的 js/css/images——d.ts、types、未压缩调试产物
   全部剔除（完整 dist 24MB，精简后小一个数量级，PyInstaller 包也轻）。
   没装 vditor 时跳过（不阻塞构建）。 */
import { cpSync, existsSync, readdirSync, rmSync } from 'node:fs';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const frontendRoot = dirname(dirname(fileURLToPath(import.meta.url)));
const projectRoot = dirname(frontendRoot);
const src = join(frontendRoot, 'node_modules', 'vditor', 'dist');
const dest = join(projectRoot, 'vigil', 'static', 'vditor', 'dist');

if (!existsSync(src)) {
  console.warn('[copy-vditor] 未安装 vditor，跳过资源拷贝');
  process.exit(0);
}
rmSync(dest, { recursive: true, force: true });
cpSync(src, dest, { recursive: true });
for (const drop of ['index.d.ts', 'index.js', 'method.js', 'method.min.js',
  'method.d.ts', 'ts', 'types']) {
  rmSync(join(dest, drop), { recursive: true, force: true });
}
/* js/ 下按需保留：lute 是 Markdown 引擎（运行时必拉），highlight.js 代码高亮，
   i18n 语言包，icons 图标。mathjax/mermaid/katex/graphviz 等渲染器我们没启用，
   剔除后对应代码块退化为普通代码块展示（不报错），体积从 24MB → ~8MB。 */
const jsDir = join(dest, 'js');
if (existsSync(jsDir)) {
  for (const entry of readdirSync(jsDir)) {
    if (!['lute', 'highlight.js', 'i18n', 'icons'].includes(entry)) {
      rmSync(join(jsDir, entry), { recursive: true, force: true });
    }
  }
}
console.log('[copy-vditor] vditor dist → vigil/static/vditor/dist（已剔除非运行时文件）');
