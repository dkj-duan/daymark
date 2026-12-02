import React from 'react';
import { InfoCircleOutlined } from '@ant-design/icons';
import PageHead from '../components/PageHead.jsx';

/* 功能全景：按域分组，直接展开（不再折叠藏起来）。
   描述与 README「功能总览」同口径；新增功能要同时补这里、README 与
   features/changelog/releases.js 的更新日志条目（三处是用户看到的发布面）。 */
const FEATURE_GROUPS = [
  ['记录与报告', [
    ['日报随手记', '首页与全局热键速记，支持主题、标签；首页日历回看每天做了什么'],
    ['日报 / 开发日志', '日报到点汇总记录、Git 提交与监控状态；开发日志按天长文写作，可选 AI 成文'],
    ['周报 / 月报 / 季报 / 年报', '自动汇总上一完整周期，周月季年归档与 AI 精修集中在「报告」菜单；每类模板、生成时刻与 AI 要求独立；个人项目不进自动报告，手动生成可自选项目与范围'],
    ['Git 提交收集', '本地仓库每 5 分钟自动同步，按提交去重、按天归入日报；项目可标记工作 / 个人'],
    ['自动化任务', '一句话描述需求，AI 编译成可复用的节点图；在画布上拖拽连线、改节点参数，按图定时执行，逐节点留痕可查'],
    ['GitHub 热榜', '今日 / 本周 / 本月（官方 Trending）+ 新贵 + AI 主题五口径 × 语言筛选；带星标增量、排名升降、连续在榜与「数据存疑」标注，单项目一键 AI 解读（读 README 全文）；收藏与解读随云同步跨设备'],
  ]],
  ['笔记与待办', [
    ['Markdown 笔记', '支持斜杠插入、选区格式、篇内查找和大纲，提供代码高亮、Mermaid 预览、笔记互链、本机草稿恢复、回收站、批量导出和跨设备同步'],
    ['待办与提醒', '优先级 / 标签 / 子任务 / 重复任务，到点桌面弹窗与 Webhook、邮件提醒'],
    ['倒数日', '纪念日与倒数日卡片墙：封面图、剩余天数、到点提醒；走同一套 OSS 多设备同步'],
  ]],
  ['AI 创作', [
    ['小说工作台', '书架与三栏写作台，四阶段生成向导，「写整章 → 审查 → 存档」对话式闭环，参考风格库统一文风'],
    ['多场景 AI', '报告润色 / 笔记助手 / SSH 运维 / 小说写手与评审 / 热榜解读，多厂商模型连接按场景独立配置；带记忆的长会话按「AI 设置 → 会话上下文」自动压成摘要'],
  ]],
  ['运维与监控', [
    ['SSH 终端', '多会话终端支持输出搜索和专注模式。SFTP 地址栏可跳转或筛选，远端文本支持在线编辑。提供端口转发、支持上下文预览的 AI 运维助手和热键快捷终端'],
    ['网站与端口监听', 'HTTP / TCP / Ping 探测，故障防抖告警与恢复通知；本机端口占用排查'],
  ]],
  ['工具箱', [
    ['截图 OCR 与屏幕录制', '窗口快选、框选标注、取色（HEX / RGB）、离线识字、AI 翻译、钉到桌面，长截图支持自动滚动。可全屏 / 窗口 / 区域录制，录完在文件库回看、定位或移入回收站'],
    ['图片 / 视频 / 音频', '批量压缩转格式水印与 AI 增强；FFmpeg 转码裁剪；剪辑、合并、人声分离、降噪'],
    ['文档处理', 'PDF 工具集十一合一、PDF 转 CAD、内容对比（文本 / 图片 / Office / 目录）'],
    ['文件与传输', '文件库 OSS 直传与分享、手机局域网互传、电脑之间局域网直传（配对一次长期有效，重启不用重新配对）、二维码生成与识别'],
    ['文件管理', '任意目录浏览与整理：空格快速预览（图片 / 文本 / PDF / Office 提取 / 压缩包）、本地索引秒搜（名称 / 拼音 / ext:·size:·path:·内容: 语法，热键 Ctrl+Alt+F 小窗）、批量重命名与 AI 起名、重复文件 / 大文件 / 目录占用分析，删除进回收站可还原，选中一键发去图片处理 / 二维码 / 内容对比'],
    ['JSON 处理', '本地 JSON 工作台：格式化 / 压缩 / 校验（含 JSONC 注释与尾逗号）、懒加载树视图与就地改值、JSONPath 查询、YAML / CSV / TS / JSON Schema / JSONL 转换、按路径结构对比与批量处理；重复键与大整数精度会点名提醒，超大文件走本地流式处理，文件不上传'],
    ['密码管理', '主密码解锁的本地密码库：AES-256-GCM 加密保存网站 / 账号 / 密码 / 备注，支持搜索、一键复制与安全随机密码生成；数据仅存本机、不上传，忘记主密码无法恢复'],
    ['IP 工具', '内网 / 国内与国外双出口（分流可见）/ 8 站延迟 / DNS 出口，点 IP 复制（热键 Ctrl+Alt+I）'],
    ['屏幕记忆', '后台截存画面可搜「看过的任何东西」，时间追踪自动写进日报'],
    ['决策器', '抛硬币（两面文案自己写）、掷骰子（1~6 颗）、转盘（选项随填随转）；3D 动画与音效全部本地合成，不联网、不落库'],
    ['人生进度', '一年一格的点阵轴 + 今天 / 本周 / 本月 / 本年四条节奏，出生日期可按公历或农历录入，另有农历生日、退休倒计时、页头改头像昵称与一开就转暖色的「紧迫感模式」；整页一屏放得下，只读本地设置、不联网'],
  ]],
  ['效率入口', [
    ['全局热键', '主面板 H · 速记 D · 剪贴板 V · 待办 T · 截图 Shift+S · 录制 R · SSH S（均可改）'],
    ['剪贴板小窗', '右键查看大图，按选择顺序合并粘贴或存为笔记，剪贴板里的位图随笔记保存为附件'],
    ['统一收件箱', '收集截图识字、剪贴板和速记，可转成笔记、待办或日报，也可归档或删除收件记录'],
    ['后台任务中心', '查看音频、视频和 PDF 的处理进度，重试任务、下载结果或清理已结束的历史记录'],
    ['启动器 / 命令面板', 'uTools 式聚合搜索与页面直达（Ctrl+Alt+D）、全局命令面板（Ctrl+K）'],
    ['更新日志', '右上角历史图标随时打开：从 1.0 到当前版本的功能与修复按版本归档，发版后有新版本会亮红点提醒'],
    ['通知渠道', '桌面提醒弹窗、钉钉 / 飞书 / 企业微信 / Discord / Slack Webhook、SMTP 邮件'],
  ]],
];

