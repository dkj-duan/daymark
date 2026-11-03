/**
 * xterm 终端右键复制选区。
 * 主窗 SshTermView 与快捷小窗 SshQuick 共用，别各自抄一份。
 *
 * 行为：
 * - 有选区 → 复制到系统剪贴板，吞掉浏览器菜单
 * - 无选区 → 吞掉菜单（终端里原生右键没有可用项；需要粘贴用 Ctrl+Shift+V / 右键无选区可扩展）
 */
export async function copyTermSelection(term, ev) {
  if (ev) {
    ev.preventDefault();
    ev.stopPropagation();
  }
  const text = typeof term?.getSelection === 'function' ? term.getSelection() : '';
  if (!text) return false;
  try {
    if (navigator.clipboard?.writeText) {
      await navigator.clipboard.writeText(text);
      return true;
    }
  } catch { /* fall through to execCommand */ }
  // WebView / 非安全上下文兜底
  try {
    const ta = document.createElement('textarea');
    ta.value = text;
    ta.setAttribute('readonly', '');
    ta.style.cssText = 'position:fixed;left:-9999px;top:0;opacity:0;';
    document.body.appendChild(ta);
    ta.select();
    const ok = document.execCommand('copy');
    document.body.removeChild(ta);
    return ok;
  } catch {
    return false;
  }
}

/** 挂到终端容器：右键 → 复制选区（返回解绑函数）。 */
export function bindTermContextMenu(box, getTerm) {
  if (!box) return () => {};
  const onCtx = (ev) => {
    void copyTermSelection(getTerm?.(), ev);
  };
  box.addEventListener('contextmenu', onCtx);
  return () => box.removeEventListener('contextmenu', onCtx);
}
