import { useEffect, useState } from 'react';

/** CodeMirror 的深浅配色跟随 html[data-theme]（主题真源在设置）。 */
export function useDarkTheme() {
  const [dark, setDark] = useState(
    () => document.documentElement.dataset.theme === 'dark',
  );
  useEffect(() => {
    const el = document.documentElement;
    const observer = new MutationObserver(() => setDark(el.dataset.theme === 'dark'));
    observer.observe(el, { attributes: true, attributeFilter: ['data-theme'] });
    return () => observer.disconnect();
  }, []);
  return dark;
}
