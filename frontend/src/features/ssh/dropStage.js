/**
 * SSH 文件面板拖放：WebView2 的 drop 事件不暴露本机绝对路径
 * （File.path 恒 undefined，只有 Electron 有），所以拖入的文件按
 * webkitGetAsEntry 的相对结构把字节流到 /api/ssh/sftp/stage，换回暂存
 * 目录里的真实路径，再交给既有批量上传 job（collect_upload_items 展开）。
 *
 * 文件数上限与后端 SSH_STAGE_MAX_FILES(800) 对齐：再多就该用
 * 「选择文件夹」按钮（真实路径、零拷贝）。
 */
const STAGE_MAX_FILES = 800;
const STAGE_API = '/api/ssh/sftp/stage';
export const WIN_ABS_PATH_RE = /^(?:[A-Za-z]:[\\/]|\\\\)/;

/** 拖放里若带绝对路径（未来的桌面桥/Electron 口径）直接用，省掉暂存。 */
export function nativePaths(dt) {
  return Array.from(dt?.files || [])
    .map((f) => f?.path)
    .filter((p) => p && WIN_ABS_PATH_RE.test(p));
}

function stageQuery(root, name) {
  const base = `${STAGE_API}?root=${encodeURIComponent(root)}`;
  return name ? `${base}&name=${encodeURIComponent(name)}` : base;
}

async function stageFile(file, rel, root) {
  const res = await fetch(stageQuery(root, rel), {
    method: 'POST',
    headers: { 'Content-Type': 'application/octet-stream' },
    body: file,
  });
  const d = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(d.error || `暂存失败（HTTP ${res.status}）`);
  return d;
}

/** 放弃这次暂存：删掉半棵暂存树（尽力而为，失败不挡用户操作）。 */
export async function cleanupStage(root) {
  try {
    await fetch(stageQuery(root), { method: 'DELETE' });
  } catch (err) {
    console.warn('清理拖放暂存失败', err);
  }
}

function readEntries(reader) {
  return new Promise((resolve, reject) => reader.readEntries(resolve, reject));
}

function entryFile(entry) {
  return new Promise((resolve, reject) => entry.file(resolve, reject));
}

function stageRootId() {
  const raw = globalThis.crypto?.randomUUID?.() || `${Date.now()}${Math.random()}`;
  return raw.replace(/[^0-9a-f]/gi, '').slice(0, 20).toLowerCase()
    || Date.now().toString(16);
}

/** 暂存后的文件 → 可交给批量上传 job 的顶层路径（文件夹＝<root>/<名字>）。 */
function topPathOf(resp) {
  const top = String(resp?.name || '').split('/')[0];
  if (!top) return '';
  const base = String(resp.root_dir || '').replace(/[\\/]+$/, '');
  return `${base}/${top}`;
}

/**
 * 把这次拖放的内容暂存到服务端，返回 {paths, count, bytes, emptyTops}。
 * paths 是顶层路径数组（文件本身 / 文件夹根），可直接进批量上传 job。
 * 中途失败会清掉已暂存的部分并抛错，不留半棵目录。
 */
export async function stageDroppedItems(dt, onProgress) {
  const entries = Array.from(dt?.items || [])
    .filter((it) => it.kind === 'file')
    .map((it) => (typeof it.webkitGetAsEntry === 'function'
      ? it.webkitGetAsEntry() : null))
    .filter(Boolean);
  const files = entries.length ? [] : Array.from(dt?.files || []);
  if (!entries.length && !files.length) {
    return { paths: [], count: 0, bytes: 0, emptyTops: 0 };
  }

  const root = stageRootId();
  const state = { count: 0, bytes: 0, emptyTops: 0 };
  const tops = new Map();   // topKey -> 该顶层项的首个服务端响应（反推净化后路径）
  const flat = [];          // 无 entries 时的文件路径（暂存路径本身就是顶层）
  const oversize = () => new Error(
    `一次最多拖入 ${STAGE_MAX_FILES} 个文件，请用「选择文件夹」按钮上传`);

  const take = async (file, rel, topKey) => {
    if (state.count >= STAGE_MAX_FILES) throw oversize();
    const resp = await stageFile(file, rel, root);
    state.count += 1;
    state.bytes += file.size || 0;
    if (topKey === null) flat.push(resp.path);
    else if (!tops.has(topKey)) tops.set(topKey, resp);
    onProgress?.({ count: state.count, bytes: state.bytes, name: rel });
  };

  const walk = async (entry, prefix, topKey) => {
    if (state.count >= STAGE_MAX_FILES) throw oversize();
    if (entry.isFile) {
      const file = await entryFile(entry);
      await take(file, `${prefix}${entry.name}`, topKey);
      return;
    }
    if (!entry.isDirectory) return;
    let hasChild = false;
    const reader = entry.createReader();
    for (;;) {
      const batch = await readEntries(reader);
      if (!batch.length) break;
      hasChild = true;
      for (const child of batch) {
        await walk(child, `${prefix}${entry.name}/`, topKey);
      }
    }
    if (!hasChild) state.emptyTops += 1;
  };

  try {
    if (entries.length) {
      for (let i = 0; i < entries.length; i += 1) {
        await walk(entries[i], '', `t${i}`);
      }
    } else {
      for (const file of files) {
        await take(file, file.name, null);
      }
    }
  } catch (err) {
    await cleanupStage(root);
    throw err;
  }

  const paths = [...new Set(entries.length
    ? [...tops.values()].map(topPathOf).filter(Boolean)
    : flat)];
  return { paths, count: state.count, bytes: state.bytes, emptyTops: state.emptyTops };
}
