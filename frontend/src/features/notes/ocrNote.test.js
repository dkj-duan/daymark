import test from 'node:test';
import assert from 'node:assert/strict';
import { ocrNotePayload } from './ocrNote.js';

test('携带截图和编辑后的完整 OCR 文字', () => {
  const body = '\n  第一行  \n第二行\n';
  assert.deepEqual(ocrNotePayload('data:image/png;base64,YWJj', body), { image: 'YWJj', text: body });
});
