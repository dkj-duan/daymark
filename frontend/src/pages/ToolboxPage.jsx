import React from 'react';
import {
  PictureOutlined, VideoCameraOutlined, DiffOutlined, ApiOutlined,
  CloudUploadOutlined, CameraOutlined, VideoCameraAddOutlined, HistoryOutlined,
  PartitionOutlined, FilePdfOutlined, QrcodeOutlined, AudioOutlined, MobileOutlined,
  SnippetsOutlined, WifiOutlined, ToolOutlined, FolderOpenOutlined, AimOutlined, CalendarOutlined,
  HourglassOutlined, CodeOutlined, LockOutlined,
} from '@ant-design/icons';
import PageHead from '../components/PageHead.jsx';
import '../styles/toolbox.css';

/* 按用途分组（与侧栏四段心智呼应）：组内顺序 = 使用频率直觉序 */
const GROUPS = [
  ['记录与捕捉', [
    {
      hash: '#/countdown',
      icon: <CalendarOutlined />, tone: 'amber',
      title: '倒数日',
      desc: '纪念日与倒数日卡片墙：封面、剩余天数、到点提醒，跨设备经 OSS 同步',
    },
    {
      hash: '#/clipboard',
      icon: <SnippetsOutlined />, tone: 'blue',
      title: '剪贴板历史',
      desc: '文字 / 图片 / 文件全在这，热键 Ctrl+Alt+V 小窗更快，支持置顶与全量搜索',
    },
    {
      hash: '#/passwords',
      icon: <LockOutlined />, tone: 'indigo',
      title: '密码管理',
      desc: '主密码解锁，AES-256-GCM 本地加密保存网站账号与密码；支持搜索、复制、生成强密码，仅存本机',
    },
    {
      hash: '#/screenshot',
      icon: <CameraOutlined />, tone: 'rose',
      title: '截图 OCR',
      desc: '框选标注、离线识字一键复制，截图可钉到桌面置顶',
    },
    {
      hash: '#/record',
      icon: <VideoCameraAddOutlined />, tone: 'indigo',
      title: '屏幕录制',
      desc: '全屏 / 多屏 / 框选区域，倒计时与悬浮条控制，输出 H.264 MP4',
    },
    {
      hash: '#/memory',
      icon: <HistoryOutlined />, tone: 'blue',
      title: '屏幕记忆',
      desc: '后台截存画面可搜「看过的任何东西」，时间追踪自动写进日报',
    },
  ]],
  ['媒体处理', [
    {
      hash: '#/images',
      icon: <PictureOutlined />, tone: 'blue',
      title: '图片处理',
      desc: '批量压缩 / 转格式 / 水印 / 合并，AI 去水印、物体消除、旧照修复',
    },
    {
      hash: '#/videos',
      icon: <VideoCameraOutlined />, tone: 'purple',
      title: '视频处理',
      desc: '压缩、裁剪、转格式、封面、GIF、音频提取、抽帧（需 FFmpeg）',
    },
    {
      hash: '#/audio',
      icon: <AudioOutlined />, tone: 'indigo',
      title: '音频处理',
      desc: '人声分离、降噪、剪辑合并、均衡器、转码导出（需 FFmpeg）',
    },
  ]],
  ['文档与对比', [
    {
      hash: '#/compare',
      icon: <DiffOutlined />, tone: 'green',
      title: '内容对比',
      desc: '文本 / 图片 / Office / PDF 逐行对比，目录树对比找差异文件',
    },
    {
      hash: '#/pdftools',
      icon: <FilePdfOutlined />, tone: 'red',
      title: 'PDF 工具集',
      desc: '合并、拆分、压缩、转图片、提取文字、加密解密，全程本地处理',
    },
    {
      hash: '#/pdf2cad',
      icon: <PartitionOutlined />, tone: 'rose',
      title: 'PDF 转 CAD',
      desc: '矢量图纸还原可编辑 DXF：圆弧微米级拟合、文字与图层线型保留',
    },
    {
      hash: '#/files',
      icon: <FolderOpenOutlined />, tone: 'blue',
      title: '文件管理',
      desc: '任意目录浏览整理，空格快速预览，索引秒搜（Ctrl+Alt+F），批量重命名与空间分析，删除进回收站',
    },
    {
      hash: '#/json',
      icon: <CodeOutlined />, tone: 'teal',
      title: 'JSON 处理',
      desc: '格式化 / 压缩 / 校验、树视图编辑、JSONPath 查询、YAML / CSV / TS / Schema 转换、结构对比与批量处理，全程本地',
    },
  ]],
  ['网络与传输', [
    {
      hash: '#/ports',
      icon: <ApiOutlined />, tone: 'amber',
      title: '端口监听',
      desc: '本机 TCP LISTEN 一键扫描，找到占用端口的进程并结束它',
    },
    {
      hash: '#/ip',
      icon: <WifiOutlined />, tone: 'cyan',
      title: 'IP 工具',
      desc: '内网 / 国内外双出口 / 站点延迟 / DNS 出口，点 IP 复制（Ctrl+Alt+I）',
    },
    {
      hash: '#/mshare',
      icon: <MobileOutlined />, tone: 'indigo',
      title: '手机传文件',
      desc: '扫码手机浏览器直传，局域网直连不经云端',
    },
    {
      hash: '#/qr',
      icon: <QrcodeOutlined />, tone: 'teal',
      title: '二维码',
      desc: '链接 / 文本生成二维码；图片、拖放或截图粘贴识别内容',
    },
    {
      hash: '#/upload',
      icon: <CloudUploadOutlined />, tone: 'cyan',
      title: '文件上传',
      desc: '大文件直传你自己的阿里云 OSS，分片上传并生成分享链接',
    },
  ]],
  ['趣味与决策', [
    {
      hash: '#/life',
      icon: <HourglassOutlined />, tone: 'teal',
      title: '人生进度',
      desc: '一年一格的点阵轴 + 今天 / 本周 / 本月 / 本年，生日可按农历录入，还有退休倒计时与「紧迫感模式」，纯本地不联网',
    },
    {
      hash: '#/decision',
      icon: <AimOutlined />, tone: 'purple',
      title: '决策器',
      desc: '抛硬币 / 掷骰子 / 转盘：硬币两面能自己写字，转盘选项随填随转，纯本地不联网',
    },
  ]],
];

export default function ToolboxPage({ go }) {
  return (
    <div className="page-toolbox">
      <PageHead
        icon={<ToolOutlined />}
        title="工具箱"
        sub="按用途分组 · 点击进入"
      />
      {/* 页头固定，只让分组区域滚动（与其他工具页一致） */}
      <div className="tb-scroll">
      {GROUPS.map(([group, tools]) => (
        <section key={group} className="tb-group">
          <div className="tb-group-head">
            <span className="tb-group-title">{group}</span>
            <span className="tb-group-count">{tools.length}</span>
          </div>
          <div className="tb-grid">
            {tools.map((t) => (
              <button
                key={t.hash}
                type="button"
                className="tb-card"
                onClick={() => go(`${t.hash}${t.hash.includes('?') ? '&' : '?'}from=toolbox`)}
              >
                <span className={`tb-icon ${t.tone}`}>{t.icon}</span>
                <span className="tb-body">
                  <span className="tb-title">{t.title}</span>
                  <span className="tb-desc" title={t.desc}>{t.desc}</span>
                </span>
                <span className="tb-arrow" aria-hidden>›</span>
              </button>
            ))}
          </div>
        </section>
      ))}
      </div>
    </div>
  );
}
