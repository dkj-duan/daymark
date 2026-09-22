# 端口监听 UI 重做 · 设计稿

- 日期：2026-09-22
- 范围：仅前端 `PortsPage.jsx` + `ports.css`；后端 API 不变
- 方向：端口优先 + 右侧检查器（用户已选定）

## [S1] 版式与信息架构

核心任务：**「8080 被谁占了 → 看清进程 → 安全关掉」**。

```
┌─ 页头：图标+标题+副文案 · 更新时间 · [重新扫描] ──────────┐
│  [搜索端口/进程/PID/地址…]  [筛选:全部|网卡|回环|指定]  [排序] │
│  摘要条:  N 端口 · N 监听 · N 进程 · 筛选 N                    │
├──────────────────────────────┬──────────────────────┤
│  监听列表（主）               │  检查器（从）          │
│  8080  python.exe    回环    │  端口徽标 + 进程名     │
│  …                           │  同进程端口 / 复制 / 关闭 │
└──────────────────────────────┴──────────────────────┘
```

- 列表是主路径：端口等宽大号数字，进程名其次，地址弱化 chip + 类型徽章。
- 检查器是操作区：未选中给引导 + 常用端口快捷 chips，不再空白大板。
- 关闭端口只在检查器（防误触），列表不放危险按钮。
- 断点：≤1100px 检查器改底部；≤720px 列表只留端口+进程。
- 不改后端：`GET /api/ports`、`POST /api/ports/kill`；全局搜索深链 `initialQ` / `selectedPid` 保留。

## [S2] 组件与交互

### 页头
- 标题「端口监听」+ 副文案、`FreshAt`、`重新扫描`（loading）。
- 去掉 4 张 metric 大卡 → 一行摘要 chips：`N 端口` `N 监听` `N 进程`，有搜索时 `N 筛选`。

### 工具条
- 搜索框 allowClear，占位「搜索端口 / 进程 / PID / 地址」。
- 地址筛选 Segmented：`全部 | 全部网卡 | 本机回环 | 指定`（`addrKind`）。
- 排序 Segmented：`端口 | 进程 | PID`。
- 有选中时「取消选中」次级按钮。

### 列表行
- 左：端口（Consolas 16–17px 粗体主色）。
- 中：进程名 + 小桌面图标；无名则 `PID x`。
- 右：地址 mono chip（弱）+ 类型徽章（全部网卡=主色 / 回环=灰 / 指定=青）。
- 最右：PID（mono）；选中：主色弱底 + 左侧 inset 条。
- 整行 `button`，无内联操作钮。行键 `addr:port:pid` 不变。

### 检查器
- 空态：引导文案 +「按端口找」快捷 chips（80/443/3306/5432/6379/8080），点击写入搜索（纯前端过滤）。
- 选中态：
  1. 大端口徽标 + 进程名
  2. 元信息 grid：PID / 监听地址 / 端口 / 同 PID 监听数
  3. 同进程其他监听 chips（可点切换）
  4. 操作：`复制`（addr:port）+ `关闭端口`（danger 描边，loading）
  5. 底部风险条

### 关闭确认
- `modal.confirm`：标题 `关闭端口 addr:port？`；进程高亮卡 + PID + 多端口提示。
- 确认钮 `结束进程并关闭端口`（danger）。成功/失败均 toast + 重扫；成功清选中。

### 行为
- 进页 force 扫描；15s 轮询（`document.hidden` 跳过）。
- 深链：`selectedPid` + `initialQ` 选中并滚动到行。
- 过滤匹配 port/addr/process/pid/name；排序 port/proc/pid。

## [S3] 视觉语言

- 浅色白卡 + `--primary #2563eb`；深色仅用 `[data-theme="dark"]` 变量。
- 类型徽章：全部网卡→`primary-weak`；回环→`surface-3` 次要；指定→`cyan-bg`。
- 危险按钮默认中性描边，hover 才风险语义（`port-kill-btn` 沿用）。
- 端口 `tabular-nums`；地址/PID mono。圆角 10–14px、shadow-1、`--dur-fast`。
- 只改 `PortsPage.jsx` 与 `ports.css`，不动全局 token / 其他页。

## [S4] 边界与空错态

- 加载 `PageLoading`；首屏失败 `PageError` + 重试；有数据时后台刷新失败静默保留 rows。
- 空列表文案区分「无匹配」vs「无 LISTEN」；筛选+搜索 0 条可清除筛选。
- 杀进程后选中行消失 → 自动清选中。
- 不能杀自己进程（后端已挡，文案沿用）。
- 深链 pid 不在列表：不选中，搜索词仍生效。

## [S5] 验证与交付

- `npm run check`、`npm run build` 通过。
- 后端不改；`tests/test_ports.py` 保持绿。
- 点检：搜索、筛选、排序、选中、复制、关闭确认、深链、窄窗、深色。
- 文件：`frontend/src/pages/PortsPage.jsx`、`frontend/src/styles/ports.css`。
- 可选：`docs/screenshots/ports.png`、README 一句描述。
