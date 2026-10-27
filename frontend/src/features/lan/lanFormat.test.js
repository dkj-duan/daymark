/* 局域网传输页的纯函数测试：node --test src/features/lan/lanFormat.test.js */
import test from 'node:test';
import assert from 'node:assert/strict';
import { parsePairText, fmtSize, fileTone, fmtAgo } from './lanFormat.js';

test('parsePairText 拆出对方复制的整段文本', () => {
  const got = parsePairText('192.168.1.20:53165\n配对码 339934');
  assert.equal(got.ip, '192.168.1.20');
  assert.equal(got.port, '53165');
  assert.equal(got.code, '339934');
});

test('parsePairText 没有端口时端口留空（不瞎猜）', () => {
  const got = parsePairText('192.168.1.20');
  assert.equal(got.ip, '192.168.1.20');
  assert.equal(got.port, '');
  assert.equal(got.code, '');
});

test('parsePairText 没有配对码时代码留空', () => {
  const got = parsePairText('10.0.0.8:40000');
  assert.equal(got.ip, '10.0.0.8');
  assert.equal(got.port, '40000');
  assert.equal(got.code, '');
});

test('parsePairText 认得带设备名的整段', () => {
  const got = parsePairText('日迹 · 局域网传输\n192.168.1.20:53165\n配对码 123456');
  assert.equal(got.ip, '192.168.1.20');
  assert.equal(got.port, '53165');
  assert.equal(got.code, '123456');
});

test('fmtSize 按量级切换单位', () => {
  assert.equal(fmtSize(512), '512 B');
  assert.equal(fmtSize(2048), '2.0 KB');
  assert.equal(fmtSize(5 * 1024 * 1024), '5.0 MB');
});

test('fileTone 认常见扩展名', () => {
  assert.equal(fileTone('a.PNG'), 'image');
  assert.equal(fileTone('b.mp4'), 'video');
  assert.equal(fileTone('c.zip'), 'archive');
  assert.equal(fileTone('d.unknown'), 'other');
});

test('fmtAgo 近的报相对、远的报绝对', () => {
  const now = Date.now();
  assert.equal(fmtAgo(now - 30 * 1000), '刚刚');
  assert.equal(fmtAgo(now - 5 * 60000), '5 分钟前');
  assert.equal(fmtAgo(now - 3 * 3600000), '3 小时前');
  assert.equal(fmtAgo(now - 2 * 86400000), '2 天前');
  assert.equal(fmtAgo(0), '');
});
