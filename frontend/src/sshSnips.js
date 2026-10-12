/* SSH 内置排查命令模板（两份消费方：主窗口 SSH 页的「快捷命令」与快捷终端
 *  小窗 Ctrl+Alt+S 的「常用命令」下拉）。抽出来是为了两边同源——改这里两端
 *  同时生效，别再各自抄一份。
 *
 *  形状固定为 [名称, 命令] 二元组（沿用 SshPage 原有写法）；消费方自行映射成
 *  {id, name, command, builtin}：主窗口用 `b${i}` 当 id、小窗直接用下标当 key。
 *  用户自定义命令存在库里（GET /api/ssh/snips），不在这里。 */
export const BUILTIN_SNIPS = [
  ['磁盘', 'df -h'],
  ['内存', 'free -m'],
  ['失败的服务', 'systemctl list-units --state=failed'],
  ['端口监听', 'ss -tlnp'],
  ['最近日志', 'journalctl -n 100 --no-pager'],
  ['容器列表', 'docker ps -a'],
];

export default BUILTIN_SNIPS;
