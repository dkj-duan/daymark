/* 终端字节流净化器：剥离 xterm.js 6 无法处理的查询序列。
   详见 SshPage.jsx 顶部的完整说明（两类会卡死写入管线 + 应答型查询
   会在会话重放时被 shell 回显成乱码）。 */
export default class TermStreamSanitizer {
  constructor() {
    this.state = 0;
    this.hold = [];
  }
  // 0常态 1见ESC 2见DCS 3见+ 4吞DCS 5吞中见ESC 6 CSI收集 7见$中间字节
  // 8 OSC收集 9 OSC中见ESC
  feed(bytes) {
    const out = [];
    for (const b of bytes) {
      switch (this.state) {
        case 0:
          if (b === 0x1b) this.state = 1;
          else out.push(b);
          break;
        case 1:
          if (b === 0x50) this.state = 2;                    // DCS 引入
          else if (b === 0x5b) { this.hold = [0x1b, 0x5b]; this.state = 6; }
          else if (b === 0x5d) { this.hold = [0x1b, 0x5d]; this.state = 8; }  // OSC
          else { out.push(0x1b, b); this.state = 0; }
          break;
        case 2:
          if (b === 0x2b) { this.hold = [0x1b, 0x50, 0x2b]; this.state = 3; }
          else { out.push(0x1b, 0x50, b); this.state = 0; }
          break;
        case 3:
          if (b === 0x71) { this.hold = []; this.state = 4; }   // +q → 吞整个查询
          else { out.push(...this.hold, b); this.hold = []; this.state = 0; }
          break;
        case 4:
          if (b === 0x1b) this.state = 5;
          break;
        case 5:
          if (b === 0x5c) this.state = 0;                    // ST → 结束
          else if (b !== 0x1b) this.state = 4;
          break;
        case 6: {                                            // CSI 参数区
          this.hold.push(b);
          if (b === 0x24) this.state = 7;                    // '$' 中间字节
          else if (b >= 0x40 && b <= 0x7e) {                 // 终字节
            // DA(`…c`) 与 DSR(`…n`) 是应答型查询：剥掉（含 `>` 参数变体）
            if (b === 0x63 || b === 0x6e) this.hold = [];
            else out.push(...this.hold);
            this.hold = [];
            this.state = 0;
          } else if (b < 0x20) {                             // 控制字符内嵌（罕见）
            out.push(...this.hold); this.hold = [b] /*重新起头*/;
            this.state = b === 0x1b ? 1 : 0;
          }
          break;
        }
        case 7: {                                            // 见 '$' 后
          this.hold.push(b);
          if (b === 0x70) { this.hold = []; this.state = 0; } // 'p' → DECRQM，吞
          else if (b >= 0x40 && b <= 0x7e) {                 // 其他终字节，放行
            out.push(...this.hold); this.hold = []; this.state = 0;
          } else if (b < 0x20) {
            out.push(...this.hold); this.hold = [b];
            this.state = b === 0x1b ? 1 : 0;
          }
          break;
        }
        case 8: {                                            // OSC 内容
          if (b === 0x07) this._osc_done(out, [b]);          // BEL 终止
          else if (b === 0x1b) this.state = 9;               // 可能是 ST
          else this.hold.push(b);
          break;
        }
        case 9: {                                            // OSC 中见 ESC
          if (b === 0x5c) this._osc_done(out, [0x1b, b]);    // ST 终止
          else {                                             // ESC 是内容
            this.hold.push(0x1b, b);
            this.state = 8;
          }
          break;
        }
      }
    }
    return out.length === bytes.length ? bytes : Uint8Array.from(out);
  }
  /* OSC 终结：含 '?' 的形态是查询（如 OSC 10;? / OSC 4;n;?）→ 连终止符一起吞；
     其余（设标题/设颜色等命令）连终止符原样放行。 */
  _osc_done(out, term) {
    if (!this.hold.includes(0x3f)) out.push(...this.hold, ...term);
    this.hold = [];
    this.state = 0;
  }
}
