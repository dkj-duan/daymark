import { createElement } from 'react';
import {
  ApiOutlined, BellOutlined, BookOutlined, BulbOutlined, CloudServerOutlined, CodeOutlined, DatabaseOutlined,
  CameraOutlined, EditOutlined, FileTextOutlined, GithubOutlined,
  FundProjectionScreenOutlined, HistoryOutlined, LockOutlined,
  MailOutlined, RobotOutlined, SnippetsOutlined, ThunderboltOutlined,
  UserOutlined, ShareAltOutlined,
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

/* 设置分类：整合为 5 个清晰大组，减少单页孤立分组与重复入口。
 * 个人资料保留在 SECTIONS 中（支持搜索与深链），但左侧顶部身份卡已直达，故在列表中隐藏。 */

const SECTION_GROUPS = [
  { label: '通用', items: [
    { key: 'profile', label: '个人资料', icon: ico(UserOutlined), desc: '头像与用户名', hiddenInNav: true },
    { key: 'appearance', label: '外观与启动', icon: ico(BulbOutlined), desc: '深浅模式、开机自启动' },
    { key: 'hotkeys', label: '全局热键', icon: ico(ThunderboltOutlined), desc: '主面板与快捷小窗' },
  ]},
  { label: '记录与 AI', items: [
    { key: 'llm', label: 'AI 设置', icon: ico(RobotOutlined), desc: '添加厂商连接与管理模型目录' },
    { key: 'daily', label: '日报', icon: ico(EditOutlined), desc: '每天汇总入库（结构固定）' },
    { key: 'devlog', label: '开发日志', icon: ico(BookOutlined), desc: '提醒与草稿骨架' },
    { key: 'reports', label: '周期报告', icon: ico(FundProjectionScreenOutlined), desc: '周/月/季/年报的时刻与模板' },
    { key: 'github', label: 'GitHub 热榜', icon: ico(GithubOutlined), desc: '访问授权与榜单每日快照' },
  ]},
  { label: '工具与传输', items: [
    { key: 'clipboard', label: '剪贴板', icon: ico(SnippetsOutlined), desc: '监听与历史保留' },
    { key: 'memory', label: '屏幕记忆', icon: ico(HistoryOutlined), desc: '画面截存与时间追踪' },
    { key: 'ssh', label: 'SSH 与堡垒机', icon: ico(CodeOutlined), desc: '外部客户端唤起、模板与复用通道' },
    { key: 'lan', label: '局域网传输', icon: ico(ShareAltOutlined), desc: '设备名、收件目录、监听端口与配对码' },
  ]},
  { label: '通知', items: [
    { key: 'notify', label: '通知渠道', icon: ico(BellOutlined), desc: '桌面提醒弹窗与 Webhook' },
    { key: 'mail', label: '邮件', icon: ico(MailOutlined), desc: 'SMTP 发件配置与测试' },
  ]},
  { label: '数据', items: [
    { key: 'sync', label: '云同步', icon: ico(CloudServerOutlined), desc: 'OSS 多设备同步' },
    { key: 'data', label: '存储与备份', icon: ico(DatabaseOutlined), desc: '数据文件夹、导出与清理' },
    { key: 'security', label: '安全', icon: ico(LockOutlined), desc: '访问密码' },
  ]},
];
const SECTIONS = SECTION_GROUPS.flatMap((g) => g.items);

/* 旧分类键重定向（深链别删）：旧的合并面板报 -> 新的「周期报告」，
 * devlog 现在是独立页；report 是更早的旧键，一直指日报。 */
const SECTION_ALIASES = {
  'report-ai': 'reports',
  weekly: 'reports',
  report: 'daily',
};

export { WEBHOOK_TYPES, WEEKDAY_OPTIONS, SECTION_GROUPS, SECTIONS, SECTION_ALIASES };
