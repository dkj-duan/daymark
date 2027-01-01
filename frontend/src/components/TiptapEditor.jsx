/* 笔记编辑器（TipTap）：Markdown 进出（tiptap-markdown 接管 setContent/insertContentAt，
   AI 结果可按 Markdown 字符串原子插入/替换任意位置），工具栏/图片粘贴拖放/
   预览只读态/全屏内置。ProseMirror 有真文档模型，程序化编辑不再走 DOM 旁路。 */
import React, { useEffect, useReducer, useRef, useState } from 'react';
import { useEditor, EditorContent } from '@tiptap/react';
import { getMarkAttributes, Mark } from '@tiptap/core';
import { DOMParser as PMDOMParser } from '@tiptap/pm/model';
import StarterKit from '@tiptap/starter-kit';
import Link from '@tiptap/extension-link';
import Image from '@tiptap/extension-image';
import TaskList from '@tiptap/extension-task-list';
import TaskItem from '@tiptap/extension-task-item';
import Table from '@tiptap/extension-table';
import TableRow from '@tiptap/extension-table-row';
import TableHeader from '@tiptap/extension-table-header';
import TableCell from '@tiptap/extension-table-cell';
import Placeholder from '@tiptap/extension-placeholder';
import { Markdown } from 'tiptap-markdown';
import { NoteCodeBlock, lowlight } from './NoteCodeBlock.jsx';
import { EditorButton as Btn, EditorFormatButtons } from './EditorFormatButtons.jsx';
import { looksLikeMarkdown } from '../lib/markdownPaste.js';
import { handleEditorLinkClick } from '../lib/editorLinks.js';
import NoteFindBar from '../features/notes/NoteFindBar.jsx';
import NoteSlashMenu from '../features/notes/NoteSlashMenu.jsx';
import NoteWikiLinkMenu from '../features/notes/NoteWikiLinkMenu.jsx';
import NoteLinkHoverCard from '../features/notes/NoteLinkHoverCard.jsx';
import { hasNoteTextSelection, NoteLinkDialog, NoteSelectionTools } from '../features/notes/NoteSelectionTools.jsx';
import { NoteFindExtension, noteFindState, showNoteMatch } from '../features/notes/noteFindExtension.js';
import { applyNoteBlock } from '../features/notes/noteBlockCommands.js';
import { message } from 'antd';
import {
  UndoOutlined, RedoOutlined,
  MenuOutlined, OrderedListOutlined, CheckSquareOutlined, BlockOutlined,
  CodeSandboxOutlined, TableOutlined, PictureOutlined,
  ExpandOutlined, CompressOutlined, DownOutlined, SearchOutlined,
} from '@ant-design/icons';

/* AI 修复预览标记（Git 式内联 diff）：fixDel=原文待删（红），fixIns=改写（绿） */
const FixDelMark = Mark.create({
  name: 'fixDel',
  inclusive: false,
  parseHTML() { return [{ tag: 'del[data-fix]' }]; },
  renderHTML({ HTMLAttributes }) {
    return ['del', { ...HTMLAttributes, 'data-fix': '1' }, 0];
  },
});
const FixInsMark = Mark.create({
  name: 'fixIns',
  inclusive: false,
  parseHTML() { return [{ tag: 'ins[data-fix]' }]; },
  renderHTML({ HTMLAttributes }) {
    return ['ins', { ...HTMLAttributes, 'data-fix': '1' }, 0];
  },
});

