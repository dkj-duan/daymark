import React, { useEffect, useRef } from 'react';
import {
  PictureOutlined, VideoCameraOutlined, DiffOutlined, ApiOutlined,
  CloudUploadOutlined, CameraOutlined, VideoCameraAddOutlined, HistoryOutlined,
  PartitionOutlined, FilePdfOutlined, QrcodeOutlined, AudioOutlined, MobileOutlined,
} from '@ant-design/icons';
import '../styles/toolbox.css';

const TOOLS = [
  {
    hash: '#/images',
    icon: <PictureOutlined />,
    tone: 'blue',
    title: '图片处理',
    desc: '批量压缩、转格式、水印、合并；AI 去水印、物体消除、旧照修复、人像抠图',
  },
  {
    hash: '#/videos',
    icon: <VideoCameraOutlined />,
    tone: 'purple',
    title: '视频处理',
    desc: '压缩、时长/画面裁剪、转格式、封面、GIF、音频提取、抽帧（需 FFmpeg）',
  },
  {
    hash: '#/audio',
    icon: <AudioOutlined />,
    tone: 'indigo',
    title: '音频处理',
    desc: '人声伴奏分离、降噪、分段裁剪、合并、渐变音量、均衡器、转码导出（需 FFmpeg）',
  },
  {
    hash: '#/compare',
    icon: <DiffOutlined />,
    tone: 'green',
    title: '内容对比',
    desc: '文本与 docx / xlsx / pptx / pdf 逐行对比，图片差异三视图，目录树对比找差异文件',
  },
  {
    hash: '#/ports',
    icon: <ApiOutlined />,
    tone: 'amber',
    title: '端口监听',
    desc: '本机 TCP LISTEN 一键扫描，找到占用端口的进程并结束它',
  },
  {
    hash: '#/screenshot',
    icon: <CameraOutlined />,
    tone: 'rose',
    title: '截图 OCR',
    desc: '截屏或选图识别文字，一键复制；截图可钉到桌面置顶',
  },
  {
    hash: '#/record',
    icon: <VideoCameraAddOutlined />,
    tone: 'indigo',
    title: '屏幕录制',
    desc: '全屏 / 多屏 / 框选区域，倒计时与悬浮条控制，H.264 MP4',
  },
  {
    hash: '#/memory',
    icon: <HistoryOutlined />,
    tone: 'blue',
    title: '屏幕记忆',
    desc: '后台截存画面并识别文字，搜索你看过的任何东西；时间分布统计每天用在哪',
  },
  {
    hash: '#/pdf2cad',
    icon: <PartitionOutlined />,
    tone: 'rose',
    title: 'PDF 转 CAD',
    desc: '矢量 PDF 图纸还原为可编辑 DXF：圆弧拟合微米级精度、文字可编辑、图层线型保留',
  },
  {
    hash: '#/pdftools',
    icon: <FilePdfOutlined />,
    tone: 'red',
    title: 'PDF 工具集',
    desc: '合并、拆分、压缩、转图片、提取文字、加密解密，全程本地处理',
  },
  {
    hash: '#/qr',
    icon: <QrcodeOutlined />,
    tone: 'teal',
    title: '二维码',
    desc: '链接 / 文本生成二维码图片；图片、拖放或截图粘贴识别二维码内容',
  },
  {
    hash: '#/mshare',
    icon: <MobileOutlined />,
    tone: 'indigo',
    title: '手机传文件',
    desc: '扫码手机浏览器直传：电脑与手机互传文件，局域网直连不经云端',
  },
  {
    hash: '#/upload',
    icon: <CloudUploadOutlined />,
    tone: 'cyan',
    title: '文件上传',
    desc: '大文件直传你自己的阿里云 OSS 桶，自动分片，完成后生成分享链接',
  },
];

// 滚动记忆：进工具页再返回时回到离开的位置（模块级变量跨重挂载存活）
let savedToolboxScroll = 0;

export default function ToolboxPage({ go }) {
  const rootRef = useRef(null);

  useEffect(() => {
    const el = rootRef.current;
    if (!el) return undefined;
    el.scrollTop = savedToolboxScroll;   // 返回时恢复
    const onScroll = () => { savedToolboxScroll = el.scrollTop; };
    el.addEventListener('scroll', onScroll, { passive: true });
    return () => {
      el.removeEventListener('scroll', onScroll);
      savedToolboxScroll = el.scrollTop;   // 卸载时兜底保存
    };
  }, []);

  return (
    <div className="page-toolbox" ref={rootRef}>
      <div className="tb-head">
        <h3>工具箱</h3>
        <span className="tb-sub">低频工具集中收纳 · 点击卡片进入</span>
      </div>
      <div className="tb-grid">
        {TOOLS.map((t) => (
          <button key={t.hash} type="button"
            className={`tb-card tone-${t.tone}`}
            onMouseMove={(e) => {
              /* 3D 倾斜跟随指针（Bencho「Tilt card」语言）：角度写进
                 CSS 变量，样式表统一取用；减少动效偏好下不动 */
              if (window.matchMedia?.('(prefers-reduced-motion: reduce)').matches) return;
              const r = e.currentTarget.getBoundingClientRect();
              const px = (e.clientX - r.left) / r.width - 0.5;
              const py = (e.clientY - r.top) / r.height - 0.5;
              e.currentTarget.style.setProperty('--rx', `${(-py * 5).toFixed(2)}deg`);
              e.currentTarget.style.setProperty('--ry', `${(px * 7).toFixed(2)}deg`);
            }}
            onMouseLeave={(e) => {
              e.currentTarget.style.setProperty('--rx', '0deg');
              e.currentTarget.style.setProperty('--ry', '0deg');
            }}
            onClick={() => go(`${t.hash}${t.hash.includes('?') ? '&' : '?'}from=toolbox`)}>
            <span className={`tb-icon ${t.tone}`}>{t.icon}</span>
            <span className="tb-title">{t.title}</span>
            <span className="tb-desc">{t.desc}</span>
            <span className="tb-go">进入 <span className="arrow">→</span></span>
          </button>
        ))}
      </div>
    </div>
  );
}
