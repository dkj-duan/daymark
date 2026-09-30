/**
 * 日报/周报 + AI 润色的可选模板。
 * 用户点选即可填入，避免从零手写；保存后仍以设置里的字段为准。
 *
 * 周报占位符（周总结，不是按天日记）：
 *   {{range}} 周期 · {{overview}} 概览 · {{work}} 本周工作（按项目）·
 *   {{todos}} 完成待办 · {{monitor}} 监控概况
 *   兼容旧写法 {{days}} ≈ work+todos
 */

/** 生成时刻：常用班次，点选填入 Input */
export const TIME_PRESETS = [
  { value: '18:00', label: '18:00 下班前' },
  { value: '18:30', label: '18:30' },
  { value: '20:00', label: '20:00' },
  { value: '21:00', label: '21:00' },
  { value: '22:00', label: '22:00 睡前' },
  { value: '23:00', label: '23:00' },
];

/** 周报模板：一周的总结，按项目归纳，不是每天的流水 */
export const WEEKLY_TEMPLATES = [
  {
    key: 'summary',
    label: '周总结',
    desc: '本周工作 / 待办 / 风险（推荐）',
    body: `# 工作周报 · {{range}}

**概览**：{{overview}}

## 本周工作
{{work}}

## 完成待办
{{todos}}

## 运行与风险
{{monitor}}`,
  },
  {
    key: 'brief',
    label: '简报',
    desc: '短平快，适合群同步',
    body: `# 周报 {{range}}

> {{overview}}

{{work}}

{{todos}}

{{monitor}}`,
  },
  {
    key: 'leader',
    label: '向汇报',
    desc: '成果优先，便于向上同步',
    body: `# 周工作汇报（{{range}}）

## 本周进展
{{overview}}

{{work}}

## 支撑数据
{{monitor}}`,
  },
  {
    key: 'project',
    label: '项目制',
    desc: '按项目看板式，适合项目周会',
    body: `# 项目周报 · {{range}}

## 本周结论
{{overview}}

## 项目进展
{{work}}

## 待办与风险
{{todos}}

{{monitor}}`,
  },
  {
    key: 'review',
    label: '复盘向',
    desc: '自用复盘，先结果再证据',
    body: `# 周复盘 · {{range}}

**一句话总结**：{{overview}}

## 做成了什么
{{work}}

## 交付与收尾
{{todos}}

## 服务与其它
{{monitor}}`,
  },
];

/**
 * AI 润色画像包：一次填角色 / 汇报对象 / 文风 / 附加要求。
 * 直接对应 reports.build_system 的 persona 字段，效果比空着润色明显得多。
 */
export const PERSONA_PRESETS = [
  {
    key: 'rd-lead',
    label: '研发 → 技术负责人',
    desc: '结论先行、少形容词、带结果',
    patch: {
      persona_role: '后端工程师',
      persona_audience: '技术负责人',
      persona_style: '简报体：结论先行，少形容词，每条尽量带结果或影响',
      system_extra: '风险单独成节；不要 emoji；不要编造未出现的工作；周报是周总结不是日记',
    },
  },
  {
    key: 'rd-manager',
    label: '研发 → 部门主管',
    desc: '偏成果与协作，弱化细节',
    patch: {
      persona_role: '软件工程师',
      persona_audience: '部门主管 / 非技术管理者',
      persona_style: '业务视角优先：突出交付、协作与推进，避免过深技术细节',
      system_extra: '数字与范围准确；不确定的进度不写「完成」',
    },
  },
  {
    key: 'fullstack',
    label: '全栈 / 小团队',
    desc: '一人多摊，条理清楚',
    patch: {
      persona_role: '全栈工程师',
      persona_audience: '项目经理 / 团队',
      persona_style: '按项目分点，每点一事；先写做完的，再写进行中的',
      system_extra: '同一主题的零散提交合并成一条；不得新增事实',
    },
  },
  {
    key: 'pm',
    label: '产品 / 项目',
    desc: '进展、风险、下一步',
    patch: {
      persona_role: '产品经理 / 项目协调',
      persona_audience: '业务方与技术负责人',
      persona_style: '结构：进展、风险与依赖、需要的支持；语言平实',
      system_extra: '不要技术黑话；问题与风险必须点名，不淡化',
    },
  },
  {
    key: 'intern',
    label: '实习 / 新人',
    desc: '诚实简洁，突出学习与产出',
    patch: {
      persona_role: '工程师（入职不久）',
      persona_audience: '导师 / 直属主管',
      persona_style: '简洁诚实，突出已交付的小结果与待学习点，不夸大',
      system_extra: '语气谦逊但具体；避免空话套话',
    },
  },
  {
    key: 'neutral',
    label: '清空画像',
    desc: '不注入角色，只做结构润色',
    patch: {
      persona_role: '',
      persona_audience: '',
      persona_style: '',
      system_extra: '',
    },
  },
];

