import { createElement } from 'react';
import {
  ApiOutlined, BellOutlined, BookOutlined, BulbOutlined, CloudServerOutlined, DatabaseOutlined,
  CameraOutlined, EditOutlined, FileTextOutlined, FolderOpenOutlined, GithubOutlined,
  HistoryOutlined, LockOutlined,
  MailOutlined, ReadOutlined, RobotOutlined, SnippetsOutlined, ThunderboltOutlined,
  TranslationOutlined, UserOutlined,
} from '@ant-design/icons';

const ico = (C) => createElement(C);

const WEBHOOK_TYPES = [
  { value: 'generic', label: '通用 JSON' },
  { value: 'dingtalk', label: '钉钉' },
  { value: 'feishu', label: '飞书' },
  { value: 'wecom', label: '企业微信' },
  { value: 'discord', label: 'Discord' },
  { value: 'slack', label: 'Slack' },
];

const WEEKDAY_OPTIONS = [
  { value: 0, label: '周一' }, { value: 1, label: '周二' }, { value: 2, label: '周三' },
  { value: 3, label: '周四' }, { value: 4, label: '周五' }, { value: 5, label: '周六' },
  { value: 6, label: '周日' },
];

/* 设置分类：先分大组，组内再细分小类；左侧导航按组渲染。
 *
 * 「报告与 AI」一组是 AI 设置的归属：开发日志/周报只管自己的提示词与模板，
 * 模型连接与密钥集中在「AI 设置」，SSH / 笔记 / 小说 / 热榜 / 文件命名 /
 * 翻译 / 自动化各有一个独立场景面板。 */

const SECTION_GROUPS = [
  { label: '通用', items: [
    { key: 'profile', label: '个人资料', icon: ico(UserOutlined), desc: '头像与用户名' },
    { key: 'appearance', label: '外观与启动', icon: ico(BulbOutlined), desc: '黑夜模式、开机自启动' },
    { key: 'hotkeys', label: '全局热键', icon: ico(ThunderboltOutlined), desc: '主面板与快捷小窗' },
  ]},
  { label: '报告与 AI', items: [
    { key: 'report-ai', label: '开发日志与周报', icon: ico(BookOutlined), desc: '提醒、模板与报告文风提示词' },
    { key: 'llm', label: 'AI 设置', icon: ico(RobotOutlined), desc: '多厂商模型连接、密钥与全局参数' },
    { key: 'ai-ssh', label: 'SSH AI', icon: ico(ApiOutlined), desc: 'SSH 运维助手的提示词与参数' },
    { key: 'ai-notes', label: '笔记 AI', icon: ico(ReadOutlined), desc: '笔记写作助手的提示词与参数' },
    { key: 'ai-novel', label: '小说 AI', icon: ico(FileTextOutlined), desc: '写手/评审模型、润色与工具开关' },
    { key: 'ai-github', label: 'GitHub 热榜 AI', icon: ico(GithubOutlined), desc: '热门项目榜单的中文总结参数' },
    { key: 'ai-files', label: '文件命名 AI', icon: ico(FolderOpenOutlined), desc: 'AI 批量起名的提示词与参数' },
    { key: 'ai-translate', label: '翻译 AI', icon: ico(TranslationOutlined), desc: '识别文字的 AI 翻译语种与参数' },
    { key: 'ai-auto', label: '自动化 AI', icon: ico(ThunderboltOutlined), desc: '自动化任务的编排与节点生成参数' },
  ]},
  { label: '记录', items: [
    { key: 'daily', label: '日报', icon: ico(EditOutlined), desc: '每天汇总入库（结构固定）' },
    { key: 'clipboard', label: '剪贴板', icon: ico(SnippetsOutlined), desc: '监听与历史保留' },
    { key: 'memory', label: '屏幕记忆', icon: ico(HistoryOutlined), desc: '画面截存与时间追踪' },
    { key: 'snips', label: '截图库', icon: ico(CameraOutlined), desc: '截图自动入库与全文检索' },
  ]},
  { label: '通知', items: [
    { key: 'notify', label: '通知渠道', icon: ico(BellOutlined), desc: '桌面提醒弹窗与 Webhook' },
    { key: 'mail', label: '邮件', icon: ico(MailOutlined), desc: 'SMTP 发件配置' },
  ]},
  { label: '数据', items: [
    { key: 'sync', label: '云同步', icon: ico(CloudServerOutlined), desc: 'OSS 多设备手动同步' },
    { key: 'data', label: '存储与备份', icon: ico(DatabaseOutlined), desc: '数据文件夹、导出与清理' },
    { key: 'security', label: '安全', icon: ico(LockOutlined), desc: '访问密码' },
  ]},
];
const SECTIONS = SECTION_GROUPS.flatMap((g) => g.items);

/* 旧分类键重定向（深链别删）：devlog/weekly 合并进「开发日志与周报」，
 * report 是更早的旧键，一直指日报。 */
const SECTION_ALIASES = {
  devlog: 'report-ai',
  weekly: 'report-ai',
  report: 'daily',
};

export { WEBHOOK_TYPES, WEEKDAY_OPTIONS, SECTION_GROUPS, SECTIONS, SECTION_ALIASES };
