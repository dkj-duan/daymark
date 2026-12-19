import { useEffect } from 'react';

// 弹窗尚未取得焦点时，Esc 也应只关闭弹窗，不能触发工具箱的返回快捷键。
export function useDialogEscape(open, busy, close) {
  useEffect(() => {
    if (!open) return;
    const handle = (event) => {
      if (event.key !== 'Escape' || event.defaultPrevented) return;
      event.preventDefault();
      event.stopPropagation();
      if (!busy) close();
    };
    document.addEventListener('keydown', handle, true);
    return () => document.removeEventListener('keydown', handle, true);
  }, [open, busy, close]);
}
