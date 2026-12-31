// 每次加载都接管当前榜单。已入队的定时回调和未返回的旧请求也要一起失效。
export function createBoardRequests(clock = globalThis) {
  let revision = 0;
  let timer = null;
  let tries = 0;

  function cancel() {
    revision += 1;
    if (timer !== null) clock.clearTimeout(timer);
    timer = null;
  }

  function begin(silent = false) {
    cancel();
    if (!silent) tries = 0;
    const id = revision;
    const current = () => id === revision;
    function repoll(load) {
      if (!current() || timer !== null || tries >= 24) return false;
      tries += 1;
      timer = clock.setTimeout(() => {
        if (!current()) return;
        timer = null;
        load();
      }, 5000);
      return true;
    }
    return { current, repoll };
  }

  return { begin, cancel };
}
