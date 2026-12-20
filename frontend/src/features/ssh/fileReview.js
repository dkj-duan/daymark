// 保守遮盖常见的单行凭据，发送前仍需用户核对。
export function prepareExcerpt(text) {
  if (/-----BEGIN [^\r\n]*PRIVATE KEY-----/i.test(text)) {
    throw new Error('文件包含私钥，请改选可分享的文本文件');
  }
  return text.replace(
    /^([ \t]*(?:export[ \t]+)?["']?[\w.-]*(?:password|passwd|secret|token|api[_-]?key|access[_-]?key|authorization)["']?[ \t]*[:=][ \t]*).+$/gim,
    '$1[已隐藏]',
  );
}

export const reviewQuestions = [
  { label: '解释内容', prompt: '请概括这段文件的用途和关键内容，标出需要注意的地方。' },
  { label: '分析日志', prompt: '请按时间梳理这段日志里的异常，引用证据，区分已确认的问题和待验证的原因。' },
  { label: '检查配置', prompt: '请检查这段配置中的错误、冲突和潜在风险，并给出只读的验证步骤。' },
];

export function reviewQuestion(path) {
  if (/\.log(?:\.\d+)?$/i.test(path) || path.startsWith('/var/log/')) return reviewQuestions[1].prompt;
  if (/\.(?:conf|ini|env|ya?ml|toml|properties|cfg|json)$/i.test(path)) return reviewQuestions[2].prompt;
  return reviewQuestions[0].prompt;
}
