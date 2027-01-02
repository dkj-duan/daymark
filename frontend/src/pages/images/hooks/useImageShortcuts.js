import { useEffect } from 'react';

/**
 * 图片工作台全局快捷键（撤回/重做/保存/应用/裁剪微调）与剪贴板图片粘贴。
 */
export default function useImageShortcuts({
  busy,
  tool,
  itemsCount,
  imgNat,
  setCrop,
  resetCrop,
  undoLast,
  redoHistory,
  shortcutActions,
  addFiles,
  message,
}) {
  useEffect(() => {
    const onKey = (e) => {
      const tag = (e.target && e.target.tagName) || '';
      if (tag === 'INPUT' || tag === 'TEXTAREA' || e.target?.isContentEditable) return;
      if (busy) return;
      const mod = e.ctrlKey || e.metaKey;
      if (mod && (e.key === 'z' || e.key === 'Z')) {
        e.preventDefault();
        if (e.shiftKey) redoHistory();
        else undoLast();
        return;
      }
      if (mod && (e.key === 'y' || e.key === 'Y')) {
        e.preventDefault();
        redoHistory();
        return;
      }
      if (mod && (e.key === 's' || e.key === 'S')) {
        e.preventDefault();
        if (itemsCount) shortcutActions.current.save();
        return;
      }
      if (e.key === 'Escape' && tool === 'transform') {
        resetCrop();
        return;
      }
      if (e.key === 'Enter' && itemsCount && !e.target?.closest?.('button, [role=button]')) {
        e.preventDefault();
        shortcutActions.current.apply();
        return;
      }
      if (tool !== 'transform' || !imgNat.w) return;
      const step = e.shiftKey ? 16 : 4;
      const moves = {
        ArrowLeft: [-step, 0],
        ArrowRight: [step, 0],
        ArrowUp: [0, -step],
        ArrowDown: [0, step],
      };
      if (moves[e.key]) {
        e.preventDefault();
        const [dx, dy] = moves[e.key];
        setCrop((c) => {
          if (c.w < 1) return c;
          return {
            ...c,
            x: Math.max(0, Math.min(imgNat.w - c.w, c.x + dx)),
            y: Math.max(0, Math.min(imgNat.h - c.h, c.y + dy)),
          };
        });
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  }, [busy, imgNat.h, imgNat.w, itemsCount, redoHistory, resetCrop, setCrop, shortcutActions, tool, undoLast]);

  useEffect(() => {
    const onPaste = (e) => {
      const tag = (e.target && e.target.tagName) || '';
      if (tag === 'INPUT' || tag === 'TEXTAREA' || e.target?.isContentEditable) return;
      const list = Array.from(e.clipboardData?.items || []);
      const imgs = list.filter((it) => it.kind === 'file' && it.type.startsWith('image/'));
      if (!imgs.length) return;
      const files = imgs.map((it, idx) => {
        const blob = it.getAsFile();
        if (!blob) return null;
        const ext = (blob.type.split('/')[1] || 'png').replace('jpeg', 'jpg');
        return new File([blob], `clipboard-${Date.now()}-${idx + 1}.${ext}`, { type: blob.type });
      }).filter(Boolean);
      if (files.length) {
        e.preventDefault();
        addFiles(files);
        message.success(`已粘贴 ${files.length} 张图片`);
      }
    };
    window.addEventListener('paste', onPaste);
    return () => window.removeEventListener('paste', onPaste);
  }, [addFiles, message]);
}
