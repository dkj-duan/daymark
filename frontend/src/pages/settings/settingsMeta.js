import { createElement } from 'react';
import {
  BellOutlined, BookOutlined, BulbOutlined, CloudServerOutlined, DatabaseOutlined,
  CameraOutlined, EditOutlined, FileTextOutlined, HistoryOutlined, LockOutlined, MailOutlined,
  RobotOutlined, SnippetsOutlined, ThunderboltOutlined, UserOutlined,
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

/* 设置分类：先分四大组，组内再细分小类；左侧导航按组渲染 */

const SECTION_GROUPS = [
  { label: '通用', items: [
    { key: 'profile', label: '个人资料', icon: ico(UserOutlined), desc: '头像与用户名' },
    { key: 'appearance', label: '外观与启动', icon: ico(BulbOutlined), desc: '黑夜模式、开机自启动' },
    { key: 'hotkeys', label: '全局热键', icon: ico(ThunderboltOutlined), desc: '主面板与快捷小窗' },
  ]},
  { label: '记录', items: [
    { key: 'daily', label: '日报', icon: ico(EditOutlined), desc: '每天汇总入库（结构固定）' },
    { key: 'devlog', label: '开发日志', icon: ico(BookOutlined), desc: '草稿骨架与 AI 成文模板' },
    { key: 'weekly', label: '周报', icon: ico(FileTextOutlined), desc: '周总结模板与定时生成' },
    { key: 'llm', label: 'AI 设置', icon: ico(RobotOutlined), desc: '模型厂商、接口与密钥（周报/日志/SSH/笔记共用）' },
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

export { WEBHOOK_TYPES, WEEKDAY_OPTIONS, SECTION_GROUPS, SECTIONS };
