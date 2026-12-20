// Only read explicitly selected files, locally. The request carries the reviewed excerpt.
export const ACCEPT = '.txt,.md,.markdown,.csv,.tsv,.log,.json,.jsonl,.xml,.yaml,.yml,.sql,.ini,.toml,.py,.js,.ts,.sh,.ps1,.java,.go,.rs,.css,.html';
export const EXCERPT_LIMIT = 6000;
export const FILE_LIMIT = 3;

export function maskSecrets(text) {
  return text
    .replace(/(["']?(?:password|passwd|api[_-]?key|access[_-]?token|secret|token|authorization|cookie|密码)["']?\s*[:=]\s*)(?:"[^"\r\n]*"|'[^'\r\n]*'|[^\r\n,}]+)/gi, '$1[已隐藏]')
    .replace(/\b(?:sk-[\w-]{16,}|ghp_\w{20,}|Bearer\s+[\w.+/=-]+)/gi, '[已隐藏]');
}

export async function readExcerpt(file) {
  if (file.name.length > 180 || /^(\.env\b|id_(rsa|ed25519)|credentials\b|secrets?\b)/i.test(file.name)
      || !ACCEPT.split(',').includes(file.name.slice(file.name.lastIndexOf('.')).toLowerCase())) {
    throw new Error('请选择文本、表格、日志或代码文件，请勿添加凭据');
  }
  if (file.size > 5 * 1024 * 1024) throw new Error('单个文件最多 5 MB，请先截取需要的部分');
  const bytes = await file.arrayBuffer();
  let text;
  try {
    text = new TextDecoder('utf-8', { fatal: true }).decode(bytes);
  } catch {
    text = new TextDecoder('gb18030', { fatal: true }).decode(bytes);
  }
  if (!text.trim() || text.includes('\0') || /-----BEGIN [A-Z ]*PRIVATE KEY-----/.test(text)) {
    throw new Error('不能添加空文件、二进制文件或含私钥的文件');
  }
  const tail = /\.log$/i.test(file.name);
  const masked = maskSecrets(text);
  const excerpt = tail ? masked.slice(-EXCERPT_LIMIT) : masked.slice(0, EXCERPT_LIMIT);
  return { name: file.name, text: excerpt, masked: masked !== text,
    clipped: masked.length > EXCERPT_LIMIT ? (tail ? '仅取结尾' : '仅取开头') : '' };
}
