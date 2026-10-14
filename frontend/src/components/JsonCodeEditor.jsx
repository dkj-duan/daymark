/* JSON 代码编辑器（HTTP 请求体的 JSON 模式用）——CodeMirror 6 + json 语言
 * + jsonParseLinter 实时标错：输入时语法高亮、坏格式在行内画波浪线，
 * 不用等发送才校验（后端闸门仍在，这里是「所见即所是」的前置）。
 *
 * 体积控制：CodeMirror 系列只被本组件引用，经 React.lazy 按需加载，
 * 不进主包——浏览器兼容 WebView2/Chromium，无降级需求。
 * 主题跟随 html[data-theme]（主窗深浅色切换），由调用方传 dark 布尔。
 */
import CodeMirror from '@uiw/react-codemirror';
import { json, jsonParseLinter } from '@codemirror/lang-json';
import { linter } from '@codemirror/lint';

export default function JsonCodeEditor({ value, onChange, dark }) {
  return (
    <CodeMirror
      value={value}
      height="auto"
      minHeight="120px"
      maxHeight="320px"
      theme={dark ? 'dark' : 'light'}
      extensions={[json(), linter(jsonParseLinter())]}
      basicSetup={{
        lineNumbers: true,
        foldGutter: true,
        highlightActiveLine: false,
        autocompletion: false,
      }}
      onChange={onChange}
    />
  );
}
