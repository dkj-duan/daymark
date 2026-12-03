/** Drag a small frameless desktop window from its quiet header area. */
export function startPopupWindowDrag(key, event) {
  if (event.button !== 0 || event.target.closest('input, textarea, button, a, select')) return;
  const bridge = window.pywebview?.api;
  if (!bridge?.move_feature_popup) return;

  event.preventDefault();
  let x = event.screenX;
  let y = event.screenY;
  let dx = 0;
  let dy = 0;
  let frame = 0;

  const flush = () => {
    frame = 0;
    if (dx || dy) {
      bridge.move_feature_popup(key, dx, dy);
      dx = 0;
      dy = 0;
    }
  };
  const move = (next) => {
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
  };

  window.addEventListener('mousemove', move);
  window.addEventListener('mouseup', stop);
}
