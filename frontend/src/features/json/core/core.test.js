import test from 'node:test';
import assert from 'node:assert/strict';
import {
  parseJsonText, stringifyJson, escapeJsonString, unescapeJsonString, base64Encode, base64Decode,
} from './parse.js';
import {
  parsePath, pathFromSegments, getAtPath, setAtPath, removeAtPath, pointerToPath,
} from './path.js';
import { queryJsonPath } from './jsonpath.js';
import {
  toYaml, toDelimited, toTypeScript, toJsonSchema, toJsonl,
} from './convert.js';
import { diffJson } from './diff.js';

test('parse: valid document stats and paths', () => {
  const got = parseJsonText('{"a":[1,2],"b":true}', { jsonl: false });
  assert.equal(got.ok, true);
  assert.deepEqual(got.data, { a: [1, 2], b: true });
  assert.equal(got.stats.objects, 1);
  assert.equal(got.stats.arrays, 1);
  assert.equal(got.stats.numbers, 2);
  assert.equal(got.stats.booleans, 1);
  assert.equal(got.stats.maxDepth, 2);
});

test('parse: duplicate key is reported with full path', () => {
  const got = parseJsonText('{"a":{"b":1,"b":2}}', { jsonl: false });
  assert.equal(got.ok, true);
  assert.equal(got.duplicates.length, 1);
  assert.equal(got.duplicates[0].path, '$.a.b');
  assert.equal(got.data.a.b, 2);
});

test('parse: unsafe integer is reported and kept as number', () => {
  const got = parseJsonText('{"id":9007199254740993}', { jsonl: false });
  assert.equal(got.ok, true);
  assert.equal(got.bigInts.length, 1);
  assert.equal(got.bigInts[0].path, '$.id');
});

test('parse: error has line and column', () => {
  const got = parseJsonText('{\n  "a": 1,\n  "b": ,\n}', { jsonl: false });
  assert.equal(got.ok, false);
  assert.equal(got.error.line, 3);
  assert.match(got.error.message, /值|字符/);
});

test('parse: trailing comma gives an actionable message', () => {
  const obj = parseJsonText('{"a":1,}', { jsonl: false });
  assert.equal(obj.ok, false);
  assert.match(obj.error.message, /尾逗号/);
  const arr = parseJsonText('[1,]', { jsonl: false });
  assert.equal(arr.ok, false);
  assert.match(arr.error.message, /尾逗号/);
});

test('parse: lenient accepts comments and trailing commas', () => {
  const text = '{\n // hello\n "a": [1,2,],\n /* x */ "b": true,\n}';
  assert.equal(parseJsonText(text, { jsonl: false }).ok, false);
  const got = parseJsonText(text, { jsonl: false, lenient: true });
  assert.equal(got.ok, true);
  assert.deepEqual(got.data, { a: [1, 2], b: true });
});

test('parse: JSONL auto detection and per-line errors', () => {
  const got = parseJsonText('{"a":1}\n{"a":2}\n', { jsonl: 'auto' });
  assert.equal(got.mode, 'jsonl');
  assert.equal(got.ok, true);
  assert.equal(got.data.length, 2);
  assert.equal(got.jsonl.total, 2);
  const bad = parseJsonText('{"a":1}\n{"a":\n', { jsonl: 'auto' });
  assert.equal(bad.mode, 'jsonl');
  assert.equal(bad.ok, false);
  assert.equal(bad.jsonl.invalid, 1);
  assert.equal(bad.jsonl.errors[0].line, 2);
});

test('parse: string escapes and base64 roundtrip', () => {
  const value = { text: '换行\n引号"反斜杠\\' };
  const text = JSON.stringify(value);
  assert.deepEqual(parseJsonText(text, { jsonl: false }).data, value);
  assert.equal(unescapeJsonString(escapeJsonString('中文\n')), '中文\n');
  assert.equal(base64Decode(base64Encode('中文 abc')), '中文 abc');
});

