// 后端为保存的主机分配 h 加主机 ID。显示名称会改变或重复，不能用于路由输入。
export function belongsToHost(session, host) {
  return !!session && !session.closed && host?.id != null && session.host_key === `h${host.id}`;
}

// 一旦响应丢失，无法确认远端已收到哪些按键，尤其不能自动补发回车。
export async function queueInput(pending, sid, data, send, failed) {
  if (!sid || data == null) return;
  const state = pending[sid] ??= { buf: '', sending: false, paused: false };
  if (state.paused) return;
  state.buf += data;
  if (state.sending) return;
  state.sending = true;
  try {
    while (state.buf && pending[sid] === state) {
      const chunk = state.buf;
      state.buf = '';
      await send(chunk);
    }
  } catch (error) {
    if (pending[sid] !== state) return;
    state.buf = '';
    state.paused = true;
    failed(error, () => { state.paused = false; });
  } finally {
    state.sending = false;
  }
}

export function sendInput(pending, sid, data, { api, dropSession, message, modal }) {
  return queueInput(pending, sid, data,
    (chunk) => api('POST', '/api/ssh/input', { session_id: sid, data: chunk }),
    (error, resume) => {
      if ([404, 410].includes(error.status)) {
        dropSession(sid);
        message.warning('连接已断开，可从服务器列表重连');
        return;
      }
      modal.warning({
        title: '终端输入已暂停',
        content: `发送遇到错误（${error.message}）。部分按键可能未送达，排队的按键已取消。请核对命令行后再继续。`,
        okText: '恢复输入',
        onOk: resume,
      });
    });
}
