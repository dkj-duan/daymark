/** Drag a small frameless desktop window from its quiet header area. */
export function startPopupWindowDrag(key, event) {
  if (event.button !== 0 || event.target.closest('input, textarea, button, a, select, [role=button], .ant-select')) return;
  const bridge = window.pywebview?.api;
  if (!bridge) return;
  // 旧版宿主在剪贴板与 SSH 上提供单独的桥，调用签名不带窗口名。
  const moveWindow = key === 'clipboard' ? bridge.move_clipboard_popup?.bind(bridge)
    : key === 'ssh' ? bridge.move_ssh_quick?.bind(bridge)
      : bridge.move_feature_popup?.bind(bridge, key);
  if (!moveWindow) return;

  event.preventDefault();
  let x = event.screenX;
  let y = event.screenY;
  let dx = 0;
  let dy = 0;
  let frame = 0;

  const flush = () => {
    frame = 0;
    if (dx || dy) {
      moveWindow(dx, dy);
      dx = 0;
      dy = 0;
    }
  };
  const move = (next) => {
    if (!(next.buttons & 1)) { stop(); return; }
    dx += next.screenX - x;
    dy += next.screenY - y;
    x = next.screenX;
    y = next.screenY;
    if (!frame) frame = requestAnimationFrame(flush);
  };
  const stop = () => {
    if (frame) {
      cancelAnimationFrame(frame);
      flush();
    }
    window.removeEventListener('mousemove', move);
    window.removeEventListener('mouseup', stop);
    window.removeEventListener('blur', stop);
  };

  window.addEventListener('mousemove', move);
  window.addEventListener('mouseup', stop);
  window.addEventListener('blur', stop);
}

export function isComposing(event) {
  const native = event.nativeEvent || event;
  return native.isComposing || native.keyCode === 229;
}
