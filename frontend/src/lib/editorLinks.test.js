import test from 'node:test';
import assert from 'node:assert/strict';
import { handleEditorLinkClick } from './editorLinks.js';

globalThis.window = { getSelection: () => ({ isCollapsed: true }) };
function event(href, extra = {}) {
  return { target: { closest: () => ({ getAttribute: () => href }) },
    preventDefault() { this.prevented = true; }, ...extra };
}
test('网页链接打开外部浏览器，内部链接仍需 Ctrl', () => {
  const opened = [];
  const external = event('https://example.com/path');
  assert.equal(handleEditorLinkClick(external, () => {}, (url) => opened.push(url)), true);
  assert.equal(external.prevented, true);
  assert.deepEqual(opened, ['https://example.com/path']);
  const internal = event('#/notes/abcdefgh');
  assert.equal(handleEditorLinkClick(internal, () => {}, () => {}), false);
  internal.ctrlKey = true;
  assert.equal(handleEditorLinkClick(internal, (uid) => opened.push(uid), () => {}), true);
  assert.equal(opened[1], 'abcdefgh');
});
test('不打开非网页协议或拖选中的链接', () => {
  assert.equal(handleEditorLinkClick(event('file:///x'), null, () => assert.fail()), false);
  window.getSelection = () => ({ isCollapsed: false });
  assert.equal(handleEditorLinkClick(event('https://example.com'), null, () => assert.fail()), false);
});
