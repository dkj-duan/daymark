import React from 'react';
import {
  PictureOutlined, VideoCameraOutlined, DiffOutlined, ApiOutlined,
  CloudUploadOutlined,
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
    hash: '#/compare',
    icon: <DiffOutlined />,
    tone: 'green',
    title: '内容对比',
    desc: '文本与 docx / xlsx / pptx / pdf 逐行对比，图片差异三视图',
  },
  {
    hash: '#/ports',
    icon: <ApiOutlined />,
    tone: 'amber',
    title: '端口监听',
    desc: '本机 TCP LISTEN 一键扫描，找到占用端口的进程并结束它',
  },
  {
    hash: '#/upload',
    icon: <CloudUploadOutlined />,
    tone: 'cyan',
    title: '文件上传',
    desc: '大文件直传你自己的阿里云 OSS 桶，自动分片，完成后生成分享链接',
  },
];

export default function ToolboxPage({ go }) {
  return (
    <div className="page-toolbox">
      <div className="tb-head">
        <h3>工具箱</h3>
        <span className="tb-sub">低频工具集中收纳 · 点击卡片进入</span>
      </div>
      <div className="tb-grid">
        {TOOLS.map((t) => (
          <button key={t.hash} type="button"
            className={`tb-card tone-${t.tone}`}
            onClick={() => go(`${t.hash}?from=toolbox`)}>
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
