/**
 * 发送到终端的共享护栏（AI 命令卡 / 命令中心 / 快捷命令共用一套）。
 * 单一实现是后端 ssh_tools.scan_dangerous_command（零 LLM 正则扫描），
 * 这里只做 UI 编排：命中给确认弹窗（【危险】红 / 【留意】黄）。
 * 生产环境（isProd=true）下所有命中项均升级为生产强确认文案与危险按钮。
 * 护栏接口不可用时不拦人——终端是用户的，护栏的职责是「按下前多看一眼」。
 */
export async function guardedSend({
  api, modal, command, send, okText = '仍要发送', isProd = false, hostLabel = '',
}) {
  const text = String(command || '').trim();
  if (!text) return false;
  let d = null;
  try {
    d = await api('POST', '/api/ssh/check-command', { command: text });
  } catch (e) {
    d = null;                       // 检查失败不拦：直接发
  }
  if (!d || !d.warned) {
    send(text);
    return true;
  }
  const title = isProd
    ? (d.danger ? '【生产环境】高危命令，请二次确认' : '【生产环境】命令存在风险，请确认')
    : (d.danger ? '危险命令，请三思' : '这条命令需要留意');
  const reasonText = (d.reasons || []).join('；');
  const content = isProd
    ? `目标主机${hostLabel ? `「${hostLabel}」` : ''}已标注为生产环境。${reasonText ? `检测到：${reasonText}` : ''}，确认仍要继续执行吗？`
    : reasonText;
  return new Promise((resolve) => {
    modal.confirm({
      title,
      content,
      okText: isProd ? '确认在生产执行' : okText,
      okButtonProps: { danger: true },
      cancelText: '取消',
      onOk: () => { send(text); resolve(true); },
      onCancel: () => resolve(false),
    });
  });
}
