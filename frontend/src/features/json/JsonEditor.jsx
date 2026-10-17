/* JSON 工作台的满幅 CodeMirror 编辑器。
 * 与 components/JsonCodeEditor.jsx（自动化 HTTP 节点的固定高度版）职责不同：
 * 这里要吃掉剩余高度、按宽松模式关掉会误报的 lint，并把 EditorView 交给
 * 页面做「错误跳转」。
 */
import React, { useMemo } from 'react';
import CodeMirror from '@uiw/react-codemirror';
import { json, jsonParseLinter } from '@codemirror/lang-json';
import { linter } from '@codemirror/lint';

export default function JsonEditor({
  value, onChange, dark, lenient = false, readOnly = false,
  placeholder = '', onReady,
}) {
  const extensions = useMemo(() => {
    const list = [json()];
    if (!lenient) list.push(linter(jsonParseLinter()));
    return list;
  }, [lenient]);

  return (
    <CodeMirror
      className="json-cm"
      value={value}
      height="100%"
      theme={dark ? 'dark' : 'light'}
      extensions={extensions}
      readOnly={readOnly}
      placeholder={placeholder}
      onCreateEditor={(view) => onReady?.(view)}
      basicSetup={{
        lineNumbers: true,
        foldGutter: true,
        bracketMatching: true,
        closeBrackets: true,
        autocompletion: false,
        highlightActiveLine: false,
        highlightActiveLineGutter: false,
        indentOnInput: true,
      }}
      onChange={(next) => onChange?.(next ?? '')}
    />
  );
}