export default function TiptapEditor({
  value, editable = true, placeholder = '', onReady, onChange, onImages,
  onSpaceSummon, onContextMenuRelay, onAiToggle, onPickImages, onSaveShortcut,
  onOpenNote, currentNoteUid = '', noteTools = false,
  toolbar = true,
}) {
  const [, force] = useReducer((x) => x + 1, 0);
  const [full, setFull] = useState(false);
  const [formatOpen, setFormatOpen] = useState(false);
  const [linkRequest, setLinkRequest] = useState(null);
  const [tableOpen, setTableOpen] = useState(false);
  const [findOpen, setFindOpen] = useState(false);
  const [findRequest, focusFind] = useReducer((value) => value + 1, 0);
  const slashKeys = useRef(null);
  const wikiKeys = useRef(null);
  const skipUpdateRef = useRef(false);   // setMarkdown 回灌时不再外发 onChange
  const lastMdRef = useRef(value || ''); // 最近一次进/出编辑器的 markdown，免全篇序列化比对
  const placeholderRef = useRef(placeholder);   // 占位文案走 ref：扩展数组保持稳定不重建
  const openNoteRef = useRef(onOpenNote);
  openNoteRef.current = onOpenNote;
  placeholderRef.current = placeholder;
  const openNoteLink = (state) => {
    const { href = '' } = getMarkAttributes(state, 'link');
    setLinkRequest({ href, canRemove: Boolean(href) });
  };

  const editor = useEditor({
    extensions: [
      StarterKit.configure({ heading: { levels: [1, 2, 3] }, codeBlock: false }),
      NoteCodeBlock.configure({ lowlight }),
      Link.configure({ openOnClick: false, autolink: true }),
      Image.configure({ inline: false }),
      TaskList,
      TaskItem.configure({ nested: true }),
      Table.configure({ resizable: false }),
      TableRow, TableHeader, TableCell,
      Placeholder.configure({ placeholder: () => placeholderRef.current || '' }),
      FixDelMark, FixInsMark,
      Markdown.configure({ html: true, linkify: true, breaks: false }),
      ...(noteTools ? [NoteFindExtension] : []),
    ],
    content: value || '',
    editable,
    editorProps: {
      attributes: { class: 'ntt-prose' },
      handleDOMEvents: {
        click: (view, event) => handleEditorLinkClick(event, openNoteRef.current, (url) => {
          const bridge = window.pywebview?.api?.open_external_url;
          if (!bridge) {
            window.open(url, '_blank', 'noopener,noreferrer');
            // noopener 可让浏览器返回 null，即使新标签已经打开，不能据此报失败。
            return;
          }
          bridge(url).then((result) => {
            if (!result?.ok) message.error(result?.error || '无法打开网页链接');
          }).catch((error) => message.error(`打开网页失败：${error.message || error}`));
        }),
        // ProseMirror 没有 handleContextMenu prop（写了会被静默忽略），
        // 右键拦截必须走通用的 handleDOMEvents
        contextmenu: (view, event) => {
          if (!view.editable) return false;
          if (view.state.selection.empty) return false;   // 无选区 → 原生右键
          if (!onContextMenuRelay) return false;
          event.preventDefault();
          onContextMenuRelay(event);
          return true;                    // 已处理，PM 不再插手
        },
      },
      handleKeyDown: (view, event) => {
        if (view.editable && !event.isComposing && event.keyCode !== 229
          && !event.ctrlKey && !event.metaKey && !event.altKey
          && (wikiKeys.current?.(event) || slashKeys.current?.(event))) return true;
        if (noteTools && view.editable && (event.ctrlKey || event.metaKey)
          && !event.altKey && !event.shiftKey && !event.isComposing
          && event.key.toLowerCase() === 'k' && hasNoteTextSelection(view.state)) {
          event.preventDefault();
          // 未选中文字时，此快捷键仍由全局命令面板处理。
          event.stopPropagation();
          openNoteLink(view.state);
          return true;
        }
        // Ctrl+S / Cmd+S：交给宿主页面保存（周报/日志页有自己的保存管道）
        if ((event.ctrlKey || event.metaKey) && !event.altKey && !event.shiftKey
            && event.key.toLowerCase() === 's') {
          if (onSaveShortcut) {
            event.preventDefault();
            onSaveShortcut();
            return true;
          }
        }
        // 编辑态判断必须用 view.editable（实时）——闭包里的 editable 是
        // 创建时的首帧值（预览态 false），会导致编辑态下召唤入口全部失灵
        if (event.key !== ' ' || !view.editable) return false;
        if (event.isComposing || event.keyCode === 229) return false;   // 输入法选字
        if (event.ctrlKey || event.metaKey || event.altKey || event.shiftKey) return false;
        const block = view.state.selection.$from.parent;   // 当前文本块
        if (!block.isTextblock) return false;
        if (/\S/.test(block.textContent || '')) return false;   // 有内容 → 普通空格
        if (!onSpaceSummon) return false;
        onSpaceSummon();
        return true;                    // 吞掉空格（不进文档）
      },
      handlePaste: (view, event) => {
        const data = event.clipboardData;
        const files = [...(data?.files || [])];
        if (!files.length && data) {
          const text = data.getData('text/plain') || '';
          const html = data.getData('text/html') || '';
          // 富 HTML 里已有结构（标题/列表/代码…）就交给 ProseMirror 原生粘贴；
          // 纯文本或只有包装层的 HTML 才按 Markdown 识别。代码块内永远原样粘贴。
          const richHtml = /<(h[1-6]|ul|ol|li|pre|code|table|blockquote|img|strong|em|a|hr)\b/i.test(html);
          const inCode = view.state.selection.$from.parent.type.name === 'codeBlock';
          if (!inCode && !richHtml && text && editor?.storage.markdown
              && looksLikeMarkdown(text)) {
            let parsed = '';
            try {
              parsed = editor.storage.markdown.parser.parse(text);
            } catch {
              return false;               // 解析失败回落原生纯文本粘贴
            }
            event.preventDefault();
            try {
              const dom = new window.DOMParser().parseFromString(
                `<body>${parsed}</body>`, 'text/html');
              const slice = PMDOMParser.fromSchema(view.state.schema).parseSlice(
                dom.body, {
                  preserveWhitespace: true,
                  context: view.state.selection.$from,
                });
              view.dispatch(view.state.tr.replaceSelection(slice).scrollIntoView());
            } catch {
              // 解析成功但插入失败（如表格单元格等特殊位置）：宁可退回纯文本
              view.dispatch(view.state.tr.insertText(text));
            }
            return true;
          }
        }
        if (!files.length) return false;
        if (!onImages) return true;     // 无上传通道：拦下图片粘贴，防 base64 撑爆正文
        event.preventDefault();
        onImages(files, view.state.selection.from);
        return true;
      },
      handleDrop: (view, event) => {
        const files = [...(event.dataTransfer?.files || [])];
        if (!files.length) return false;
        if (!onImages) return true;     // 同上
        event.preventDefault();
        const coords = view.posAtCoords({ left: event.clientX, top: event.clientY });
        onImages(files, coords ? coords.pos : view.state.selection.from);
        return true;
      },
    },
    onUpdate: ({ editor: ed }) => {
      if (skipUpdateRef.current) return;
      const md = ed.storage.markdown.getMarkdown();
      lastMdRef.current = md;
      onChange?.(md);
    },
    onCreate: ({ editor: ed }) => {
      try { lastMdRef.current = ed.storage.markdown.getMarkdown(); } catch { /* ignore */ }
      onReady?.(ed);
    },
  });

  /* 工具栏活跃态跟随选区/文档变化重渲染 */
  useEffect(() => {
    if (!editor) return undefined;
    editor.on('transaction', force);
    if (noteTools) {
      editor.on('focus', force);
      editor.on('blur', force);
    }
    return () => {
      editor.off('transaction', force);
      if (noteTools) {
        editor.off('focus', force);
        editor.off('blur', force);
      }
    };
  }, [editor, noteTools]);

  useEffect(() => {
    if (!noteTools || !editor) return undefined;
    const onKey = (event) => {
      if (event.defaultPrevented || event.isComposing || event.altKey || editor.view.dom.closest('[inert]')
        || event.target?.closest?.('[aria-modal="true"]')) return;
      if ((event.ctrlKey || event.metaKey) && !event.shiftKey && event.key.toLowerCase() === 'f') {
        event.preventDefault();
        setFindOpen(true);
        focusFind();
      } else if (findOpen && event.key === 'F3') {
        event.preventDefault();
        const { index, matches } = noteFindState(editor);
        if (matches.length) showNoteMatch(editor, { index: index + (event.shiftKey ? -1 : 1) });
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [editor, noteTools, findOpen]);

  /* 预览/编辑切换：同一个实例改 editable，内容不动。
     第二参必须传 false：setEditable 默认 emitUpdate=true，会无条件发 update 事件，
     被 onChange 当成真实编辑 → 挂载即标脏（空正文假保存、假冲突弹窗的源头）。 */
  useEffect(() => { if (editor) editor.setEditable(editable, false); }, [editable, editor]);

  /* 外部换 markdown（换笔记 / AI 撤销等）：全量重解析；自己产出的内容跳过 */
  useEffect(() => {
    if (!editor || value == null || value === lastMdRef.current) return;
    skipUpdateRef.current = true;
    editor.commands.setContent(value);
    skipUpdateRef.current = false;
    lastMdRef.current = value;
  }, [value, editor]);

  /* 表格菜单开着时点到外面就收起 */
  useEffect(() => {
    if (!tableOpen) return undefined;
    const close = (e) => {
      if (!e.target.closest?.('.ntt-table-wrap')) setTableOpen(false);
    };
    window.addEventListener('mousedown', close, true);
    return () => window.removeEventListener('mousedown', close, true);
  }, [tableOpen]);

  if (!editor) return <div className="ntt-root" />;

  const chain = () => editor.chain().focus();
  const block = (id) => applyNoteBlock(chain(), id);
  const closeFind = () => {
    showNoteMatch(editor, { query: '' }, false);
    setFindOpen(false);
    editor.commands.focus(undefined, { scrollIntoView: false });
  };

  const editLink = () => {
    if (noteTools) { openNoteLink(editor.state); return; }
    if (editor.isActive('link')) { chain().unsetLink().run(); return; }
    const url = window.prompt('链接地址（留空取消）');
    if (!url) return;
    chain().extendMarkRange('link').setLink({ href: url }).run();
  };

  const applyLink = () => {
    const href = linkRequest?.href.trim();
    if (!href) return;
    if (!chain().extendMarkRange('link').setLink({ href }).run()) {
      message.error('请输入有效的链接地址');
      return;
    }
    setLinkRequest(null);
  };
  const closeLink = () => {
    setLinkRequest(null);
    editor.commands.focus(undefined, { scrollIntoView: false });
  };
  const aiButton = onAiToggle && (
    <Btn title="AI 写作（续写 / 总结 / 摘要 / 解释 / 翻译）" onClick={() => onAiToggle()}>
      <svg className="ntt-ai-spark" viewBox="0 0 24 24" width="15" height="15" fill="currentColor" aria-hidden="true">
        <path d="M12 2.5l2.3 6.4 6.2 2.6-6.2 2.6L12 20.5l-2.3-6.4-6.2-2.6 6.2-2.6L12 2.5z" />
      </svg>
    </Btn>
  );
  const fullButton = (
    <Btn title={full ? '退出全屏' : '全屏'} on={full} onClick={() => setFull((v) => !v)}>
      {full ? <CompressOutlined /> : <ExpandOutlined />}
    </Btn>
  );

  return (
    <div className={`ntt-root${noteTools ? ' ntt-notes' : ''}${full ? ' ntt-full' : ''}`}>
      {((editable && toolbar) || findOpen) && <div className="ntt-controls">
        {editable && toolbar && noteTools && (
          <div className="ntt-compact-tools">
            <Btn title={formatOpen ? '收起格式工具' : '展开格式工具'} on={formatOpen} expanded={formatOpen}
              onClick={() => { setFormatOpen(!formatOpen); setTableOpen(false); }}>
              格式<DownOutlined className="ntt-format-chevron" />
            </Btn>
            <div className="ntt-tool-group">
              {aiButton}
              <Btn title="篇内查找（Ctrl+F）" on={findOpen} expanded={findOpen}
                onClick={() => { if (findOpen) closeFind(); else { setFindOpen(true); focusFind(); } }}>
                <SearchOutlined />
              </Btn>
              {fullButton}
            </div>
          </div>
        )}
        {editable && toolbar && (!noteTools || formatOpen) && (
          <div className="ntt-toolbar">
            <div className="ntt-tool-group">
              <Btn title="正文" on={!editor.isActive('heading')} onClick={() => chain().setParagraph().run()}>P</Btn>
              {[1, 2, 3].map((l) => (
                <Btn key={l} title={`标题 ${l}`} on={editor.isActive('heading', { level: l })}
                     onClick={() => block(`h${l}`)}>
                  H{l}
                </Btn>
              ))}
            </div>
            <div className="ntt-tool-group">
              <EditorFormatButtons editor={editor} onLink={editLink} />
            </div>
            <div className="ntt-tool-group">
              <Btn title="无序列表" on={editor.isActive('bulletList')} onClick={() => block('bullet')}><MenuOutlined /></Btn>
              <Btn title="有序列表" on={editor.isActive('orderedList')} onClick={() => block('ordered')}><OrderedListOutlined /></Btn>
              <Btn title="任务列表" on={editor.isActive('taskList')} onClick={() => block('todo')}><CheckSquareOutlined /></Btn>
              <Btn title="引用" on={editor.isActive('blockquote')} onClick={() => block('quote')}><BlockOutlined /></Btn>
            </div>
            <div className="ntt-tool-group">
              <Btn title="代码块" on={editor.isActive('codeBlock')} onClick={() => block('code')}><CodeSandboxOutlined /></Btn>
              <span className="ntt-table-wrap">
                <Btn title="表格" on={editor.isActive('table')} onClick={() => setTableOpen((v) => !v)}><TableOutlined /></Btn>
                {tableOpen && (
                  <div className="ntt-table-menu">
                    <button onClick={() => { block('table'); setTableOpen(false); }}>插入 3×3 表格</button>
                    <button onClick={() => { chain().addRowAfter().run(); setTableOpen(false); }}>在下方插入行</button>
                    <button onClick={() => { chain().addColumnAfter().run(); setTableOpen(false); }}>在右侧插入列</button>
                    <button onClick={() => { chain().deleteRow().run(); setTableOpen(false); }}>删除当前行</button>
                    <button onClick={() => { chain().deleteColumn().run(); setTableOpen(false); }}>删除当前列</button>
                    <button className="danger" onClick={() => { chain().deleteTable().run(); setTableOpen(false); }}>删除表格</button>
                  </div>
                )}
              </span>
              {onPickImages && (
                <Btn title="插入图片（也可粘贴 / 拖入）" onClick={() => onPickImages()}>
                  <PictureOutlined />
                </Btn>
              )}
              {!noteTools && aiButton}
            </div>
            <div className="ntt-tool-group">
              <Btn title="撤销" onClick={() => chain().undo().run()}><UndoOutlined /></Btn>
              <Btn title="重做" onClick={() => chain().redo().run()}><RedoOutlined /></Btn>
            </div>
            {!noteTools && <div className="ntt-tool-group ntt-end-tools">{fullButton}</div>}
          </div>
        )}
        {findOpen && <NoteFindBar editor={editor} focusRequest={findRequest} onClose={closeFind} />}
      </div>}
      <EditorContent editor={editor} className="ntt-content" />
      {noteTools && <>
        <NoteSlashMenu editor={editor} keys={slashKeys} onPickImages={onPickImages} />
        <NoteWikiLinkMenu editor={editor} keys={wikiKeys} currentUid={currentNoteUid} />
        <NoteLinkHoverCard editor={editor} onOpenNote={openNoteRef.current} />
        <NoteSelectionTools editor={editor} onLink={editLink} />
        <NoteLinkDialog request={linkRequest} onChange={(href) => setLinkRequest({ ...linkRequest, href })}
          onClose={closeLink} onApply={applyLink}
          onRemove={() => { chain().extendMarkRange('link').unsetLink().run(); setLinkRequest(null); }} />
      </>}
    </div>
  );
}
