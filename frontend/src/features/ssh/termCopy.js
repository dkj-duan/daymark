/**
 * 终端剪贴板与右键菜单入口。主窗 SshTermView 与快捷小窗 SshQuick 共用，
 * 别各自抄一份。
 *
 * 右键策略（2026-11-13）：
 * - 主窗传 onMenu → 右键弹菜单（复制 / 粘贴 / 问 AI / 解释这段），不再直接复制；
 * - 快捷小窗不传 onMenu → 保持「右键即复制选区」的快节奏（小窗第一原则是快）。
 */
export async function writeClipboard(text) {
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

/** 读系统剪贴板文本；被系统拒绝或为空时返回空串（调用方决定提示）。 */
export async function readClipboardText() {
  try {
    return (await navigator.clipboard?.readText?.()) || '';
  } catch {
    return '';
  }
}

export async function copyTermSelection(term, ev) {
  if (ev) {
    ev.preventDefault();
    ev.stopPropagation();
  }
  const text = typeof term?.getSelection === 'function' ? term.getSelection() : '';
  return writeClipboard(text);
}

/** 挂到终端容器：右键 → onMenu({x,y,selection})；未传 onMenu 时退回直接复制选区。 */
export function bindTermContextMenu(box, getTerm, onMenu) {
  if (!box) return () => {};
  const onCtx = (ev) => {
    ev.preventDefault();
    ev.stopPropagation();
    if (!onMenu) {
      void copyTermSelection(getTerm?.(), null);
      return;
    }
    const selection = String(getTerm?.()?.getSelection?.() || '').trim();
    onMenu({ x: ev.clientX, y: ev.clientY, selection });
  };
  box.addEventListener('contextmenu', onCtx);
  return () => box.removeEventListener('contextmenu', onCtx);
}