/**
 * few-shot 参考样例模板：点选填入 llm.examples。
 * 教模型「周总结」的语气与归纳方式（只学结构，禁止照抄事实）。
 */
export const EXAMPLE_PRESETS = [
  {
    key: 'summary',
    label: '周总结范例',
    desc: '按项目归纳，合并零散提交',
    body: `# 工作周报 · 2026-01-05 ~ 2026-01-11

**概览**：12 个提交 · 覆盖 3 个项目 · 完成 3 项待办

## 本周工作
**日迹桌面端**
- 完成文件库 2.0：双视图、全局上传进度、跨设备同步与分享签名链接
- 主包体积通过路由级代码分割从 919KB 降到 205KB
- 修复打包依赖与提醒弹窗焦点问题

**灵藤元境**
- 审核链路加固：溯源、缩略图、机审配置与 Docker 卷持久化

**数字花艺**
- 调整 OSS 下载链接策略：匿名可访问 / 凭证访问需登录

## 完成待办
- 灵藤元境二期：开发审核功能

## 运行与风险
期间无故障事件，核心站点近 24h 在线率 100%。`,
  },
  {
    key: 'leader',
    label: '向汇报范例',
    desc: '成果与影响前置',
    body: `# 周工作汇报（2026-01-05 ~ 2026-01-11）

## 本周进展
- **文件库 2.0 交付**：双视图浏览、上传进度、跨设备同步与限时分享链已可用
- **性能**：前端主包 919KB → 205KB，首屏明显变快
- **稳定性**：修复桌面打包依赖与弹窗抢焦点问题

## 需关注
- 暂无阻塞风险

## 支撑数据
核心站点近 24h 在线率 100%。`,
  },
  {
    key: 'compact',
    label: '三句简报范例',
    desc: '极短，适合日报群/站会',
    body: `# 周报 2026-01-05 ~ 2026-01-11

1. 文件库 2.0 上线（双视图 / 同步 / 分享链），前端主包降至 205KB。
2. 灵藤元境审核链路加固，数字花艺 OSS 访问策略调整。
3. 无故障；完成待办 1 项。`,
  },
];


/**
 * 开发日志模板包：一键总结草稿骨架 + AI 成文指令。
 * draft_template 占位符：{{title}} 以及四个事实块 {{今日完成}} 等。
 */
export const DEVLOG_DRAFT_PRESETS = [
  {
    key: 'four',
    label: '四段标准',
    desc: '完成 / 进行中 / 风险 / 明日',
    body: `# 开发日志 · {{title}}

## 今日完成
{{今日完成}}

## 进行中
{{进行中}}

## 问题与风险
{{问题与风险}}

## 明日计划
{{明日计划}}`,
  },
  {
    key: 'three',
    label: '三段精简',
    desc: '完成 / 进行 / 明日',
    body: `# 开发日志 · {{title}}

## 今日完成
{{今日完成}}

## 进行中
{{进行中}}

## 明日计划
{{明日计划}}`,
  },
  {
    key: 'narrative',
    label: '叙述体',
    desc: '先总结再分点，适合对外分享',
    body: `# 开发日志 · {{title}}

> 今天的主线工作与结果。

## 做了什么
{{今日完成}}

## 还在推进
{{进行中}}

## 风险
{{问题与风险}}

## 明天
{{明日计划}}`,
  },
];

