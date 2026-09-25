import { useRef } from 'react';
import { Button, Input, Slider } from 'antd';

export default function WatermarkParams({
  wmText, setWmText,
  wmImage, setWmImage,
  wmScale, setWmScale,
  wmImgNat,
  wmOpacity, setWmOpacity,
  wmFontSize, setWMFontSizeSafe,
  onWmFile,
}) {
  const wmFileRef = useRef(null);
  return (
    <>
      <h4>添加水印</h4>
      <div className="img-tools-field">
        <div className="img-tools-field-label">文字</div>
        <Input size="small" placeholder="水印文字" value={wmText} onChange={(e) => setWmText(e.target.value)} maxLength={80} />
      </div>
      <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
        <Button size="small" onClick={() => wmFileRef.current?.click()}>
          {wmImage ? '更换图片' : '图片水印'}
        </Button>
        <input
          ref={wmFileRef}
          type="file"
          accept="image/png,image/webp,image/jpeg"
          style={{ display: 'none' }}
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) onWmFile(f);
            e.target.value = '';
          }}
        />
        {wmImage && (
          <Button size="small" type="text" danger onClick={() => setWmImage(null)}>移除</Button>
        )}
      </div>
      {wmImage && (
        <div className="img-tools-field">
          <div className="img-tools-field-label">
            <span>原图缩放</span>
            <b>{wmScale}%</b>
            {wmImgNat.w ? <i className="tag">{wmImgNat.w}×{wmImgNat.h}</i> : null}
          </div>
          <Slider min={10} max={300} value={wmScale} onChange={setWmScale} />
          <div className="img-tools-hint">100% = 水印文件原始分辨率；按自身像素缩放，不按主图比例</div>
        </div>
      )}
      <div className="img-tools-field">
        <div className="img-tools-field-label"><span>透明度</span><b>{wmOpacity}%</b></div>
        <Slider min={5} max={100} value={wmOpacity} onChange={setWmOpacity} />
      </div>
      {wmText.trim() && !wmImage && (
        <div className="img-tools-field">
          <div className="img-tools-field-label"><span>字号</span><b>{wmFontSize}px</b></div>
          <Slider min={8} max={200} value={wmFontSize} onChange={setWMFontSizeSafe} />
        </div>
      )}
      <div className="img-tools-hint">
        在预览上<b>拖动</b>水印改位置 · 拖右下角<b>缩放</b>大小
      </div>
    </>
  );
}
