/**
 * 将 AI 服务商返回的原始错误文本（含历史消息中的 JSON 错误体）翻译成简洁中文提示。
 */

const HTTP_CODE_RE = /\bHTTP\s*(\d{3})\b/i;
const LIMIT_RE = /\blimit\s*[:=]\s*(\d+)/i;

export function parseAiError(raw) {
  const text = String(raw || '').trim();
  if (!text) return { summary: '请求失败，请稍后重试', detail: '' };

  const codeMatch = text.match(HTTP_CODE_RE);
  const code = codeMatch ? Number(codeMatch[1]) : 0;
  const low = text.toLowerCase();

  let summary = '';
  if (code === 429 || low.includes('rate limit') || low.includes('too many requests')) {
    if (low.includes('insufficient') || low.includes('quota') || low.includes('balance') || low.includes('exceeded your current')) {
      summary = '账户额度或余额不足，请检查服务商配额或切换到其他模型。';
    } else {
      const m = text.match(LIMIT_RE);
      const cap = m ? `（每分钟上限 ${m[1]} 次）` : '';
      summary = low.includes('tpm')
        ? `触发 Token 速率限制${cap}，请稍候片刻重试或切换模型。`
        : `请求过于频繁，触发限流${cap}，请稍等 1 分钟再试或切换其他模型。`;
    }
  } else if (code === 401 || low.includes('invalid api key') || low.includes('unauthorized')) {
    summary = 'API Key 无效或已过期，请到「设置 → AI 设置」核对密钥。';
  } else if (code === 403) {
    summary = '没有访问权限，请检查 API Key 权限或账户状态。';
  } else if (code === 404 && !text.includes('接口地址或模型不存在')) {
    summary = '接口地址或模型不存在，请核对 Base URL 与模型名称。';
  } else if (code === 400 && low.includes('invalid temperature')) {
    summary = '当前模型不接受该温度参数，系统已支持自动适配，请重试一次。';
  } else if (code === 400 && low.includes('max_tokens')) {
    summary = 'Max Tokens 超出当前模型上限，请到「设置 → AI 设置」调小后重试。';
  } else if (code >= 500 && code <= 504) {
    summary = `AI 服务暂时繁忙或不可用（HTTP ${code}），请稍后重试。`;
  } else if (low.includes('timed out') || low.includes('timeout')) {
    summary = '请求超时，可能是模型响应较慢或网络抖动，请重试或调大超时时间。';
  } else if (low.includes('failed to fetch') || low.includes('connection reset') || low.includes('urlopen error')) {
    summary = '网络连接失败或被重置，请检查本机网络与代理设置。';
  }

  // 如果后端已经翻译过成中文提示，则直接作为摘要展示，不重复套娃
  if (!summary) {
    return { summary: text, detail: '' };
  }
  const alreadyFriendly = text.startsWith('触发') || text.startsWith('请求过于频繁')
    || text.startsWith('额度或余额不足') || text.startsWith('API Key ')
    || text.startsWith('没有调用权限') || text.startsWith('接口地址或模型不存在')
    || text.startsWith('AI 服务暂时繁忙') || text.startsWith('Max Tokens ');
  return {
    summary: alreadyFriendly ? text : summary,
    detail: alreadyFriendly ? '' : text,
  };
}
