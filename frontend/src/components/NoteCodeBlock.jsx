/* 笔记代码块：lowlight 语法着色 + Mermaid 代码块预览。
   内容区保持可编辑（NodeViewContent），语言选择器和图表面板放在 contentDOM
   之外；Mermaid 只在真遇到 mermaid 代码块时动态加载，避免拖慢普通笔记。 */
import React, { useEffect, useMemo, useRef, useState } from 'react';
import { NodeViewContent, NodeViewWrapper, ReactNodeViewRenderer } from '@tiptap/react';
import CodeBlockLowlight from '@tiptap/extension-code-block-lowlight';
import { common, createLowlight } from 'lowlight';

export const lowlight = createLowlight(common);

const LANGUAGES = [
  ['', '自动检测'],
  ['bash', 'Bash'],
  ['c', 'C'],
  ['cpp', 'C++'],
  ['csharp', 'C#'],
  ['css', 'CSS'],
  ['diff', 'Diff'],
  ['go', 'Go'],
  ['java', 'Java'],
  ['javascript', 'JavaScript'],
  ['json', 'JSON'],
  ['kotlin', 'Kotlin'],
  ['markdown', 'Markdown'],
  ['php', 'PHP'],
  ['powershell', 'PowerShell'],
  ['python', 'Python'],
  ['ruby', 'Ruby'],
  ['rust', 'Rust'],
  ['sql', 'SQL'],
  ['swift', 'Swift'],
  ['typescript', 'TypeScript'],
  ['xml', 'HTML/XML'],
  ['yaml', 'YAML'],
  ['mermaid', 'Mermaid 流程图'],
];

let mermaidSeq = 0;
let mermaidLoader = null;

function loadMermaid() {
  if (!mermaidLoader) {
    mermaidLoader = import('mermaid').then((m) => m.default || m);
  }
  return mermaidLoader;
}

function docTheme() {
  return typeof document !== 'undefined'
    && document.documentElement.dataset.theme === 'dark' ? 'dark' : 'default';
}

function useDocTheme() {
  const [mode, setMode] = useState(docTheme);
  useEffect(() => {
    const obs = new MutationObserver(() => setMode(docTheme()));
    obs.observe(document.documentElement, {
      attributes: true, attributeFilter: ['data-theme'],
    });
    return () => obs.disconnect();
  }, []);
  return mode;
}

function MermaidDiagram({ code }) {
  const hostRef = useRef(null);
  const theme = useDocTheme();
  const [state, setState] = useState({ loading: true, error: '' });

  useEffect(() => {
    const text = String(code || '').trim();
    let alive = true;
    if (!text) {
      if (hostRef.current) hostRef.current.innerHTML = '';
      setState({ loading: false, error: '' });
      return undefined;
    }
    const timer = window.setTimeout(async () => {
      setState({ loading: true, error: '' });
      try {
        const mermaid = await loadMermaid();
        mermaid.initialize({
          startOnLoad: false,
          securityLevel: 'strict',
          theme,
          fontFamily: '"Microsoft YaHei", system-ui, sans-serif',
          flowchart: { useMaxWidth: true },
        });
        const { svg } = await mermaid.render(`ntt-mermaid-${++mermaidSeq}`, text);
        if (!alive) return;
        if (hostRef.current) hostRef.current.innerHTML = svg;
        setState({ loading: false, error: '' });
      } catch (e) {
        if (!alive) return;
        if (hostRef.current) hostRef.current.innerHTML = '';
        const msg = String((e && e.message) || e || '语法错误').split('\n')[0];
        setState({ loading: false, error: msg.slice(0, 300) });
      }
    }, 260);
    return () => { alive = false; window.clearTimeout(timer); };
  }, [code, theme]);

  return (
    <div className="ntt-mermaid" contentEditable={false}>
      <div className="ntt-mermaid-head">流程图预览</div>
      {state.loading && <div className="ntt-mermaid-loading">渲染中…</div>}
      {state.error && <div className="ntt-mermaid-error">Mermaid 语法错误：{state.error}</div>}
      <div ref={hostRef} className="ntt-mermaid-canvas" aria-label="Mermaid 流程图" />
    </div>
  );
}

export function NoteCodeBlockView({ node, updateAttributes, editor }) {
  const lang = String(node.attrs.language || '').toLowerCase();
  const isMermaid = lang === 'mermaid';
  const languages = useMemo(() => {
    if (!lang || LANGUAGES.some(([value]) => value === lang)) return LANGUAGES;
    return [[lang, lang], ...LANGUAGES];
  }, [lang]);

  return (
    <NodeViewWrapper className={`ntt-codeblock${isMermaid ? ' is-mermaid' : ''}`}>
      <div className="ntt-codeblock-head" contentEditable={false}>
        <span className="ntt-codeblock-label">{isMermaid ? 'Mermaid' : '代码'}</span>
        {editor.isEditable ? (
          <select
            className="ntt-codeblock-lang"
            value={lang}
            title="代码语言"
            onChange={(e) => updateAttributes({ language: e.target.value || null })}
          >
            {languages.map(([value, label]) => (
              <option key={value || 'auto'} value={value}>{label}</option>
            ))}
          </select>
        ) : <span className="ntt-codeblock-lang-text">{lang || '自动检测'}</span>}
      </div>
      <pre className="ntt-codeblock-pre" spellCheck={false}>
        <NodeViewContent as="code" className={`hljs${lang ? ` language-${lang}` : ''}`} />
      </pre>
      {isMermaid && <MermaidDiagram code={node.textContent} />}
    </NodeViewWrapper>
  );
}

export const NoteCodeBlock = CodeBlockLowlight.extend({
  addNodeView() {
    return ReactNodeViewRenderer(NoteCodeBlockView);
  },
});
