import React from 'react';
import { Typography } from 'antd';

function BrandMark({ size = 56 }) {
  return (
    <span className="brand-mark" style={{ width: size, height: size }}>
      <svg viewBox="0 0 24 24">
        <path d="M12 20h9M16.5 3.5a2.1 2.1 0 0 1 3 3L7 19l-4 1 1-4Z" />
      </svg>
    </span>
  );
}

export default function AboutPage() {
  return (
    <div style={{ maxWidth: 620, margin: '0 auto' }}>
      <div className="card">
        <div className="about-hero">
          <BrandMark />
          <Typography.Title level={3} style={{ margin: 0 }}>日报助手</Typography.Title>
          <Typography.Text type="secondary">记录每一天的成长 · v1.0.0</Typography.Text>
        </div>
        <div className="kv-row"><span className="k">定位</span><span>本地优先的日报记录 + Git 提交收集 + 网站监听一体化工具</span></div>
        <div className="kv-row"><span className="k">数据存储</span><span>全部数据保存在本机（SQLite），不上传任何服务器</span></div>
        <div className="kv-row"><span className="k">日报随手记</span><span>全局热键（默认 Ctrl+Alt+D）随时随地速记，支持主题与标签</span></div>
        <div className="kv-row"><span className="k">周边自动生成</span><span>基于记录自动汇总日报/周报，可选 LLM 润色、邮件推送</span></div>
        <div className="kv-row"><span className="k">Git 项目记录</span><span>添加本地仓库路径，每 5 分钟自动收集新提交</span></div>
        <div className="kv-row"><span className="k">网站监听</span><span>HTTP / TCP / Ping 探测，异常弹系统通知、Webhook、邮件</span></div>
        <div className="kv-row"><span className="k">桌面端</span><span>原生窗口 + 托盘常驻，关闭窗口不退出</span></div>
      </div>
    </div>
  );
}
