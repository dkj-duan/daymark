import { readFile } from 'node:fs/promises';
import { resolve } from 'node:path';
import { fileURLToPath } from 'node:url';
import { RELEASES } from '../src/features/changelog/releases.js';

const [mode, version, output = fileURLToPath(new URL('../../vigil/static', import.meta.url))] = process.argv.slice(2);

async function verify() {
  const latest = RELEASES[0];
  if (!latest || latest.version !== version) {
    throw new Error(`更新日志首条为 ${latest?.version ?? '空'}，打包版本为 ${version}`);
  }
  const index = await readFile(resolve(output, 'index.html'), 'utf8');
  const entry = index.match(/<script[^>]+src="\/static\/(assets\/main-[\w-]+\.js)"/)?.[1];
  if (!entry) throw new Error('主页面缺少构建后的入口脚本');
  const main = await readFile(resolve(output, entry), 'utf8');
  const names = new Set(main.match(/ChangelogPage-[\w-]+\.js/g) || []);
  if (names.size !== 1) throw new Error('主页面的更新日志模块缺失或存在歧义');
  const [name] = names;
  const bundle = await readFile(resolve(output, 'assets', name), 'utf8');
  const built = bundle.match(/(?:\{|,)version:"([\d.]+(?:-(?:alpha|beta|rc)\.\d+)?)",date:"([\d-]+)",title:("(?:[^"\\]|\\.)*")/);
  if (!built || built[1] !== latest.version || built[2] !== latest.date || JSON.parse(built[3]) !== latest.title) {
    throw new Error(`运行目录加载的更新日志与源码不一致：${name}`);
  }
  console.log(`更新日志校验通过 · v${version} · ${name}`);
}

try {
  if (!/^\d+\.\d+\.\d+(?:-(?:alpha|beta|rc)\.\d+)?$/.test(version ?? '')) throw new Error('需要 x.y.z 或 x.y.z-beta.1 格式的版本号');
  if (mode === 'verify') await verify();
  else if (mode === 'notes') console.log(RELEASES.find((item) => item.version === version)?.title || '');
  else throw new Error('用法：node release-data.mjs verify|notes <版本> [静态目录]');
} catch (error) {
  console.error(error.message);
  process.exitCode = 1;
}
