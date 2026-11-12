import { useEffect, useState } from 'react';

/**
 * 按文件名匹配 CodeMirror 语言扩展（按需 load，不进主包）。
 * 匹配不到（纯文本 / 日志 / 字幕）返回 null，调用方回落纯文本。
 * 文件页预览与 SSH 远端文件编辑共用这一份，别各自再写 language-data 匹配。
 */
export function useLanguageExtension(name) {
  const [lang, setLang] = useState(null);
  useEffect(() => {
    let alive = true;
    setLang(null);
    const fileName = String(name || '');
    if (!fileName) return undefined;
    import('@codemirror/language-data').then(async ({ languages }) => {
      const lower = fileName.toLowerCase();
      const desc = languages.find((d) =>
        (d.extensions || []).some((e) => lower.endsWith(`.${String(e).toLowerCase()}`))
        || (d.filename && d.filename.test(fileName)));
      if (!desc) return;
      const support = await desc.load();
      if (alive) setLang(support.extension || null);
    }).catch((e) => {
      console.warn('代码高亮加载失败，回退纯文本：', e);
    });
    return () => { alive = false; };
  }, [name]);
  return lang;
}
