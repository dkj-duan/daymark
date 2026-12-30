import test from 'node:test';
import assert from 'node:assert/strict';
import { suggestInboxActions } from './inboxSuggest.js';

test('suggestInboxActions detects error stacks, URLs, todos and countdowns', () => {
  const errItem = {
    title: '线上报错',
    body: 'Traceback (most recent call last): Connection refused at https://api.demo.com/health',
  };
  const acts = suggestInboxActions(errItem);
  const ids = acts.map((a) => a.id);
  assert.ok(ids.includes('troubleshoot_note'));
  assert.ok(ids.includes('ask_ai'));
  assert.ok(ids.includes('add_monitor'));

  const todoItem = { title: '周五前记得跟进上线发布日截止检查', body: '' };
  const todoIds = suggestInboxActions(todoItem).map((a) => a.id);
  assert.ok(todoIds.includes('to_todo'));
  assert.ok(todoIds.includes('to_countdown'));
});
