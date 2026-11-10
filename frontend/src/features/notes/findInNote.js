/** 从编辑器文档的文本节点定位首个搜索词；返回 ProseMirror 位置。 */
export function findInNote(doc, query) {
  const token = String(query || '').trim().split(/\s+/)[0]?.toLowerCase();
  if (!token) return null;
  let match = null;
  doc.descendants((node, pos) => {
    if (match || !node.isText) return;
    const index = node.text.toLowerCase().indexOf(token);
    if (index >= 0) match = { from: pos + index, to: pos + index + token.length };
  });
  return match;
}