test('path: parse, get, set, remove, pointer', () => {
  assert.deepEqual(parsePath("$.a[0]['b.c']"), ['a', 0, 'b.c']);
  assert.equal(pathFromSegments(['a', 0, 'b.c']), "$.a[0]['b.c']");
  const root = { a: [{ 'b.c': 1 }] };
  assert.equal(getAtPath(root, "$.a[0]['b.c']").value, 1);
  const next = setAtPath(root, "$.a[0]['b.c']", 2);
  assert.equal(next.a[0]['b.c'], 2);
  assert.equal(root.a[0]['b.c'], 1);
  assert.deepEqual(removeAtPath(next, '$.a[0]').a, []);
  assert.equal(pointerToPath('/a/0/b~1c'), "$.a[0]['b/c']");
});

test('jsonpath: wildcard, recursive, slice, filter', () => {
  const data = {
    store: {
      book: [
        { title: 'A', price: 5, tag: 'x' },
        { title: 'B', price: 15, tag: 'y' },
        { title: 'C', price: 8, tag: 'x' },
      ],
    },
  };
  let got = queryJsonPath(data, '$.store.book[*].title');
  assert.deepEqual(got.results.map((x) => x.value), ['A', 'B', 'C']);
  got = queryJsonPath(data, '$..price');
  assert.deepEqual(got.results.map((x) => x.value), [5, 15, 8]);
  got = queryJsonPath(data, '$.store.book[1:3]');
  assert.equal(got.results.length, 2);
  got = queryJsonPath(data, '$.store.book[?(@.price < 10 && @.tag == "x")]');
  assert.deepEqual(got.results.map((x) => x.value.title), ['A', 'C']);
  got = queryJsonPath(data, '$.store.book[?(@.price >= 10)]');
  assert.deepEqual(got.results.map((x) => x.value.title), ['B']);
  got = queryJsonPath(data, 'bad');
  assert.equal(got.ok, false);
});

test('convert: yaml quotes ambiguous scalars', () => {
  const got = toYaml({ yes: 'no', date: '2026-10-18', text: 'a: b', list: [1, 'x'] });
  assert.match(got, /"yes": "no"/);
  assert.match(got, /date: "2026-10-18"/);
  assert.match(got, /text: "a: b"/);
  assert.match(got, /- 1/);
});

test('convert: csv flatten and union columns', () => {
  const got = toDelimited([{ a: 1, b: { c: 2 } }, { a: 3, d: 'x,y' }]);
  assert.deepEqual(got.columns, ['a', 'b.c', 'd']);
  assert.match(got.text, /a,b\.c,d/);
  assert.match(got.text, /"x,y"/);
});

test('convert: typescript interfaces merge array objects', () => {
  const text = toTypeScript([{ id: 1, name: 'a' }, { id: 2 }], { name: 'User' });
  assert.match(text, /export interface UserItem/);
  assert.match(text, /id: number;/);
  assert.match(text, /name\?: string;/);
  assert.match(text, /export type User = UserItem\[\];/);
});

test('convert: json schema draft-07', () => {
  const got = JSON.parse(toJsonSchema({ id: 1, tags: ['a'] }));
  assert.equal(got.$schema, 'http://json-schema.org/draft-07/schema#');
  assert.equal(got.type, 'object');
  assert.deepEqual(got.required, ['id', 'tags']);
  assert.equal(got.properties.tags.items.type, 'string');
});

test('convert: jsonl', () => {
  assert.equal(toJsonl([{ a: 1 }, { a: 2 }]), '{"a":1}\n{"a":2}');
  assert.equal(stringifyJson({ a: 1 }), '{\n  "a": 1\n}');
});

test('diff: objects, primitives and arrays', () => {
  const got = diffJson(
    { a: 1, b: { c: 2 }, list: [1, 2, 3] },
    { a: 1, b: { c: 3 }, list: [1, 3, 4], extra: true },
  );
  assert.equal(got.stats.added, 2);
  assert.equal(got.stats.removed, 1);
  assert.equal(got.stats.changed, 1);
  assert.ok(got.entries.some((e) => e.path === '$.b.c' && e.kind === 'change'));
  assert.ok(got.entries.some((e) => e.path === '$.extra' && e.kind === 'add'));
});

test('diff: arrays of objects align by id', () => {
  const got = diffJson(
    [{ id: 1, name: 'a' }, { id: 2, name: 'b' }],
    [{ id: 2, name: 'b' }, { id: 1, name: 'a' }],
  );
  assert.equal(got.stats.changed, 0);
  assert.equal(got.stats.reordered, 1);
});
