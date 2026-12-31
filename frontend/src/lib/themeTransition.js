import { flushSync } from 'react-dom';

let activeTransition;

export function transitionTheme(event, update) {
  if (!document.startViewTransition || document.hidden
      || window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    update();
    return;
  }

  // React 在回调返回后会清空 currentTarget，先取好键盘操作时的控件中心。
  const { innerWidth: w, innerHeight: h } = window;
  const rect = event?.currentTarget?.getBoundingClientRect?.();
  const x = event?.detail > 0 ? event.clientX : rect ? rect.left + rect.width / 2 : w / 2;
  const y = event?.detail > 0 ? event.clientY : rect ? rect.top + rect.height / 2 : h / 2;
  const radius = Math.hypot(Math.max(x, w - x), Math.max(y, h - y));
  const root = document.documentElement;
  root.style.setProperty('--theme-origin', `${x}px ${y}px`);
  root.style.setProperty('--theme-radius', `${Math.ceil(radius)}px`);
  // 连点时恢复根元素的快照名称，确保这次仍能捕获旧画面。
  root.classList.remove('theme-reveal');

  const clear = () => {
    root.classList.remove('theme-reveal');
    root.style.removeProperty('--theme-origin');
    root.style.removeProperty('--theme-radius');
  };
  let transition;
  try {
    transition = document.startViewTransition(() => {
      // 只保留旧画面作遮罩，新页面在动画期间仍可交互。
      root.classList.add('theme-reveal');
      flushSync(update);
    });
  } catch (error) {
    clear();
    console.warn('无法启动主题动画，直接切换', error);
    update();
    return;
  }
  activeTransition = transition;
  // 快速连点时浏览器会跳过上一次动画，旧回调不能清掉新动画的样式。
  transition.ready.catch((error) => {
    if (error.name !== 'AbortError') console.warn('主题动画已跳过', error);
  });
  const finish = () => {
    if (activeTransition !== transition) return;
    activeTransition = null;
    clear();
  };
  transition.finished.then(finish, finish);
}
