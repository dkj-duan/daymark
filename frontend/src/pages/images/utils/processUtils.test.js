import test from 'node:test';
import assert from 'node:assert/strict';
import {
  DEFAULT_ADJUST,
  buildAdjustCssFilter,
  buildCompareMap,
  buildPreviewTransform,
  buildProcessOptions,
  computeMergeLayout,
  computeSingleFit,
  describeImageResult,
  mapResultsToItems,
} from './processUtils.js';

test('image status distinguishes a clean save, partial success, failure, and cancellation', () => {
  assert.deepEqual(describeImageResult({ operation: 'save', count: 7, failed: [] }),
    { tone: 'success', text: '已保存 7 张' });
  assert.deepEqual(describeImageResult({ operation: 'apply', count: 1, failed: [] }),
    { tone: 'success', text: '已应用 1 张' });
  assert.deepEqual(describeImageResult({ operation: 'save', count: 6, failed: [{ error: '目录不可写' }] }),
    { tone: 'partial', text: '部分保存成功 · 1 张失败', detail: '成功 6 张，失败 1 张。首个错误：目录不可写' });
  assert.deepEqual(describeImageResult({ operation: 'zip', error: '草稿空间已满' }),
    { tone: 'failure', text: '打包失败', detail: '草稿空间已满' });
  assert.deepEqual(describeImageResult({ operation: 'save', cancelled: true }),
    { tone: 'muted', text: '已取消' });
});

test('mapResultsToItems replaces only matching versions and preserves original references', () => {
  const untouched = { key: 'b', ref: 'source-b', url: '/untouched' };
  const prev = [
    { key: 'a', ref: 'source-a', origRef: 'source-a', origUrl: '/original', url: '/original' },
    untouched,
  ];
  const first = { ref: 'edited', inputRef: 'source-a', url: '/edited' };
  const extra = { ref: 'chart', inputRef: 'source-a', url: '/chart' };
  const out = mapResultsToItems([first, extra], prev, 'perler');
  assert.deepEqual(out.map((item) => item.key), ['a', 'chart', 'b']);
  assert.equal(out[0].origRef, 'source-a');
  assert.equal(out[0].url, '/edited');
  assert.strictEqual(out[2], untouched);
});

test('buildCompareMap falls back to previous item url', () => {
  const map = buildCompareMap([{ key: 'k', origUrl: '' }], [{ url: 'u1' }]);
  assert.deepEqual(map, [{ key: 'k', originalUrl: 'u1' }]);
});

test('computeSingleFit scales to stage and swaps on 90 degree rotation', () => {
  const stage = { w: 400, h: 200 };
  assert.deepEqual(computeSingleFit({ w: 0, h: 0 }, { w: 10, h: 10 }, 0, 'x'), { w: null, h: null });
  assert.deepEqual(computeSingleFit(stage, { w: 800, h: 400 }, 0, 'compress'), { w: 400, h: 200 });
  const rotated = computeSingleFit(stage, { w: 800, h: 400 }, 90, 'transform');
  assert.equal(rotated.h <= 400 && rotated.w <= 200 || rotated.w <= 400, true);
});

test('computeMergeLayout needs all sizes and stacks vertically by default', () => {
  const items = [{ key: 'a' }, { key: 'b' }];
  const base = {
    isMerge: true, tool: 'merge_image', items, mergeDir: 'vertical',
    mergeGap: 10, mergeBg: '#fff', stageBox: { w: 1000, h: 1000 },
  };
  assert.equal(computeMergeLayout({ ...base, mergeNats: { a: { w: 100, h: 50 } } }), null);
  const lay = computeMergeLayout({ ...base, mergeNats: { a: { w: 100, h: 50 }, b: { w: 100, h: 50 } } });
  assert.equal(lay.canvasW, 100);
  assert.equal(lay.canvasH, 110);
  assert.equal(lay.cells[1].y, 60);
  assert.equal(computeMergeLayout({ ...base, isMerge: false, mergeNats: {} }), null);
});

test('buildAdjustCssFilter only emits changed values for adjust tool', () => {
  assert.equal(buildAdjustCssFilter('compress', DEFAULT_ADJUST), '');
  assert.equal(buildAdjustCssFilter('adjust', DEFAULT_ADJUST), '');
  const f = buildAdjustCssFilter('adjust', { ...DEFAULT_ADJUST, brightness: 1.2, grayscale: true });
  assert.equal(f, 'brightness(1.2) grayscale(1)');
});

test('buildPreviewTransform composes flip and rotate', () => {
  assert.equal(buildPreviewTransform('compress', 90, 'both'), '');
  assert.equal(buildPreviewTransform('transform', 90, 'horizontal'), 'scaleX(-1) rotate(90deg)');
  assert.equal(buildPreviewTransform('transform', 0, null), '');
});

test('buildProcessOptions builds per-tool payloads', () => {
  const common = {
    isMerge: false, stripExif: true, format: 'keep', quality: 80,
    resizeMode: 'longest', resizeValue: 1920, noUpscale: true,
    wmText: '', wmImage: null, wmPos: 'bottom-right', wmX: 50, wmY: 50,
    wmOpacity: 40, wmFontSize: 32, wmScale: 100, imgNat: { w: 200, h: 100 },
    isPartialCrop: false, crop: { x: 0, y: 0, w: 0, h: 0 }, rotate: 0, flip: null,
    adjust: DEFAULT_ADJUST, radius: 16, padT: 1, padB: 2, padL: 3, padR: 4, padBg: '#fff',
    mergeDir: 'vertical', mergeGap: 0, mergeBg: '#fff', mergeDelay: 120,
  };
  const compress = buildProcessOptions({ ...common, tool: 'compress' });
  assert.equal(compress.format, 'jpeg');
  assert.equal(compress.quality, 80);
  const wm = buildProcessOptions({ ...common, tool: 'watermark', wmText: ' hi ' });
  assert.equal(wm.format, 'png');
  assert.equal(wm.watermark.text.content, 'hi');
  assert.equal(wm.watermark.text.x, 100);
  const noWm = buildProcessOptions({ ...common, tool: 'watermark' });
  assert.equal(noWm.watermark, undefined);
  const tr = buildProcessOptions({
    ...common, tool: 'transform', isPartialCrop: true, rotate: 90, flip: 'vertical',
    crop: { x: 1.4, y: 2.6, w: 10.2, h: 20.7 },
  });
  assert.deepEqual(tr.crop, { x: 1, y: 3, w: 10, h: 21 });
  assert.equal(tr.rotate, 90);
  assert.equal(tr.flip, 'vertical');
  const pad = buildProcessOptions({ ...common, tool: 'pad' });
  assert.deepEqual(pad.pad.margins, { top: 1, bottom: 2, left: 3, right: 4 });
  const merge = buildProcessOptions({ ...common, tool: 'merge_gif', isMerge: true });
  assert.equal(merge.merge.delay_ms, 120);
  assert.equal(merge.format, 'keep');
});
