/**
 * SSH 终端日志关键词高亮处理器（零依赖、流式 UTF-8、ANSI 安全、自动避让 vim/htop 备用屏幕）。
 *
 * 设计约束：
 * 1. 仅对未着色的普通文本段（SGR 默认态）做关键词高亮，绝不覆盖 ls / git / 提示符原有配色；
 * 2. 检测到进入备用屏幕（\x1b[?1049h / \x1b[?47h / \x1b[?1047h，如 vim / top / htop / less）时
 *    立即完全透传原始字节，退出备用屏幕后恢复高亮；
 * 3. 使用带 stream:true 的 TextDecoder，避免跨分片 UTF-8 中文字符被截断为乱码。
 */

const ANSI_TOKEN_RE = /(\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\))/g;
const ALT_ENTER_RE = /\x1b\[\?(?:1049|1047|47)h/;
const ALT_LEAVE_RE = /\x1b\[\?(?:1049|1047|47)l/;
const SGR_RE = /^\x1b\[([0-9;]*)m$/;

// 单次扫描高亮规则：按严重程度优先匹配，避免嵌套 ANSI 码
const LOG_RULE_RE = new RegExp(
  [
    // 1. 错误 / 崩溃 / 5xx 故障（亮红加粗）
    '(?<err>\\b(?:FATAL|CRITICAL|PANIC|ERROR|EXCEPTION|Traceback|OOM|OutOfMemory|Segmentation fault|ECONNREFUSED|ETIMEDOUT|Connection refused|502 Bad Gateway|503 Service Unavailable|504 Gateway Timeout)\\b|HTTP\\/[0-9.]+\\s+50[0-9]\\b|\\b(?:status|code)[=:\\s]+50[0-9]\\b)',
    // 2. 警告 / 超时 / 重试（琥珀黄加粗）
    '(?<warn>\\b(?:WARNING|WARN|DEPRECATED|TIMEOUT|Timed out|RETRYING|RETRY|429 Too Many Requests)\\b)',
    // 3. 成功 / 就绪（绿色）
    '(?<ok>\\b(?:SUCCESS|SUCCEEDED|HEALTHY|Listening on)\\b)',
  ].join('|'),
  'gi',
);

const COLOR_ERR = '\x1b[1;31m';
const COLOR_WARN = '\x1b[1;33m';
const COLOR_OK = '\x1b[32m';
const COLOR_RESET = '\x1b[0m';

function highlightPlainSegment(seg) {
  if (!seg || seg.length < 3) return seg;
  return seg.replace(LOG_RULE_RE, (match, ...args) => {
    const groups = args[args.length - 1] || {};
    if (groups.err) return `${COLOR_ERR}${match}${COLOR_RESET}`;
    if (groups.warn) return `${COLOR_WARN}${match}${COLOR_RESET}`;
    if (groups.ok) return `${COLOR_OK}${match}${COLOR_RESET}`;
    return match;
  });
}

export class SshLogHighlighter {
  constructor() {
    this.decoder = new TextDecoder('utf-8');
    this.altScreen = false;
    this.inColor = false;
  }

  _updateControlState(seq) {
    if (ALT_ENTER_RE.test(seq)) {
      this.altScreen = true;
      this.inColor = false;
      return;
    }
    if (ALT_LEAVE_RE.test(seq)) {
      this.altScreen = false;
      this.inColor = false;
      return;
    }
    const m = SGR_RE.exec(seq);
    if (!m) return;
    const codes = m[1] ? m[1].split(';').map((x) => Number(x || 0)) : [0];
    // 只要遇到 0（全重置）或 39（前景默认）就回到默认色态，否则视为原输出自带配色
    const lastReset = codes.lastIndexOf(0);
    const hasFg = codes.some((c, idx) => idx > lastReset && (
      (c >= 30 && c <= 37) || (c >= 90 && c <= 97) || c === 38
    ));
    if (lastReset === codes.length - 1 || (codes.includes(39) && !hasFg)) {
      this.inColor = false;
    } else if (hasFg) {
      this.inColor = true;
    }
  }

  /** 高亮关闭时仅追踪备用屏幕状态，确保重新开启时状态准确。 */
  observe(bytes) {
    const text = this.decoder.decode(bytes, { stream: true });
    if (!text) return;
    let m;
    ANSI_TOKEN_RE.lastIndex = 0;
    while ((m = ANSI_TOKEN_RE.exec(text)) !== null) {
      this._updateControlState(m[0]);
    }
  }

  /** 返回可直接喂给 xterm.write 的字符串（保留原控制序列与配色，仅着色未着色关键词）。 */
  process(bytes) {
    const text = this.decoder.decode(bytes, { stream: true });
    if (!text) return '';
    let out = '';
    let last = 0;
    let m;
    ANSI_TOKEN_RE.lastIndex = 0;
    while ((m = ANSI_TOKEN_RE.exec(text)) !== null) {
      if (m.index > last) {
        const plain = text.slice(last, m.index);
        out += (!this.altScreen && !this.inColor) ? highlightPlainSegment(plain) : plain;
      }
      const seq = m[0];
      out += seq;
      this._updateControlState(seq);
      last = m.index + seq.length;
    }
    if (last < text.length) {
      const tail = text.slice(last);
      out += (!this.altScreen && !this.inColor) ? highlightPlainSegment(tail) : tail;
    }
    return out;
  }
}

/**
 * 识别终端协议自动应答帧（DA/DSR 光标报告等）：分屏广播时不得把某台主机的终端查询应答
 * 广播到其他主机，否则会把 ^[[...R 误写到其它机器的命令行。
 */
export function isTerminalAutoReply(data) {
  if (typeof data !== 'string' || !data.startsWith('\x1b')) return false;
  return /^\x1b\[(?:\?[0-9;]*c|[0-9;]+R|>[0-9;]*c)$/.test(data);
}