/* 关于：版本与定位 / 功能全景，两块分开展示（更新检查与仓库链接暂下线） */
export default function AboutPage({ version }) {
  return (
    <div className="about-page page-enter">
      <PageHead
        icon={<InfoCircleOutlined />}
        title="关于"
        sub="留下每天的轨迹 · 本地优先的效率工具箱"
      />

      <div className="card">
        <div className="kv-row">
          <span className="k">当前版本</span>
          <span>v{version || '…'}</span>
        </div>
        <div className="kv-row">
          <span className="k">更新记录</span>
          <span><a className="about-link" href="#/changelog">查看完整更新日志 →</a></span>
        </div>
        <div className="kv-row">
          <span className="k">定位</span>
          <span>本地优先的日报周报 + 笔记待办 + AI 创作与运维工具箱</span>
        </div>
        <div className="kv-row">
          <span className="k">数据存储</span>
          <span>全部数据保存在本机（SQLite），不上传任何服务器</span>
        </div>
        <div className="kv-row stack">
          <div className="about-sub">不采集任何使用数据；云同步仅经你自己的 OSS 桶，密钥只存本机。</div>
        </div>
      </div>

      <div className="card">
        <div className="about-feat-title">功能全景</div>
        <div className="about-feat-grid">
          {FEATURE_GROUPS.map(([group, items]) => (
            <div key={group} className="about-feat-group">
              <div className="about-feat-group-name">{group}</div>
              <div className="about-feat-list">
                {items.map(([name, desc]) => (
                  <div key={name} className="about-feat-item">
                    <b>{name}</b>
                    <span>{desc}</span>
                  </div>
                ))}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}
