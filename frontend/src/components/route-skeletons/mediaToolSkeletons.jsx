import React from 'react';
import {
  AudioOutlined, CameraOutlined, CloudUploadOutlined, DiffOutlined,
  FilePdfOutlined, FolderOpenOutlined, PictureOutlined, VideoCameraOutlined,
} from '@ant-design/icons';
import PageHead from '../PageHead.jsx';
import {
  Bar, bars, Box, Col, FormFields, IconTile,
  InspectorBody, PanelHeader, Row, TextLines,
} from './primitives.jsx';

function preference(key) {
  try { return localStorage.getItem(key); }
  catch { return null; }
}

export function ImagesRouteSkeleton() {
  return (
    <div className="img-tools-screen img-v2">
      <PageHead
        icon={<PictureOutlined />} title="图片处理"
        sub="非破坏式链式处理 · 本地执行 · 应用后可撤回、对比原图再统一保存"
        acts={bars([64, 64, 108])}
        tools={<Bar width={214} height={31} radius={10} />}
      />
      <div className="img-subbar">
        <div className="img-subtools">
          <Row gap={4}>{bars([86, 88, 84, 68, 90, 86, 82, 82], 28, 999)}</Row>
        </div>
      </div>
      <div className="img-workbench">
        <section className="img-stage-col">
          <div className="img-tools-preview-stage">
            <div className="img-tools-drop">
              <IconTile size={44} radius={12} style={{ margin: '0 auto 10px' }} />
              <Bar width={180} height={15} style={{ margin: '0 auto 8px' }} />
              <Bar width={112} height={34} radius={8} style={{ margin: '6px auto 0' }} />
            </div>
          </div>
        </section>
        <aside className="img-inspector">
          <InspectorBody fields={4} />
        </aside>
      </div>
    </div>
  );
}

export function VideosRouteSkeleton() {
  return (
    <div className="vid-tools-screen vid-v2">
      <PageHead
        icon={<VideoCameraOutlined />} title="视频处理"
        sub="批量视频处理 · 本地 FFmpeg 执行 · 数据不出本机"
        acts={bars([150, 108])}
        tools={<Bar width={172} height={31} radius={10} />}
      />
      <div className="vid-subbar">
        <div className="vid-subtools">
          <Row gap={4}>{bars([82, 84, 82, 84, 82, 82, 78], 28, 999)}</Row>
        </div>
      </div>
      <div className="vid-workbench">
        <section className="vid-stage-col">
          <div className="vid-tools-preview-stage">
            <div className="vid-tools-drop">
              <Bar width={150} height={15} style={{ margin: '0 auto 10px' }} />
              <Bar width={112} height={34} radius={8} style={{ margin: '0 auto' }} />
            </div>
          </div>
        </section>
        <aside className="vid-inspector">
          <InspectorBody fields={4} />
        </aside>
      </div>
    </div>
  );
}

export function AudioRouteSkeleton() {
  return (
    <div className="page aud-screen">
      <PageHead
        icon={<AudioOutlined />} title="音频处理"
        sub="波形编辑、人声伴奏分离、降噪、响度标准化、多轨混音与批量转码"
        acts={bars([100, 145])}
        tools={<Bar width={530} height={31} radius={10} />}
      />
      <div className="aud-workbench">
        <div className="aud-stage">
          <div className="aud-empty">
            <IconTile size={48} radius={14} />
            <Bar width={190} height={15} />
            <Bar width={118} height={36} radius={8} />
            <Bar width={230} height={11} />
          </div>
        </div>
        <aside className="aud-inspector">
          <div className="aud-ins-head"><Bar width={90} height={14} /></div>
          <div className="aud-ins-body aud-scroll"><FormFields count={4} height={32} /></div>
          <div className="aud-ins-foot">
            <Col gap={8}>
              <Bar width="100%" height={30} radius={8} />
              <Bar width="100%" height={32} radius={8} />
              <Bar width="100%" height={36} radius={8} />
            </Col>
          </div>
        </aside>
      </div>
    </div>
  );
}

export function CompareRouteSkeleton() {
  const card = (cls) => (
    <section className={`cmp-card ${cls}`}>
      <div className="cmp-card-head">
        <Row gap={8}><Bar width={22} height={22} radius={6} /><Bar width={120} height={13} /></Row>
        <span className="rp-spacer" />
        <Row gap={8}><Bar width={36} height={22} /><Bar width={64} height={24} radius={6} /></Row>
      </div>
      <div className="cmp-editor rp-compare-editor">
        <TextLines widths={['88%', '96%', '74%', '92%', '68%', '86%', '78%', '94%']} height={13} gap={14} />
      </div>
      <div className="cmp-card-foot"><Bar width={120} height={11} /></div>
    </section>
  );
  return (
    <div className="page-compare">
      <PageHead
        icon={<DiffOutlined />} title="内容对比"
        sub="支持文本、代码与 docx / xlsx / pptx / pdf · 并排与统一双视图"
        acts={bars([80, 120])}
        tools={<Bar width={330} height={40} radius={12} />}
      />
      <div className="cmp-sources">
        {card('side-a')}
        <div className="cmp-swap-wrap"><Box width={36} height={36} radius={999} /></div>
        {card('side-b')}
      </div>
      <div className="cmp-actions">
        <Row gap={8}>{bars([88, 96], 28, 999)}</Row>
        <Bar width={128} height={40} radius={10} />
      </div>
    </div>
  );
}

