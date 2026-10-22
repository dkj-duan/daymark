/* 剪贴板纯文本是否像 Markdown。只认明确的块级/行内标记，避免把普通
   段落里一个星号、一个短横线误判成 Markdown。 */
export function looksLikeMarkdown(text) {
  const s = String(text || '').replace(/\r\n?/g, '\n');
  if (!s.trim()) return false;

  // 块级标记：标题、围栏代码、列表、引用、表格、分隔线、Setext 标题
  if (/^#{1,6}[ \t]+\S/m.test(s)) return true;
  if (/^[ \t]*(```|~~~)/m.test(s)) return true;
  if (/^[ \t]*>[ \t]?\S/m.test(s)) return true;
  if (/^[ \t]*(?:[-*+]|\d+[.)])[ \t]+\S/m.test(s)) return true;
  if (/^[ \t]*([-*_])(?:[ \t]*\1){2,}[ \t]*$/m.test(s)) return true;
  if (/^[^\n]*\|[^\n]*\n[ \t]*\|?[ \t]*:?-{3,}/m.test(s)) return true;
  if (/^[^\n]+\n[ \t]*[=-]{2,}[ \t]*$/m.test(s)) return true;

  // 行内标记：链接/图片、粗体、行内代码。单行 **粗体** 也算有意的 Markdown。
  if (/!?\[[^\]\n]+\]\([^) \n]+(?:\s+"[^"]*")?\)/.test(s)) return true;
  if (/(\*\*|__)[^*_\n]+(\*\*|__)/.test(s)) return true;
  if (/`[^`\n]+`/.test(s)) return true;
  return false;
}
