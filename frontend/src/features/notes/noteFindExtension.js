import { Extension } from '@tiptap/core';
import { Plugin, PluginKey } from '@tiptap/pm/state';
import { Decoration, DecorationSet } from '@tiptap/pm/view';
import { findNoteMatches } from './findInNote.js';

const findKey = new PluginKey('noteFind');
const initial = { query: '', index: 0, matches: [], decorations: DecorationSet.empty };

export const noteFindState = (editor) => findKey.getState(editor.state);

export function showNoteMatch(editor, change, jump = true) {
  editor.view.dispatch(editor.state.tr.setMeta(findKey, change).setMeta('addToHistory', false));
  if (jump) editor.view.dom.querySelector('.ntt-find-active')?.scrollIntoView({ block: 'nearest' });
}

export const NoteFindExtension = Extension.create({
  name: 'noteFind',
  addProseMirrorPlugins() {
    return [new Plugin({
      key: findKey,
      state: {
        init: () => initial,
        apply(tr, old) {
          const change = tr.getMeta(findKey);
          const query = change?.query ?? old.query;
          if (!query) return initial;
          if (!change && !tr.docChanged) return old;
          const matches = tr.docChanged || query !== old.query ? findNoteMatches(tr.doc, query) : old.matches;
          const wanted = change?.index ?? (query === old.query ? old.index : 0);
          const index = matches.length ? (wanted % matches.length + matches.length) % matches.length : 0;
          const decorations = DecorationSet.create(tr.doc, matches.map(({ from, to }, i) =>
            Decoration.inline(from, to, { class: i === index ? 'ntt-find-hit ntt-find-active' : 'ntt-find-hit' })));
          return { query, matches, index, decorations };
        },
      },
      props: { decorations: (state) => findKey.getState(state).decorations },
    })];
  },
});