export const DEVLOG_PROMPT_PRESETS = [
  {
    key: 'standard',
    label: '四段成文',
    desc: '保持四段结构，合并零散素材',
    body: '把下面的原始素材整理成一篇 {{day}}（周{{weekday}}）的开发日志，严格保持四段结构：「## 今日完成」「## 进行中」「## 问题与风险」「## 明日计划」。每条用 - 开头，一句话说清做了什么、结果如何；同一件事的多条素材合并成一条；没有内容的章节保留标题并写「无」。',
  },
  {
    key: 'result',
    label: '结果导向',
    desc: '每条尽量带结果/影响',
    body: '把下面的原始素材整理成 {{day}}（周{{weekday}}）的开发日志，章节与草稿模板一致。每条要点写清「做了什么 + 结果/影响」；同一主题合并；不要编造未出现的结果。空章节写「无」。',
  },
  {
    key: 'mentor',
    label: '给导师看',
    desc: '诚实简洁，便于 review',
    body: '把下面的素材整理成给导师看的开发日志（{{day}} 周{{weekday}}）。语言诚实简洁：交付了什么、卡在哪里、需要什么帮助；禁止夸大。保持模板章节结构。',
  },
];

/** AI 参考样例（few-shot）：点选填入 llm 用的开发日志正文，只学语气与归纳。 */
export const DEVLOG_EXAMPLE_PRESETS = [
  {
    key: 'rd',
    label: '研发日志',
    desc: '交付 + 卡点 + 明日',
    body: `# 开发日志 · 9月21日 · 周日

## 今日完成
- 完成文件库上传进度浮层，前端接通队列状态，上传中断可恢复
- 修复工具箱卡片悬停撑出横向滚动条（容器内边距吸收翘角）

## 进行中
- 自动同步节流：已定 60s 最小推送间隔，正在补失败退避

## 问题与风险
- 中文 Windows 下 pip 曾编码失败，已改隔离 venv 规避

## 明日计划
- 联调分享签名链接的过期时间配置`,
  },
  {
    key: 'result',
    label: '结果导向',
    desc: '每条带结果/影响',
    body: `# 开发日志 · 9月22日 · 周一

## 今日完成
- 路由级代码分割落地：主包 919KB → 205KB，首屏明显变快
- 审核链路加固完成，机审与 Docker 卷持久化已上线

## 进行中
- 无

## 问题与风险
- 无

## 明日计划
- 观察首屏指标，确认无回退`,
  },
  {
    key: 'mentor',
    label: '给导师看',
    desc: '诚实、便于 review',
    body: `# 开发日志 · 9月23日 · 周二

## 今日完成
- 读了周报生成相关代码，理清模板与 LLM 润色的调用链
- 提了 1 个 PR：报告条目不再展示 commit 短哈希

## 进行中
- 在写开发日志模板可配置的改动，自测还没做完

## 问题与风险
- 对结构校验边界还不熟，想请你 review 一下我的用例

## 明日计划
- 补测试，整理改动说明`,
  },
  {
    key: 'brief',
    label: '极简四行',
    desc: '站会/流水向',
    body: `# 开发日志 · 9月24日 · 周三

## 今日完成
- 修了登录跳转；补了回归用例

## 进行中
- 周报模板预设

## 问题与风险
- 无

## 明日计划
- 继续周报`,
  },
];

export function findWeeklyTemplate(key) {
  return WEEKLY_TEMPLATES.find((t) => t.key === key) || WEEKLY_TEMPLATES[0];
}

export function findPersonaPreset(key) {
  return PERSONA_PRESETS.find((p) => p.key === key) || null;
}
