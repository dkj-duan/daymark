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

/** 每类报告的“附加写作要求”预设：只追加到该类型的提示词，不改变模板 */
export const REPORT_FOCUS_PRESETS = {
  weekly: [
    { key: 'delivery', label: '交付优先', body: '突出本周完成的交付与线上影响；风险单独说清；不要按天罗列。' },
    { key: 'risk', label: '风险优先', body: '先说本周卡点与风险，再写交付；没有素材支撑的计划不要写。' },
    { key: 'sync', label: '向上同步', body: '结论先行：本周结果、影响、需要的支持各写清楚；少写过程细节。' },
    { key: 'retro', label: '复盘改进', body: '按「做成了什么 / 哪里卡住 / 下次怎么改」组织；改进项必须来自本周事实。' },
  ],
  monthly: [
    { key: 'goal', label: '目标导向', body: '突出本月目标达成、关键项目进展与暴露的问题；不要写成周报拼接。' },
    { key: 'brief', label: '结论先行', body: '先给月度结论，再按项目写证据；控制篇幅，不堆提交清单。' },
    { key: 'project', label: '项目视角', body: '按项目组织：里程碑、交付、风险与下月重点；同一项目的零散记录合并。' },
    { key: 'manager', label: '管理摘要', body: '面向管理者：结论、关键数据、风险与需要决策的事项优先；技术细节放后。' },
  ],
  quarterly: [
    { key: 'stage', label: '阶段成果', body: '突出阶段目标达成、跨项目推进与遗留风险；不要逐月罗列。' },
    { key: 'risk', label: '风险复盘', body: '重点写本季度没解决的问题与原因，成果只做必要交代。' },
    { key: 'okr', label: '目标达成', body: '按目标/关键结果写达成情况与差距；没有素材支撑的进度不写。' },
    { key: 'collab', label: '协作视角', body: '突出跨团队依赖、协作推进与阻塞；明确哪些需要下季度解决。' },
  ],
  annual: [
    { key: 'review', label: '年度复盘', body: '突出年度成果、项目组合变化与关键取舍；不要按月/按季罗列。' },
    { key: 'next', label: '面向明年', body: '在事实基础上总结可复用的经验与明年要避免的问题，不编造计划。' },
    { key: 'portfolio', label: '项目组合', body: '按项目组合写：各项目结果、投入取舍与经验；不要写成时间流水账。' },
    { key: 'growth', label: '个人成长', body: '在年度成果之外，写能力变化、踩过的坑与可复用的方法；不空泛。' },
  ],
};

/** 月报模板：一个月的总结，按项目归纳，不按天罗列 */
export const MONTHLY_TEMPLATES = [
  {
    key: 'summary',
    label: '月总结',
    desc: '本月工作 / 待办 / 风险 / 环比',
    body: `# 工作月报 · {{range}}

**概览**：{{overview}}

## 本月工作
{{work}}

## 完成待办
{{todos}}

## 运行与风险
{{monitor}}

## 环比
{{trend}}`,
  },
  {
    key: 'brief',
    label: '简报',
    desc: '成果优先，适合月度同步',
    body: `# 月报 {{range}}

> {{overview}}

## 本月重点
{{work}}

## 风险与待办
{{todos}}

{{monitor}}

{{trend}}`,
  },
  {
    key: 'project',
    label: '项目月报',
    desc: '按项目看里程碑与风险',
    body: `# 项目月报 · {{range}}

## 本月结论
{{overview}}

## 项目进展
{{work}}

## 交付与待办
{{todos}}

## 风险与依赖
{{monitor}}

## 月度对比
{{trend}}`,
  },
  {
    key: 'manager',
    label: '管理摘要',
    desc: '结论、数据、风险、下月重点',
    body: `# 月度管理摘要（{{range}}）

## 结论
{{overview}}

## 关键进展
{{work}}

## 数据与风险
{{monitor}}

## 待办与下月重点
{{todos}}

{{trend}}`,
  },
  {
    key: 'retro',
    label: '月度复盘',
    desc: '目标、结果、差距与改进',
    body: `# 月度复盘 · {{range}}

**本月概览**：{{overview}}

## 目标与结果
{{work}}

## 没做完的
{{todos}}

## 问题与原因
{{monitor}}

## 下月改进
{{trend}}`,
  },
];

