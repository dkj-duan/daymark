import React from 'react';

export function Bar({ width = '100%', height = 12, radius, style, className = '' }) {
  return (
    <span
      className={`route-placeholder-line${className ? ` ${className}` : ''}`}
      style={{ width, height, ...(radius != null ? { borderRadius: radius } : {}), ...style }}
    />
  );
}

export function bars(widths, height = 32, radius) {
  return widths.map((w, i) => <Bar key={i} width={w} height={height} radius={radius} />);
}

export function Box({ width, height, radius = 10, className = '', style, children }) {
  return (
    <div
      className={`rp-box${className ? ` ${className}` : ''}`}
      style={{ width, height, ...(radius != null ? { borderRadius: radius } : {}), ...style }}
    >
      {children}
    </div>
  );
}

export function Row({ gap = 8, className = '', style, children }) {
  return (
    <div className={`rp-row${className ? ` ${className}` : ''}`} style={{ gap, ...style }}>
      {children}
    </div>
  );
}

export function Col({ gap = 8, className = '', style, children }) {
  return (
    <div className={`rp-col${className ? ` ${className}` : ''}`} style={{ gap, ...style }}>
      {children}
    </div>
  );
}

export function IconTile({ size = 38, radius = 10, style }) {
  return <Box width={size} height={size} radius={radius} className="rp-tile" style={style} />;
}

export function ListRow({ icon = 34, titleW = '62%', subW = '88%', tailW = 48, height, className = '' }) {
  return (
    <div className={`rw-row${className ? ` ${className}` : ''}`} style={height ? { minHeight: height } : undefined}>
      <IconTile size={icon} radius={10} />
      <div className="rw-row-main">
        <Bar width={titleW} height={13} />
        <Bar width={subW} height={11} />
      </div>
      <Bar width={tailW} height={20} radius={6} />
    </div>
  );
}

export function GenericRows({ count = 7, icon = 34, tailW = 56 }) {
  const widths = ['68%', '54%', '76%', '61%', '72%', '50%', '66%', '58%', '74%'];
  return Array.from({ length: count }, (_, i) => (
    <ListRow key={i} icon={icon} titleW={widths[i % widths.length]} subW="86%" tailW={tailW} />
  ));
}

export function TextLines({ widths = ['92%', '100%', '78%'], height = 13, gap = 9 }) {
  return (
    <Col gap={gap}>
      {widths.map((w, i) => <Bar key={i} width={w} height={height} />)}
    </Col>
  );
}

export function KvRows({ count = 4, gap = 14 }) {
  return (
    <Col gap={gap}>
      {Array.from({ length: count }, (_, i) => (
        <Row key={i} gap={12} style={{ justifyContent: 'space-between' }}>
          <Bar width={64 + (i % 3) * 12} height={12} />
          <Bar width={110 + (i % 2) * 30} height={12} />
        </Row>
      ))}
    </Col>
  );
}

export function FormFields({ count = 3, height = 34 }) {
  return (
    <Col gap={16}>
      {Array.from({ length: count }, (_, i) => (
        <Col key={i} gap={8}>
          <Bar width={64 + (i % 2) * 20} height={12} />
          <Bar width="100%" height={height} radius={8} />
        </Col>
      ))}
    </Col>
  );
}

export function PanelHeader({ titleW = 96, extraW = 0 }) {
  return (
    <div className="rp-panel-head">
      <Bar width={titleW} height={14} />
      {extraW ? <Bar width={extraW} height={28} radius={8} /> : null}
    </div>
  );
}

export function DetailPaneBody({ kind = 'doc' }) {
  return (
    <div className="rp-detail-body">
      <div className="rp-detail-head">
        <Row gap={10} style={{ justifyContent: 'space-between' }}>
          <Bar width={220} height={20} />
          <Row gap={8}>{bars([76, 88, 32], 30, 8)}</Row>
        </Row>
        <Bar width={340} height={12} style={{ marginTop: 12 }} />
        <Row gap={6} style={{ marginTop: 12 }}>{bars([64, 56, 72, 60], 22, 999)}</Row>
      </div>
      <div className="rp-detail-content">
        {kind === 'task' ? (
          <>
            <Box height={88} radius={12} />
            <KvRows count={4} gap={16} />
            <Box height={140} radius={12} />
          </>
        ) : (
          <>
            <Bar width={140} height={14} />
            <TextLines widths={['96%', '88%', '100%', '72%']} height={13} gap={10} />
            <Box height={120} radius={12} />
            <TextLines widths={['84%', '94%']} height={13} />
          </>
        )}
      </div>
    </div>
  );
}

export function DropPrompt({ iconSize = 48, width = 420, dashed = false }) {
  return (
    <div className={`rp-drop${dashed ? ' is-dashed' : ''}`} style={{ maxWidth: width }}>
      <IconTile size={iconSize} radius={14} />
      <Bar width={170} height={15} style={{ margin: '4px auto 0' }} />
      <Bar width={240} height={12} style={{ margin: '0 auto' }} />
      <Bar width={120} height={34} radius={8} style={{ margin: '8px auto 0' }} />
    </div>
  );
}

export function InspectorBody({ fields = 4, footer = true }) {
  return (
    <>
      <div className="rp-ins-head"><Bar width={96} height={14} /></div>
      <div className="rp-ins-presets"><Row gap={6}>{bars([56, 64, 52], 24, 999)}</Row></div>
      <div className="rp-ins-body"><FormFields count={fields} height={32} /></div>
      {footer && (
        <div className="rp-ins-foot">
          <Bar width="100%" height={36} radius={8} />
          <Bar width="100%" height={32} radius={8} />
          <Bar width="100%" height={36} radius={8} />
        </div>
      )}
    </>
  );
}
