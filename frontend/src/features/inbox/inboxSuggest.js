/**
 * 收件箱零延迟本地规则智能分流推荐（纯函数，不调 LLM）。
 */

const URL_RE = /https?:\/\/[^\s<>"'()（）\u4e00-\u9fa5]+/gi;
const ERROR_RE = /(?:Traceback \(most recent call last\)|Exception|Error:|ERR_|OOMKilled|OutOfMemory|502 Bad Gateway|504 Gateway|500 Internal|Connection refused|ECONNREFUSED|ETIMEDOUT|NullPointerException|Segmentation fault|panic:|FATAL|ERROR\b|报错|异常堆栈)/i;
const TODO_RE = /(?:^|\s)(?:TODO|FIXME|待办|记得|需要|务必|明天|后天|本周|下周|周五|月底|跟进|处理|修复|确认|联系|安排|提交|检查)/i;
const COUNTDOWN_RE = /(?:倒数|纪念日|生日|发布日|上线日|截止日|到期|deadline|DDL)/i;

export function extractFirstUrl(text) {
  const m = String(text || '').match(URL_RE);
  if (!m || !m[0]) return '';
  return m[0].replace(/[.,;:!?，。；：！？]+$/, '');
}

export function suggestInboxActions(item) {
  if (!item) return [];
  const text = `${item.title || ''}\n${item.body || ''}`.trim();
  if (!text) return [];
  const suggestions = [];

  if (ERROR_RE.test(text)) {
    suggestions.push({
      id: 'troubleshoot_note',
      label: '存为排障笔记',
      reason: '识别到报错日志或异常堆栈',
      kind: 'note',
      titlePrefix: '排障记录：',
    });
    suggestions.push({
      id: 'ask_ai',
      label: '发给 AI 诊断',
      reason: '快速定位根因与修复建议',
      kind: 'ai',
      prompt: `请帮我分析这条报错并给出排查步骤与修复建议：\n\n${text.slice(0, 1800)}`,
    });
  }

  const firstUrl = extractFirstUrl(text);
  if (firstUrl) {
    suggestions.push({
      id: 'add_monitor',
      label: '加入站点监控',
      reason: '包含可拨测的 HTTP(S) 链接',
      kind: 'monitor',
      url: firstUrl,
    });
  }

  if (TODO_RE.test(text)) {
    suggestions.push({
      id: 'to_todo',
      label: '一键转待办',
      reason: '包含行动项 / 时间节点关键词',
      kind: 'todo',
    });
  }

  if (COUNTDOWN_RE.test(text)) {
    suggestions.push({
      id: 'to_countdown',
      label: '设为倒数日',
      reason: '识别到截止 / 纪念日关键词',
      kind: 'countdown',
    });
  }

  return suggestions.slice(0, 4);
}