/** 季报模板：阶段总结，引用月度素材做归纳 */
export const QUARTERLY_TEMPLATES = [
  {
    key: 'summary',
    label: '季度总结',
    desc: '季度重点 / 待办 / 风险 / 环比',
    body: `# 工作季报 · {{range}}

**概览**：{{overview}}

## 季度重点
{{work}}

## 完成待办
{{todos}}

## 运行与风险
{{monitor}}

## 环比
{{trend}}`,
  },
  {
    key: 'leader',
    label: '向上汇报',
    desc: '阶段成果与风险优先',
    body: `# 季度工作汇报（{{range}}）

## 阶段结论
{{overview}}

## 项目进展
{{work}}

## 风险与遗留
{{todos}}

{{monitor}}

{{trend}}`,
  },
  {
    key: 'project',
    label: '项目季报',
    desc: '跨项目阶段对比',
    body: `# 项目季报 · {{range}}

## 季度概览
{{overview}}

## 项目阶段进展
{{work}}

## 交付与收尾
{{todos}}

## 风险与依赖
{{monitor}}

## 季度对比
{{trend}}`,
  },
  {
    key: 'okr',
    label: '目标复盘',
    desc: '目标达成与差距',
    body: `# 季度目标复盘（{{range}}）

**概览**：{{overview}}

## 目标达成
{{work}}

## 关键结果与差距
{{trend}}

## 未完成事项
{{todos}}

## 风险与下季度动作
{{monitor}}`,
  },
  {
    key: 'management',
    label: '管理层摘要',
    desc: '结论、数据、风险、决策项',
    body: `# 季度管理摘要（{{range}}）

## 季度结论
{{overview}}

## 关键成果
{{work}}

## 数据与风险
{{monitor}}

## 需要的支持
{{todos}}

{{trend}}`,
  },
];

/** 年报模板：全年复盘，引用季度素材做跨季归纳 */
export const ANNUAL_TEMPLATES = [
  {
    key: 'summary',
    label: '年度总结',
    desc: '年度回顾 / 待办 / 风险 / 同比',
    body: `# 工作年报 · {{range}}

**概览**：{{overview}}

## 年度回顾
{{work}}

## 完成待办
{{todos}}

## 运行与风险
{{monitor}}

## 同比
{{trend}}`,
  },
  {
    key: 'review',
    label: '年度复盘',
    desc: '成果、问题与改进建议',
    body: `# 年度复盘（{{range}}）

## 年度概览
{{overview}}

## 主要成果
{{work}}

## 问题与遗留
{{todos}}

## 运行与风险
{{monitor}}

## 同比
{{trend}}`,
  },
  {
    key: 'portfolio',
    label: '项目组合',
    desc: '按项目看全年结果与取舍',
    body: `# 年度项目组合报告 · {{range}}

## 年度概览
{{overview}}

## 各项目结果
{{work}}

## 投入与取舍
{{todos}}

## 风险与经验
{{monitor}}

## 年度对比
{{trend}}`,
  },
  {
    key: 'manager',
    label: '管理层年报',
    desc: '年度结论、数据与明年重点',
    body: `# 年度管理摘要（{{range}}）

## 年度结论
{{overview}}

## 关键成果与影响
{{work}}

## 数据、风险与遗留
{{monitor}}

## 明年重点
{{todos}}

{{trend}}`,
  },
  {
    key: 'growth',
    label: '个人成长年报',
    desc: '成果、能力变化与经验',
    body: `# 年度成长复盘（{{range}}）

**年度概览**：{{overview}}

## 做成了什么
{{work}}

## 能力与认知变化
{{todos}}

## 踩过的坑与经验
{{monitor}}

## 与去年的对比
{{trend}}`,
  },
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
  {
    key: 'meeting',
    label: '周会纪要',
    desc: '决策、进展与行动项',
    body: `# 周会纪要 · {{range}}

## 本周结论
{{overview}}

## 进展同步
{{work}}

## 决策与行动项
{{todos}}

## 风险与依赖
{{monitor}}`,
  },
  {
    key: 'manager',
    label: '管理者视角',
    desc: '目标、结果、风险、资源',
    body: `# 周度管理摘要（{{range}}）

## 目标与结果
{{overview}}

## 关键进展
{{work}}

## 风险与需要的支持
{{monitor}}

## 下周动作
{{todos}}`,
  },
  {
    key: 'checklist',
    label: '清单体',
    desc: '纯要点，适合站会/群同步',
    body: `# 本周清单 · {{range}}

> {{overview}}

## 已完成
{{work}}

## 收尾与待办
{{todos}}

## 异常
{{monitor}}`,
  },
];
