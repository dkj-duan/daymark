export async function revealSavedPath(path, message) {
  const bridge = window.pywebview?.api;
  if (!path || !bridge?.open_path) return;
  try {
    const result = await bridge.open_path(path);
    if (!result?.ok) throw new Error(result?.error || '资源管理器未能打开');
  } catch (error) {
    message.warning(`文件已保存，打开所在位置失败：${error.message}`);
  }
}
