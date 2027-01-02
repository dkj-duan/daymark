import React from 'react';
import {
  CodeOutlined, LockOutlined, MobileOutlined, QrcodeOutlined,
  RadarChartOutlined, ShareAltOutlined, WifiOutlined,
} from '@ant-design/icons';
import PageHead from '../PageHead.jsx';
import {
  Bar, bars, Box, Col, FormFields, IconTile, KvRows,
  PanelHeader, Row, TextLines,
} from './primitives.jsx';

export function ProxyRouteSkeleton() {
  const pills = [44, 72, 52, 42, 42, 52, 72, 48, 52];
  let vertical = false;
  try { vertical = localStorage.getItem('vigil_proxy_layout') === 'bottom'; } catch { vertical = false; }
  const inspSize = window.innerWidth >= 1400 ? 520 : 460;
  return (
    <div className="page px-page">
      <PageHead
        className="px-page-head" icon={<RadarChartOutlined />} title="网络抓包"
        sub={<Bar width={236} height={13} />}
        acts={bars([64, 64, 64, 64, 28, 28, 28, 88])}
      />
      <div className="px-filterbar">
        <Bar width={26} height={26} radius={6} />
        <Bar width={252} height={30} radius={8} />
        <div className="px-filter-pills">
          {pills.map((w, i) => <Bar key={i} width={w} height={24} radius={8} />)}
        </div>
        <span className="rp-spacer" />
        <Bar width={100} height={28} radius={8} />
        <Bar width={102} height={28} radius={8} />
        <Bar width={26} height={26} radius={6} />
      </div>
      <div className="px-workbench">
        <aside className="px-sidebar">
          <div className="px-sidebar-tabs"><Bar width="100%" height={26} radius={6} /></div>
          <div className="px-sidebar-list">
            <Col gap={6} style={{ padding: 8 }}>
              {Array.from({ length: 10 }, (_, i) => <Bar key={i} width={`${78 - (i % 3) * 12}%`} height={26} radius={6} />)}
            </Col>
          </div>
        </aside>
        <div className={`px-main-split ${vertical ? 'vertical' : ''}`}>
          <div className="px-list-pane">
            <div className="px-table-scroll rp-px-body">
              <div className="rp-px-grid">{[16, 28, 28, 44, 120, 40, 30, 32].map((w, i) => <Bar key={i} width={w} height={11} />)}</div>
              {Array.from({ length: 12 }, (_, r) => (
                <div className="rp-px-grid" key={r}>
                  <Bar width={14} height={14} radius={4} />
                  <Bar width={28} height={11} />
                  <Bar width={24} height={11} />
                  <Bar width={48} height={11} />
                  <Bar width="86%" height={12} />
                  <Bar width={40} height={11} />
                  <Bar width={26} height={11} />
                  <Bar width={28} height={11} />
                </div>
              ))}
            </div>
            <div className="px-statusbar"><Bar width={220} height={11} /></div>
          </div>
          <aside className="px-inspector rp-inspector-fixed"
            style={vertical ? { width: '100%', height: inspSize } : { width: inspSize }}>
            <div className="rp-detail-content">
              <Bar width={140} height={14} />
              <KvRows count={5} gap={14} />
              <Box height={140} radius={10} />
              <TextLines widths={['90%', '74%', '86%']} />
            </div>
          </aside>
        </div>
      </div>
    </div>
  );
}

export function QrRouteSkeleton() {
  return (
    <div className="page qr-screen">
      <PageHead
        icon={<QrcodeOutlined />} title="二维码"
        sub="文本 / 链接 / Wi-Fi 生成二维码图片 · 图片、拖放或截图粘贴识别内容"
        stats={<><Bar width={72} height={24} radius={999} /><Bar width={72} height={24} radius={999} /></>}
        tools={<Bar width={168} height={40} radius={12} />}
      />
      <div className="qr-work">
        <div className="card qr-input">
          <div className="qr-card-head"><Bar width={96} height={14} /></div>
          <Row gap={8}>{bars([86, 74], 30, 8)}</Row>
          <div className="qr-textarea rp-compare-editor">
            <TextLines widths={['94%', '88%', '72%']} height={13} gap={12} />
          </div>
          <div className="qr-params">
            <Row gap={8} style={{ flex: 1 }}>{bars([64, 64, 84, 76], 30, 8)}</Row>
            <Bar width={110} height={32} radius={8} />
          </div>
        </div>
        <div className="card qr-preview">
          <div className="qr-card-head"><Bar width={48} height={14} /></div>
          <div className="qr-empty">
            <Col gap={12} style={{ alignItems: 'center' }}>
              <Box width={148} height={148} radius={16} />
              <Bar width={160} height={12} />
            </Col>
          </div>
        </div>
      </div>
      <div className="qr-dock">
        <Row gap={8} style={{ width: '100%' }}>
          <Bar width={420} height={32} radius={8} style={{ maxWidth: '55%' }} />
          <Bar width={88} height={32} radius={8} />
          <span className="rp-spacer" />
          <Bar width={112} height={32} radius={8} />
        </Row>
      </div>
    </div>
  );
}

