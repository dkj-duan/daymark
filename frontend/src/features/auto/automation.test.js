import test from 'node:test';
import assert from 'node:assert/strict';
import { changes, dueLabel, filteredTasks, nextDue, scheduleHint, templates, templateTask } from './automation.js';

test('新建模板默认手动执行，含多个零模型本地与多域模板', () => {
  const tasks = templates.map(templateTask);
  assert.ok(tasks.length >= 8);
  assert.ok(tasks.every(t => !t.enabled && Array.isArray(t.graph.nodes) && t.graph.nodes.length >= 1));
  assert.ok(tasks.filter(t => !t.graph.nodes.some(n => n.type === 'ai_generate')).length >= 3);
  assert.deepEqual(filteredTasks(tasks, '小结 今日记录', 'paused', 'name').map(t => t.name), ['下班小结']);
  assert.equal(filteredTasks(tasks, '', 'enabled', 'last').length, 0);
  assert.match(dueLabel({ enabled: true, schedule: { kind: 'cron', expr: '0 9 * * 1-5' } }), /Cron/);
  assert.match(dueLabel({ enabled: true, schedule: { kind: 'webhook', has_token: true } }), /Webhook/);
});

test('周五已执行后跳过周末，间隔以创建或运行时间为准', () => {
  const fri = new Date(2026, 11, 18, 9).getTime();
  const task = { enabled: true, created_at: fri - 3600000, schedule: { kind: 'weekdays', time: '09:00' } };
  assert.equal(nextDue(task, fri + 1), fri);
  assert.equal(nextDue({ ...task, last_run: fri }, fri + 1), new Date(2026, 11, 21, 9).getTime());
  assert.equal(nextDue({ ...task, enabled: false }, fri), null);
  assert.equal(nextDue({ ...task, schedule: { kind: 'chain' } }, fri), null);
  const interval = { ...task, schedule: { kind: 'interval', hours: 2 } };
  assert.equal(nextDue(interval, fri), fri + 3600000);
  assert.equal(nextDue({ ...interval, last_run: fri }, fri), fri + 7200000);
});

test('识别自然语言中的明确时间，拒绝无效或否定的时间', () => {
  assert.deepEqual(scheduleHint('每周五下午 5 点半整理工作'), { kind: 'weekly', day: 4, time: '17:30' });
  assert.deepEqual(scheduleHint('每星期天下午两点'), { kind: 'weekly', day: 6, time: '14:00' });
  assert.deepEqual(scheduleHint('周一至周五 9:05'), { kind: 'weekdays', time: '09:05' });
  assert.deepEqual(scheduleHint('每日二十一点'), { kind: 'daily', time: '21:00' });
  assert.deepEqual(scheduleHint('每隔 2 小时'), { kind: 'interval', hours: 2 });
  for (const text of ['每天9点60分', '每天24:30', '不要每天9点', '仅手动', '每隔73小时', '每周五']) {
    assert.equal(scheduleHint(text), null, text);
  }
});

test('审核显示分支变化及删除，忽略布局变化', () => {
  const nodes = ['a', 'b', 'c'].map(id => ({ id, params: {} }));
  const before = { nodes, edges: [{ from: 'a', to: 'b', branch: 'yes' }] };
  const after = { nodes: [{ ...nodes[0], x: 310 }, nodes[1]], edges: [{ from: 'a', to: 'b', branch: 'no' }] };
  assert.deepEqual(changes(before, after).map(r => r.label), ['保留', '修改', '删除']);
});
