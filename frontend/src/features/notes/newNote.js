/** 标题或正文有内容才创建笔记；分组等元信息不代表笔记内容。 */
export function hasNewNoteContent(note) {
  return Boolean(note?.title?.trim() || note?.body?.trim());
}
