import React from 'react';
import { WifiOutlined } from '@ant-design/icons';
import PageHead from '../components/PageHead.jsx';
import IpPanel from '../components/IpPanel.jsx';
import '../styles/ip.css';

/** IP 工具主页面：内网 / 公网归属 / 站点延迟 / DNS 出口。 */
export default function IpPage() {
  return (
    <div className="page-screen ip-page">
      <PageHead
        icon={<WifiOutlined />}
        title="IP 工具"
        sub="内网 · 公网归属 · 站点延迟 · DNS 出口（点击 IP 一键复制）"
      />
      <IpPanel />
    </div>
  );
}
