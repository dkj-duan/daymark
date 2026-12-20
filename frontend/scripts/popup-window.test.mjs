import { test } from 'node:test';
import assert from 'node:assert/strict';
import { isComposing, startPopupWindowDrag } from '../src/lib/popupWindow.js';

test('原生和 React 键盘事件都识别输入法选词', () => {
  assert.equal(isComposing({ isComposing: true }), true);
  assert.equal(isComposing({ nativeEvent: { keyCode: 229 } }), true);
  assert.equal(isComposing({ nativeEvent: { isComposing: false, keyCode: 13 } }), false);
});

for (const [feature, method] of [
  ['quick', 'move_feature_popup'], ['clipboard', 'move_clipboard_popup'], ['ssh', 'move_ssh_quick'],
]) {
  test(feature + ' 拖动合并位移，失焦停止且不抢按钮点击', t => {
    const calls = [];
    const api = { [method]: (...args) => calls.push(args) };
    const target = new EventTarget();
    const frames = new Map();
    globalThis.window = Object.assign(target, { pywebview: { api } });
    globalThis.requestAnimationFrame = fn => { frames.set(1, fn); return 1; };
    globalThis.cancelAnimationFrame = id => frames.delete(id);
    t.after(() => {
      delete globalThis.window;
      delete globalThis.requestAnimationFrame;
      delete globalThis.cancelAnimationFrame;
    });
    const down = { button: 0, screenX: 12, screenY: 10, preventDefault: () => assert.fail() };
    startPopupWindowDrag(feature, { ...down, target: { closest: () => true } });
    startPopupWindowDrag(feature, { ...down, target: { closest: () => false }, preventDefault() {} });
    const move = (screenX, screenY) => target.dispatchEvent(Object.assign(
      new Event('mousemove'), { screenX, screenY, buttons: 1 }));
    move(18, 9);
    move(32, 5);
    assert.equal(calls.length, 0);
    target.dispatchEvent(new Event('blur'));
    assert.deepEqual(calls, [feature === 'quick' ? ['quick', 20, -5] : [20, -5]]);
    move(99, 99);
    assert.equal(frames.size, 0);
  });
}
