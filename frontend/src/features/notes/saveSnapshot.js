/** 保存回包只确认与当前编辑内容完全一致的快照。 */
export function isSameNoteSnapshot(current, saved) {
  return Boolean(current && saved
    && current.title === saved.title
    && current.body === saved.body
    && current.tags === saved.tags
    && (current.folder || '') === (saved.folder || ''));
}
