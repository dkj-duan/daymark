/**
 * 发送到终端的共享护栏（AI 命令卡 / 命令中心 / 快捷命令共用一套）。
 * 单一实现是后端 ssh_tools.scan_dangerous_command（零 LLM 正则扫描），
 * 这里只做 UI 编排：命中给确认弹窗（【危险】红 / 【留意】黄）。
 * 护栏接口不可用时不拦人——终端是用户的，护栏的职责是「按下前多看一眼」。
 */
export async function guardedSend({ api, modal, command, send, okText = '仍要发送' }) {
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
  return new Promise((resolve) => {
    modal.confirm({
      title: d.danger ? '危险命令，请三思' : '这条命令需要留意',
      content: (d.reasons || []).join('；'),
      okText,
      okButtonProps: { danger: true },
      cancelText: '取消',
      onOk: () => { send(text); resolve(true); },
      onCancel: () => resolve(false),
    });
  });
}