export function JsonRouteSkeleton() {
  return (
    <div className="page json-screen">
      <PageHead
        icon={<CodeOutlined />} title="JSON 处理"
        sub="格式化 · 查询 · 转换 · 结构对比 · 全程本地"
        stats={<Bar width={180} height={12} />}
        tools={<Bar width={252} height={30} radius={999} />}
        acts={bars([64, 96])}
      />
      <div className="json-work">
        <div className="json-emptybar">
          <Row gap={8} style={{ width: '100%' }}>
            <Bar width={200} height={12} />
            <span className="rp-spacer" />
            <Row gap={6}>{bars([68, 76, 60], 24, 999)}</Row>
          </Row>
        </div>
        <div className="json-body">
          <section className="json-editor-pane">
            <div className="rp-compare-editor" style={{ padding: 16 }}>
              <TextLines widths={['42%', '56%', '68%', '64%', '48%', '36%', '52%', '62%', '44%', '30%', '38%', '22%']} height={13} gap={14} />
            </div>
          </section>
        </div>
        <div className="json-status">
          <Row gap={8} style={{ width: '100%' }}>
            <Bar width={90} height={11} />
            <span className="rp-spacer" />
            <Bar width={72} height={11} />
          </Row>
        </div>
      </div>
    </div>
  );
}

export function DevToolsRouteSkeleton() {
  const pane = (mono) => (
    <section className="dt-pane">
      <div className="dt-pane-head">
        <Bar width={92} height={13} />
        <Bar width={52} height={26} radius={6} />
      </div>
      <div className={`dt-textarea rp-compare-editor${mono ? ' rp-mono-bg' : ''}`}>
        <TextLines widths={['96%', '88%', '92%', '76%', '84%', '64%', '90%', '72%', '80%', '54%']} height={13} gap={13} />
      </div>
    </section>
  );
  return (
    <div className="page page-tool devtools-page">
      <PageHead
        icon={<CodeOutlined />} title="开发者离线工具台"
        sub="编解码、JWT 解析、正则高亮、Cron 翻译、哈希与密钥 / 色值转换 — 全程纯本地运行，零联网泄密风险"
        tools={<Bar width={470} height={34} radius={999} />}
      />
      <div className="dt-stage">
        <div className="dt-panel">
          <div className="dt-toolbar">
            <Row gap={6}>{bars([60, 56, 68, 76], 30, 999)}</Row>
            <Row gap={8}>{bars([44, 84, 56], 28, 8)}</Row>
          </div>
          <div className="dt-split-2">
            {pane(false)}
            <Box width={36} height={36} radius={999} style={{ alignSelf: 'center' }} />
            {pane(true)}
          </div>
        </div>
      </div>
    </div>
  );
}

export function IpRouteSkeleton() {
  return (
    <div className="page-screen ip-page">
      <PageHead
        icon={<WifiOutlined />} title="IP 工具"
        sub="内网 · 公网归属 · 站点延迟 · DNS 出口（点击 IP 一键复制）"
      />
      <div className="ip-panel">
        <section className="card ip-hero">
          <div className="ip-hero-head">
            <Bar width={76} height={13} />
            <Bar width={64} height={28} radius={8} />
          </div>
          <Row gap={12} style={{ marginTop: 12 }}>
            <Bar width={190} height={28} />
            <Bar width={64} height={30} radius={8} />
            <Bar width={220} height={12} style={{ marginLeft: 12 }} />
          </Row>
        </section>
        <section className="card ip-card">
          <div className="ip-card-head"><Bar width={72} height={13} /></div>
          <Col gap={10}>
            {[0, 1].map((i) => (
              <div className="ip-row" key={i}>
                <Row gap={10} style={{ width: '100%' }}><Bar width={64} height={22} radius={6} /><Bar width={160} height={14} /><span className="rp-spacer" /><Bar width={48} height={24} radius={6} /></Row>
              </div>
            ))}
          </Col>
        </section>
        <section className="card ip-card">
          <div className="ip-card-head"><Bar width={72} height={13} /></div>
          <div className="ip-lat-grid">
            {Array.from({ length: 8 }, (_, i) => <Box key={i} height={42} radius={8} />)}
          </div>
        </section>
        <section className="card ip-card">
          <div className="ip-card-head"><Bar width={72} height={13} /></div>
          <div className="ip-row">
            <Row gap={10} style={{ width: '100%' }}><Bar width={72} height={22} radius={6} /><Bar width={150} height={14} /><span className="rp-spacer" /><Bar width={48} height={24} radius={6} /></Row>
          </div>
        </section>
      </div>
    </div>
  );
}

