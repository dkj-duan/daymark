import assert from 'node:assert/strict';
import { afterEach, beforeEach, test } from 'node:test';
import { transitionTheme } from '../src/lib/themeTransition.js';

let styles, classes, transitions;
beforeEach(() => {
  styles = new Map();
  classes = new Set();
  transitions = [];
  globalThis.window = { innerWidth: 800, innerHeight: 600, matchMedia: () => ({ matches: false }) };
  globalThis.document = {
    documentElement: {
      style: {
        setProperty: (key, value) => styles.set(key, value),
        removeProperty: (key) => styles.delete(key),
      },
      classList: { add: (key) => classes.add(key), remove: (key) => classes.delete(key) },
    },
    startViewTransition(update) {
      update();
      const { promise, resolve } = Promise.withResolvers();
      transitions.push(resolve);
      return { ready: Promise.resolve(), finished: promise };
    },
  };
});

afterEach(() => {
  delete globalThis.window;
  delete globalThis.document;
});

test('从点击位置展开到最远角，结束后清除样式', async () => {
  let updates = 0;
  transitionTheme({ detail: 1, clientX: 0, clientY: 600 }, () => updates++);
  assert.equal(updates, 1);
  assert.equal(styles.get('--theme-origin'), '0px 600px');
  assert.equal(styles.get('--theme-radius'), '1000px');
  transitions[0]();
  await Promise.resolve();
  assert.equal(styles.size, 0);
  assert.equal(classes.size, 0);
});

test('键盘切换取控件或视口中心，连点时保留最新动画', async () => {
  const currentTarget = { getBoundingClientRect: () => ({ left: 60, top: 10, width: 40, height: 20 }) };
  transitionTheme({ currentTarget, detail: 0 }, () => {});
  assert.equal(styles.get('--theme-origin'), '80px 20px');
  transitionTheme(undefined, () => {});
  transitions[0]();
  await Promise.resolve();
  assert.ok(classes.has('theme-reveal'));
  assert.equal(styles.get('--theme-origin'), '400px 300px');
  transitions[1]();
  await Promise.resolve();
  assert.equal(classes.size, 0);
});

test('减少动态效果、隐藏窗口或不支持动画时直接切换', () => {
  let updates = 0;
  const update = () => updates++;
  window.matchMedia = () => ({ matches: true });
  transitionTheme(null, update);
  window.matchMedia = () => ({ matches: false });
  document.hidden = true;
  transitionTheme(null, update);
  document.hidden = false;
  delete document.startViewTransition;
  transitionTheme(null, update);
  assert.equal(updates, 3);
  assert.equal(transitions.length, 0);
  assert.equal(classes.size, 0);
});
