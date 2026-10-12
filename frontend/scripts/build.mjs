// npm run build 入口：把 esbuild 的临时目录挪到项目内 frontend/.tmp 再跑构建链。
// 起因：个别 Windows 机器的 %TEMP% 被沙箱类软件改过权限，esbuild 转译完删不掉
// %TEMP%\esbuild-* 临时文件（Access is denied）导致整个构建被打断。
// esbuild 走 os.tmpdir()（读 TEMP/TMP 环境变量），在这里重定向即可绕开；
// 其他机器不受影响（在哪儿放临时文件都一样）。.tmp 已进 .gitignore。
import { spawnSync } from 'node:child_process';
import { mkdirSync } from 'node:fs';
import path from 'node:path';
import { fileURLToPath } from 'node:url';

const root = path.dirname(path.dirname(fileURLToPath(import.meta.url)));
const tmp = path.join(root, '.tmp');
mkdirSync(tmp, { recursive: true });

const env = { ...process.env, TEMP: tmp, TMP: tmp };
const r = spawnSync('npm run check && vite build && node scripts/copy-vditor.mjs', {
  cwd: root,
  env,
  stdio: 'inherit',
  shell: true,
});
process.exit(r.status ?? 1);