export function LanRouteSkeleton() {
  return (
    <div className="page ln-screen">
      <PageHead
        icon={<ShareAltOutlined />} title="局域网传输"
        sub="同一网络下把文件直接推给另一台电脑，全程不经过云端"
        acts={<Row gap={10}><Bar width={32} height={28} radius={8} /><Bar width={116} height={28} radius={999} /></Row>}
      />
      <div className="ln-body">
        <div className="ln-strip">
          <div className="ln-strip-head">
            <Row gap={12} style={{ width: '100%' }}><Bar width={40} height={13} /><span className="rp-spacer" /><Bar width={260} height={12} /></Row>
          </div>
          <div className="ln-tiles">
            <div className="rp-ln-tile">
              <Bar width={96} height={13} />
              <Bar width={132} height={11} />
              <Bar width={80} height={11} />
            </div>
            <div className="rp-ln-tile is-add"><Bar width={76} height={13} /></div>
          </div>
        </div>
        <div className="ln-main">
          <section className="ln-card ln-send">
            <div className="ln-card-label"><Bar width={72} height={13} /></div>
            <div className="ln-drop">
              <IconTile size={44} radius={12} />
              <Bar width={150} height={15} />
              <Bar width={220} height={12} />
              <Bar width={112} height={34} radius={8} style={{ marginTop: 6 }} />
            </div>
            <div className="ln-inbox-bar"><Bar width={220} height={12} /></div>
          </section>
          <section className="ln-card ln-log">
            <div className="ln-card-label"><Bar width={96} height={13} /></div>
            <Bar width={196} height={30} radius={999} />
            <Col gap={12} style={{ marginTop: 4 }}>
              {[0, 1, 2, 3, 4].map((i) => (
                <Row key={i} gap={10}><Bar width={54} height={22} radius={6} /><Bar width={`${60 - i * 6}%`} height={12} /></Row>
              ))}
            </Col>
          </section>
        </div>
      </div>
    </div>
  );
}

export function MShareRouteSkeleton() {
  return (
    <div className="page ms-screen">
      <PageHead
        icon={<MobileOutlined />} title="手机传文件" sub="局域网扫码直连 · 文件与剪贴板双向同步，不经云端"
        stats={<Bar width={73} height={28} radius={999} />}
        acts={<Bar width={128} height={32} radius={8} />}
      />
      <div className="ms-workbench">
        <aside className="ms-rail">
          <div className="ms-rail-mode">
            {bars(['100%', '100%'], 30, 7)}
          </div>
          <div className="ms-app-rail ms-scroll">
            <div className="ms-app-svc">
              <Col gap={6}>
                <Bar width={104} height={13} />
                <Bar width={178} height={11} />
              </Col>
              <Bar width={28} height={16} radius={999} />
            </div>
            <div className="ms-app-cta">
              <Bar height={32} radius={8} />
              <Col gap={4} style={{ alignItems: 'center' }}>
                <Bar width="94%" height={12} />
                <Bar width="38%" height={12} />
              </Col>
            </div>
            <div className="ms-dev-section">
              <div className="ms-dev-head">
                <Bar width={94} height={13} />
                <Bar width={24} height={24} radius={6} />
              </div>
              <div className="ms-dev-empty"><Bar width="83%" height={12} /></div>
            </div>
            <div className="ms-dev-section" style={{ marginTop: 12 }}>
              <Bar width={142} height={14} />
              <Row gap={6}>
                <Bar height={24} radius={6} />
                <Bar width={50} height={24} radius={6} />
              </Row>
            </div>
          </div>
          <div className="ms-net-box">
            <div className="ms-net-row">{bars([48, 144], 14)}</div>
            <div className="ms-fw-row">
              <Bar width={138} height={12} />
              <Bar width={100} height={24} radius={6} />
            </div>
          </div>
        </aside>
        <section className="ms-stage">
          <div className="ms-stage-head">
            <div className="ms-tabs">{bars([98, 98, 74], 30, 7)}</div>
            <div className="ms-stage-acts">{bars([24, 24, 84], 24, 6)}</div>
          </div>
          <div className="ms-pane">
            <div className="ms-empty">
              <IconTile size={28} radius={6} />
              <Bar width={112} height={16} />
              <Bar width={320} height={13} style={{ maxWidth: '100%' }} />
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}

export function PasswordsRouteSkeleton() {
  return (
    <div className="page pw-screen">
      <PageHead
        icon={<LockOutlined />} title="密码管理"
        sub="主密码解锁 · AES-256-GCM 本地加密 · 支持两步验证（2FA）"
        acts={<Bar width={70} height={28} radius={999} />}
      />
      <div className="pw-auth-wrap">
        <div className="pw-auth card">
          <div className="pw-auth-ico"><Bar width={24} height={24} radius={6} /></div>
          <Bar width={124} height={20} style={{ marginTop: 4 }} />
          <Bar width={280} height={12} />
          <div className="pw-auth-form">
            <Bar width="100%" height={40} radius={8} />
            <Bar width="100%" height={40} radius={8} />
          </div>
          <Bar width={190} height={11} className="rp-auth-foot-bar" />
        </div>
      </div>
    </div>
  );
}
