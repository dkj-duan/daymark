/* 验证 stream() 的插入逻辑（对应 NovelWorkspace.sel().stream）：
   1) tiptap 对「Node 数组」走 nodeFromJSON → 真 Node 会抛错（被它吞掉 → 只写出第一句）
   2) 逐个传单节点 + 插到块边界 → 每块都能落成独立段落 */
import { Schema, Slice, Fragment } from 'prosemirror-model';
import { EditorState, Transaction } from 'prosemirror-state';

const schema = new Schema({
  nodes: {
    doc: { content: 'block+' },
    paragraph: { group: 'block', content: 'inline*' },
    text: { group: 'inline' },
  },
});
const para = (t) => schema.node('paragraph', null, schema.text(t));
let failures = 0;
const check = (name, cond, extra = '') => {
  console.log(`${cond ? 'PASS' : 'FAIL'}  ${name}${extra ? ' — ' + extra : ''}`);
  if (!cond) failures += 1;
};

/* 1) tiptap 数组路径的致命点 */
try {
  schema.nodeFromJSON(para('第二段'));
  check('nodeFromJSON(真 Node) 会抛错（tiptap 数组路径就是这里炸的）', false);
} catch (e) {
  check('nodeFromJSON(真 Node) 会抛错（tiptap 数组路径就是这里炸的）', true,
    e.constructor.name);
}
check('Fragment.fromArray(真 Node) 正常', (() => {
  try { return Fragment.fromArray([para('x')]).childCount === 1; } catch { return false; }
})());

/* 2) 按 stream() 的最终实现跑全流程 */
const paraTexts = ['第一句。', '　　第二段，段首带两个全角空格。', '第三段。', '第四段。'];
let doc = schema.node('doc', null, [schema.node('paragraph')]);   // 空段落（新开章）
let streamPos = 1;

for (const text of paraTexts) {
  const at = Math.min(streamPos, doc.content.size);
  const $at = doc.resolve(at);
  const tr = new Transaction(EditorState.create({ doc }));
  const before = doc.content.size;
  if ($at.parent.type.name === 'paragraph' && $at.parent.content.size === 0) {
    tr.insertText(text, at, at);                              // 首块：填空段落
  } else {
    const pos = $at.depth === 0 ? at : $at.after(1);          // 后续：块边界 + 单节点
    tr.replaceWith(pos, pos, para(text));
  }
  const changed = tr.doc.content.size - before;
  check(`插入「${text.slice(0, 8)}…」生效`, changed > 0, `delta=${changed}`);
  if (changed <= 0) break;
  doc = tr.doc;
  streamPos += changed;
}

const texts = [];
doc.forEach((node) => texts.push(node.textContent));
check('每块都是独立段落', doc.childCount === paraTexts.length,
  `childCount=${doc.childCount}`);
check('段落内容与顺序正确',
  JSON.stringify(texts) === JSON.stringify(paraTexts), JSON.stringify(texts));

console.log(failures ? `\n${failures} 项失败` : '\n全部通过');
process.exit(failures ? 1 : 0);