export function FilesRouteSkeleton() {
  return (
    <div className="page files-screen">
      <PageHead
        icon={<FolderOpenOutlined />} title="文件管理"
        sub="多标签浏览、预览与整理 · 拖拽直移 · 回收站保护 · 全盘秒搜"
        acts={bars([168, 32, 80])}
        tools={
          <div className="fm-tools">
            <Bar width="100%" height={32} radius={8} />
            <Bar width={118} height={26} radius={999} />
          </div>
        }
      />
      <div className="fmx">
        <aside className="fm-rail fm-scroll">
          <Col gap={4}>
            <div className="rp-rail-item"><Bar width={56} height={12} /></div>
            <div className="rp-rail-cap" style={{ margin: '10px 0 4px' }}><Bar width={36} height={11} /></div>
            {[76, 92, 84, 68].map((w, i) => (
              <div className="rp-rail-item" key={i}><Bar width={w} height={12} /></div>
            ))}
            <div className="rp-rail-cap" style={{ margin: '10px 0 4px' }}><Bar width={48} height={11} /></div>
            {[64, 72].map((w, i) => (
              <div className="rp-rail-item" key={i}><Bar width={w} height={12} /></div>
            ))}
          </Col>
        </aside>
        <section className="fm-main">
          <div className="fm-home">
            <div className="fm-home-title"><Bar width={44} height={13} /></div>
            <div className="fm-home-grid">
              {[0, 1, 2].map((i) => (
                <div className="fm-home-card" key={i}>
                  <div className="fm-home-card-top" style={{ width: '100%' }}>
                    <Row gap={8} style={{ width: '100%', justifyContent: 'space-between' }}>
                      <Bar width={22} height={22} radius={5} />
                      <span className="fm-home-pct"><Bar width={34} height={11} /></span>
                    </Row>
                  </div>
                  <span className="fm-home-name"><Bar width="62%" height={13} /></span>
                  <div className="fm-drive-bar" />
                  <span className="fm-home-sub"><Bar width="82%" height={11} /></span>
                </div>
              ))}
            </div>
            <div className="fm-home-title"><Bar width={56} height={13} /></div>
            <div className="fm-home-grid">
              {Array.from({ length: 6 }, (_, i) => (
                <div className="fm-home-card fm-home-compact" key={i}>
                  <Bar width={22} height={20} radius={5} />
                  <div className="fm-home-body"><Bar width="72%" height={13} /><Bar width="92%" height={11} /></div>
                </div>
              ))}
            </div>
            <div className="fm-home-title"><Bar width={56} height={13} /></div>
            <div className="fm-recent-list">
              {Array.from({ length: 4 }, (_, i) => (
                <div className="fm-recent-row" key={i}>
                  <Bar width={22} height={22} radius={6} />
                  <Bar width="72%" height={13} />
                  <Bar width="60%" height={12} />
                  <Bar width={96} height={12} />
                </div>
              ))}
            </div>
          </div>
        </section>
      </div>
    </div>
  );
}

export function PdfToolsRouteSkeleton() {
  return (
    <div className="page pdfs-screen">
      <PageHead
        icon={<FilePdfOutlined />} title="PDF 工具集"
        sub="整理 / 格式转换 / 压缩与 OCR / 水印页码与盖章 / 真脱敏与加解密 · 全程本地处理"
        stats={<Bar width={108} height={24} radius={999} />}
        tools={<Bar width={420} height={31} radius={10} />}
      />
      <div className="pdfs-subbar">
        <div className="pdfs-subbar-l"><Bar width={240} height={12} /></div>
        <div className="pdfs-tools"><Row gap={4}>{bars([62, 62, 86, 82], 30, 999)}</Row></div>
      </div>
      <div className="pdfs-work">
        <div className="pdfs-stage">
          <div className="pdfs-drop">
            <IconTile size={44} radius={12} />
            <Bar width={190} height={15} />
            <Bar width={260} height={12} />
            <Bar width={120} height={24} radius={999} style={{ marginTop: 6 }} />
          </div>
        </div>
        <div className="pdfs-rail">
          <div className="card pdfs-rail-files">
            <div className="pdfs-files-head"><Row gap={8} style={{ width: '100%' }}><Bar width={68} height={13} /><span className="rp-spacer" /><Bar width={52} height={24} radius={6} /><Bar width={44} height={24} radius={6} /></Row></div>
            <Box height={92} radius={8} style={{ margin: 12 }} />
          </div>
          <div className="card pdfs-rail-params">
            <div className="pdfs-rail-card-head"><Bar width={76} height={13} /></div>
            <div className="pdfs-params-body"><FormFields count={2} height={30} /></div>
          </div>
          <div className="pdfs-savebox">
            <Col gap={8}>
              <Bar width={64} height={12} />
              <Bar width="100%" height={32} radius={8} />
              <Bar width="88%" height={11} />
            </Col>
          </div>
          <Bar width="100%" height={40} radius={8} />
        </div>
      </div>
    </div>
  );
}

