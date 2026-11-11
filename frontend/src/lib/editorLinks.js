/** 编辑器链接点击分发：内部笔记保留 Ctrl 点击，网页链接交给宿主打开。 */
export function handleEditorLinkClick(event, openNote, openExternal) {
  const link = event.target.closest?.('a');
  const href = link?.getAttribute('href') || '';
  const internal = href.match(/^#\/notes\/([\w-]{8,64})$/);
  if (internal && (event.ctrlKey || event.metaKey) && openNote) {
    event.preventDefault();
    openNote(internal[1]);
    return true;
  }
  if (!/^https?:[/]{2}/i.test(href)) return false;
  if (window.getSelection && !window.getSelection()?.isCollapsed) return false;
  event.preventDefault();
  openExternal(href);
  return true;
}
