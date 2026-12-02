const heading = (level) => (chain) => chain.toggleHeading({ level });
const blocks = [
  ['h1', '一级标题', 'H1', ['标题1', 'heading1'], heading(1)],
  ['h2', '二级标题', 'H2', ['标题2', 'heading2'], heading(2)],
  ['h3', '三级标题', 'H3', ['标题3', 'heading3'], heading(3)],
  ['bullet', '无序列表', '•', ['项目符号', 'ul'], (chain) => chain.toggleBulletList()],
  ['ordered', '有序列表', '1.', ['数字列表', 'ol'], (chain) => chain.toggleOrderedList()],
  ['todo', '任务列表', '☐', ['待办', '清单', 'task'], (chain) => chain.toggleTaskList()],
  ['quote', '引用', '❝', ['blockquote'], (chain) => chain.toggleBlockquote()],
  ['code', '代码块', '</>', ['代码', 'pre'], (chain) => chain.toggleCodeBlock()],
  ['table', '表格', '▦', ['grid'], (chain) => chain.insertTable({ rows: 3, cols: 3, withHeaderRow: true })],
  ['image', '插入图片', '▧', ['图片', '照片', 'photo', 'img'], null],
  ['divider', '分隔线', '—', ['横线', 'hr'], (chain) => chain.setHorizontalRule()],
];
const commands = blocks.map(([id, label, glyph, aliases, apply]) => ({ id, label, glyph, aliases, apply }));

export function matchNoteBlocks(query, { canInsertImages = false } = {}) {
  const needle = query.toLowerCase();
  return commands.filter(({ id, label, aliases }) => (id !== 'image' || canInsertImages)
    && [id, label, ...aliases].some((value) => value.includes(needle)));
}

export function applyNoteBlock(chain, command) {
  return commands.find(({ id }) => id === command).apply(chain).run();
}

function standaloneParagraph(selection) {
  const { $from, empty } = selection;
  return empty && $from.depth === 1 && $from.parent.type.name === 'paragraph' ? $from : null;
}

export function readSlashRange(selection) {
  const $from = standaloneParagraph(selection);
  if (!$from) return null;
  const { parent, parentOffset } = $from;
  if (parentOffset !== parent.content.size) return null;
  const text = parent.textContent;
  if (text.length !== parentOffset) return null;
  const match = /^[/／]([^\s/／]*)$/.exec(text);
  return match ? { from: $from.start(), to: $from.pos, query: match[1] } : null;
}

export function readEmptyNoteRange(selection) {
  const $from = standaloneParagraph(selection);
  if (!$from || $from.parent.content.size) return null;
  return { from: $from.pos, to: $from.pos, query: '' };
}