export function Pdf2CadRouteSkeleton() {
  return (
    <div className="page p2c-screen">
      <PageHead
        icon={<FilePdfOutlined />} title="PDF 转 CAD"
        sub="矢量 PDF 图纸还原为可编辑 DXF（圆是圆、弧是弧、文字可编辑）· 支持 DXF 版本选择 · 数据不出本机"
        acts={bars([104])}
        stats={<Bar width={110} height={24} radius={999} />}
        tools={<Bar width={180} height={32} radius={8} />}
      />
      <div className="p2c-split">
        <section className="card p2c-io">
          <div className="p2c-io-head"><Bar width={96} height={15} /></div>
          <div className="p2c-body">
            <div className="p2c-drop">
              <IconTile size={52} radius={14} />
              <Bar width={190} height={14} style={{ marginTop: 6 }} />
              <Bar width={240} height={11} />
            </div>
          </div>
          <div className="p2c-foot"><Bar width={280} height={11} /></div>
        </section>
        <section className="card p2c-config">
          <div className="p2c-cfg-head"><Bar width={88} height={15} /></div>
          <div className="p2c-fields">
            <FormFields count={3} height={32} />
            <Box height={72} radius={10} style={{ marginTop: 16 }} />
          </div>
          <div className="p2c-actions">
            <Bar width="100%" height={40} radius={8} />
            <Bar width={160} height={11} style={{ margin: '10px auto 0' }} />
          </div>
        </section>
      </div>
    </div>
  );
}

export function ScreenshotRouteSkeleton() {
  return (
    <div className="page ocr-screen">
      <PageHead
        icon={<CameraOutlined />} title="截图 OCR"
        sub="框选标注 · Ctrl+V 粘贴识字 · 二维码识别 · 延迟截图 · 钉图透明对比"
        acts={bars([160, 135, 105, 105, 85, 105])}
        stats={<Bar width={110} height={24} radius={999} />}
      />
      <div className="ocr-work">
        <div className="ocr-preview card">
          <div className="ocr-canvas">
            <div className="ocr-empty">
              <IconTile size={40} radius={10} />
              <Bar width={180} height={14} />
              <Bar width={240} height={11} />
            </div>
          </div>
          <div className="ocr-preview-foot"><Bar width={150} height={11} /></div>
        </div>
        <div className="ocr-text card">
          <div className="ocr-text-head">
            <Row gap={10} style={{ width: '100%', justifyContent: 'space-between' }}>
              <Bar width={72} height={14} />
              <Row gap={6}>{bars([64, 64, 56, 56], 26, 8)}</Row>
            </Row>
          </div>
          <div className="ocr-textarea rp-compare-editor">
            <TextLines widths={['92%', '84%', '96%', '66%']} height={13} gap={12} />
          </div>
          <div className="ocr-text-foot"><Bar width={120} height={11} style={{ margin: '8px 12px' }} /></div>
        </div>
      </div>
    </div>
  );
}

export function UploadRouteSkeleton() {
  const grid = preference('vigil_upload_view') === 'grid';
  return (
    <div className="fl-page">
      <PageHead
        icon={<CloudUploadOutlined />} title="文件库"
        sub={<Bar width={380} height={12} />}
        acts={bars([80, 105, 85, 115])}
        tools={<Bar width={260} height={32} radius={8} />}
      />
      <div className="fl-toolbar">
        <div className="fl-toolbar-left"><Bar width={360} height={32} radius={8} /></div>
        <div className="fl-toolbar-right"><Row gap={8}>{bars([90, 108, 120], 32, 8)}</Row></div>
      </div>
      {grid ? (
        <div className="fl-grid">
          {Array.from({ length: 8 }, (_, i) => (
            <div className="fl-card" key={i}>
              <Box className="fl-tile" radius={0} />
              <div className="fl-card-body"><Col gap={6}><Bar width="82%" height={12} /><Bar width="56%" height={11} /></Col></div>
            </div>
          ))}
        </div>
      ) : (
        <div className="fl-list">
          {Array.from({ length: 9 }, (_, i) => (
            <div className="fl-row" key={i}>
              <IconTile size={40} radius={10} />
              <Col gap={5} style={{ flex: 1 }}><Bar width={180 + (i % 3) * 36} height={13} /><Bar width={120} height={11} /></Col>
              <Row gap={12}>{bars([64, 84, 32], 12, 6)}</Row>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
