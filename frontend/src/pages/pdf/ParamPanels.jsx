import React from 'react';
import {
  Button, Checkbox, Collapse, Input, InputNumber, Radio, Select, Slider, Space,
} from 'antd';
import { CloseOutlined, PictureOutlined } from '@ant-design/icons';
import {
  baseName, COMPRESS_LEVELS, EXCEL_STRATEGIES, fileUrl, PAGENUM_POSITIONS,
  PAPER_SIZES, pwdStrength, REDACT_RULES, SPLIT_MODES, STAMP_PRESETS,
} from './constants.js';

function PresetBar({ items }) {
  return (
    <div className="pdfs-presets">
      {items.map((it) => (
        <button key={it.label} type="button" className="pdfs-preset-chip" onClick={it.onClick}>
          {it.label}
        </button>
      ))}
    </div>
  );
}

function ImagePickPreview({ path, label, onPick, onClear }) {
  return (
    <div className="pdfs-field">
      <span className="pdfs-opt-label">{label}</span>
      {path ? (
        <div className="pdfs-wm-picked">
          <img src={fileUrl(path)} alt="" />
          <span className="name" title={path}>{baseName(path)}</span>
          <Button size="small" type="text" icon={<PictureOutlined />} onClick={onPick} title="更换" />
          <Button size="small" type="text" danger icon={<CloseOutlined />} onClick={onClear} title="清除" />
        </div>
      ) : (
        <Button size="small" icon={<PictureOutlined />} block onClick={onPick}>
          选择图片（支持透明 PNG）
        </Button>
      )}
    </div>
  );
}

export default function ParamPanels({
  tool, opts, setOpt, ranges, setRanges, pdfInfo, ocrReady,
  onPickWmImage, onPickStampImage,
}) {
  const update = (patch) => setOpt((prev) => ({ ...prev, ...patch }));
  const strength = pwdStrength(opts.userPwd);

  switch (tool) {
    case 'merge':
      return (
        <>
          <div className="pdfs-field">
            <span className="pdfs-opt-label">统一纸张尺寸</span>
            <Select
              size="small"
              value={opts.normalizeSize}
              onChange={(v) => update({ normalizeSize: v })}
              options={[
                { value: 'keep', label: '保持各文件原尺寸' },
                { value: 'first', label: '统一为首个文件尺寸' },
                { value: 'a4', label: '统一为 A4（自动横竖）' },
              ]}
            />
          </div>
          <div className="pdfs-field pdfs-checks">
            <Checkbox
              checked={opts.addBookmarks}
              onChange={(e) => update({ addBookmarks: e.target.checked })}
            >
              按文件名生成书签目录
            </Checkbox>
          </div>
          <div className="pdfs-hint">在上方列表中拖拽可调整顺序，也可单独填写每个文件的页码范围。</div>
        </>
      );

    case 'split':
      return (
        <>
          <PresetBar
            items={[
              { label: '仅留首页', onClick: () => { update({ splitMode: 'range' }); setRanges('1'); } },
              { label: '每页一份', onClick: () => update({ splitMode: 'each' }) },
              { label: '奇偶分开', onClick: () => update({ splitMode: 'odd_even' }) },
            ]}
          />
          <div className="pdfs-field">
            <span className="pdfs-opt-label">拆分方式</span>
            <Select
              size="small"
              value={opts.splitMode}
              onChange={(v) => update({ splitMode: v })}
              options={SPLIT_MODES}
            />
          </div>
          {opts.splitMode === 'range' && (
            <div className="pdfs-field">
              <span className="pdfs-opt-label">页码范围（输出一份）</span>
              <Input size="small" value={ranges} onChange={(e) => setRanges(e.target.value)} placeholder="如 1-3,5" />
            </div>
          )}
          {opts.splitMode === 'groups' && (
            <div className="pdfs-field">
              <span className="pdfs-opt-label">区间组（分号分隔）</span>
              <Input size="small" value={opts.splitGroups} onChange={(e) => update({ splitGroups: e.target.value })} placeholder="如 1-3; 4-6; 7-10" />
            </div>
          )}
          {opts.splitMode === 'every' && (
            <div className="pdfs-field">
              <span className="pdfs-opt-label">每份页数</span>
              <InputNumber size="small" min={1} max={500} style={{ width: '100%' }} value={opts.splitStep} onChange={(v) => update({ splitStep: v || 1 })} />
            </div>
          )}
          {opts.splitMode === 'toc' && (
            <div className="pdfs-hint">
              {pdfInfo
                ? (pdfInfo.toc_count > 0 ? `检测到 ${pdfInfo.toc_count} 条书签，将按一级目录拆分` : '当前文件无书签目录，请改用其他拆分方式')
                : '按 PDF 一级书签目录自动切分为多个章节文件'}
            </div>
          )}
        </>
      );

    case 'pages':
      return (
        <div className="pdfs-hint">
          左侧支持多选、拖拽排序、批量旋转、复制、插入空白页。快捷键：<code>Ctrl+Z</code> 撤销、<code>Ctrl+Shift+Z</code> 重做、<code>Ctrl+A</code> 全选、<code>Delete</code> 删除所选。
        </div>
      );

    case 'crop':
      return (
        <>
          <div className="pdfs-field">
            <span className="pdfs-opt-label">裁剪方式</span>
            <Radio.Group
              size="small"
              optionType="button"
              buttonStyle="solid"
              className="pdfs-seg"
              value={opts.cropMode}
              onChange={(e) => update({ cropMode: e.target.value })}
              options={[
                { value: 'auto', label: '自动去白边' },
                { value: 'manual', label: '手动边距' },
              ]}
            />
          </div>
          {opts.cropMode === 'auto' ? (
            <div className="pdfs-field">
              <span className="pdfs-opt-label">保留安全边距：{opts.cropMargin} mm</span>
              <Slider min={0} max={30} value={opts.cropMargin} onChange={(v) => update({ cropMargin: v })} />
            </div>
          ) : (
            <div className="pdfs-grid-2">
              <div className="pdfs-field">
                <span className="pdfs-opt-label">上 (mm)</span>
                <InputNumber size="small" min={0} max={100} value={opts.cropTop} onChange={(v) => update({ cropTop: v || 0 })} />
              </div>
              <div className="pdfs-field">
                <span className="pdfs-opt-label">下 (mm)</span>
                <InputNumber size="small" min={0} max={100} value={opts.cropBottom} onChange={(v) => update({ cropBottom: v || 0 })} />
              </div>
              <div className="pdfs-field">
                <span className="pdfs-opt-label">左 (mm)</span>
                <InputNumber size="small" min={0} max={100} value={opts.cropLeft} onChange={(v) => update({ cropLeft: v || 0 })} />
              </div>
              <div className="pdfs-field">
                <span className="pdfs-opt-label">右 (mm)</span>
                <InputNumber size="small" min={0} max={100} value={opts.cropRight} onChange={(v) => update({ cropRight: v || 0 })} />
              </div>
            </div>
          )}
          <div className="pdfs-field">
            <span className="pdfs-opt-label">页码范围</span>
            <Input size="small" value={ranges} onChange={(e) => setRanges(e.target.value)} placeholder="空 = 全部页" />
          </div>
        </>
      );

    case 'compress':
      return (
        <>
          <PresetBar
            items={[
              { label: '微信强力压', onClick: () => update({ compressLevel: 'strong', compressSubset: true, compressStripMeta: true }) },
              { label: '均衡推荐', onClick: () => update({ compressLevel: 'balanced', compressGray: false }) },
              { label: '高清微压', onClick: () => update({ compressLevel: 'light', compressGray: false }) },
            ]}
          />
          {pdfInfo?.has_images && (
            <div className="pdfs-hint">检测到前 3 页含 {pdfInfo.image_count} 张图片，重采样档位可显著减小体积。</div>
          )}
          <div className="pdfs-field">
            <span className="pdfs-opt-label">压缩档位</span>
            <Select size="small" value={opts.compressLevel} onChange={(v) => update({ compressLevel: v })} options={COMPRESS_LEVELS} />
          </div>
          {opts.compressLevel === 'custom' && (
            <>
              <div className="pdfs-field">
                <span className="pdfs-opt-label">图片目标 DPI：{opts.compressDpi}</span>
                <Slider min={72} max={240} value={opts.compressDpi} onChange={(v) => update({ compressDpi: v })} />
              </div>
              <div className="pdfs-field">
                <span className="pdfs-opt-label">JPEG 质量：{opts.compressQuality}%</span>
                <Slider min={35} max={95} value={opts.compressQuality} onChange={(v) => update({ compressQuality: v })} />
              </div>
            </>
          )}
          <div className="pdfs-field pdfs-checks">
            <Checkbox checked={opts.compressGray} onChange={(e) => update({ compressGray: e.target.checked })}>转为灰度</Checkbox>
            <Checkbox checked={opts.compressSubset} onChange={(e) => update({ compressSubset: e.target.checked })}>字体子集化</Checkbox>
            <Checkbox checked={opts.compressStripMeta} onChange={(e) => update({ compressStripMeta: e.target.checked })}>清除元数据</Checkbox>
          </div>
        </>
      );

    case 'to-images':
      return (
        <>
          <div className="pdfs-field">
            <span className="pdfs-opt-label">DPI / 格式</span>
            <Space size={6}>
              <InputNumber size="small" min={72} max={300} value={opts.dpi} style={{ width: 96 }} onChange={(v) => update({ dpi: v || 150 })} />
              <Select size="small" value={opts.imgFmt} onChange={(v) => update({ imgFmt: v })} style={{ width: 90 }} options={[{ value: 'png', label: 'PNG' }, { value: 'jpg', label: 'JPG' }]} />
            </Space>
          </div>
          {opts.imgFmt === 'jpg' && (
            <div className="pdfs-field">
              <span className="pdfs-opt-label">JPG 质量：{opts.imgQuality}%</span>
              <Slider min={40} max={100} value={opts.imgQuality} onChange={(v) => update({ imgQuality: v })} />
            </div>
          )}
          <div className="pdfs-field">
            <span className="pdfs-opt-label">页码范围</span>
            <Input size="small" value={ranges} onChange={(e) => setRanges(e.target.value)} placeholder="空 = 全部，如 1-3,5" />
          </div>
          <div className="pdfs-field pdfs-checks">
            <Checkbox checked={opts.imgZip} onChange={(e) => update({ imgZip: e.target.checked })}>同时打包为 ZIP</Checkbox>
          </div>
        </>
      );

    case 'images':
      return (
        <>
          <div className="pdfs-field">
            <span className="pdfs-opt-label">纸张尺寸</span>
            <Select size="small" value={opts.pageSize} onChange={(v) => update({ pageSize: v })} options={PAPER_SIZES} />
          </div>
          {opts.pageSize === 'image' ? (
            <div className="pdfs-field">
              <span className="pdfs-opt-label">DPI（像素 ÷ DPI = 尺寸）</span>
              <InputNumber size="small" min={72} max={300} value={opts.dpi} style={{ width: '100%' }} onChange={(v) => update({ dpi: v || 150 })} />
            </div>
          ) : (
            <>
              <div className="pdfs-field">
                <span className="pdfs-opt-label">方向</span>
                <Radio.Group
                  size="small"
                  optionType="button"
                  buttonStyle="solid"
                  className="pdfs-seg"
                  value={opts.imgOrient}
                  onChange={(e) => update({ imgOrient: e.target.value })}
                  options={[{ value: 'auto', label: '自动' }, { value: 'portrait', label: '纵向' }, { value: 'landscape', label: '横向' }]}
                />
              </div>
              <Collapse
                ghost
                size="small"
                items={[{
                  key: 'adv',
                  label: '边距与适应方式',
                  children: (
                    <div className="pdfs-params-body">
                      <div className="pdfs-field">
                        <span className="pdfs-opt-label">页边距（mm）</span>
                        <InputNumber size="small" min={0} max={40} value={opts.imgMargin} style={{ width: '100%' }} onChange={(v) => update({ imgMargin: v ?? 0 })} />
                      </div>
                      <div className="pdfs-field">
                        <span className="pdfs-opt-label">适应方式</span>
                        <Radio.Group
                          size="small"
                          optionType="button"
                          buttonStyle="solid"
                          className="pdfs-seg"
                          value={opts.imgFit}
                          onChange={(e) => update({ imgFit: e.target.value })}
                          options={[{ value: 'contain', label: '完整包含' }, { value: 'cover', label: '居中铺满' }]}
                        />
                      </div>
                    </div>
                  ),
                }]}
              />
            </>
          )}
          <div className="pdfs-hint">自动根据 EXIF 校正手机竖拍照片方向。</div>
        </>
      );

    case 'to-word':
      return (
        <>
          <div className="pdfs-field">
            <span className="pdfs-opt-label">页码范围</span>
            <Input size="small" value={ranges} onChange={(e) => setRanges(e.target.value)} placeholder="空 = 全部，如 1-5" />
          </div>
          <div className="pdfs-hint">转出后可直接在右舞台预览排版，确认满意再保存。</div>
        </>
      );

    case 'to-ppt':
      return (
        <>
          <div className="pdfs-field">
            <span className="pdfs-opt-label">渲染 DPI</span>
            <InputNumber size="small" min={72} max={300} value={opts.pptDpi} style={{ width: '100%' }} onChange={(v) => update({ pptDpi: v || 180 })} />
          </div>
          <div className="pdfs-field">
            <span className="pdfs-opt-label">页码范围</span>
            <Input size="small" value={ranges} onChange={(e) => setRanges(e.target.value)} placeholder="空 = 全部，如 1-10" />
          </div>
          <div className="pdfs-hint">每页居中贴合不拉伸，转出后支持页内预览。</div>
        </>
      );

    case 'to-excel':
      return (
        <>
          <div className="pdfs-field">
            <span className="pdfs-opt-label">识别策略</span>
            <Select size="small" value={opts.excelStrategy} onChange={(v) => update({ excelStrategy: v })} options={EXCEL_STRATEGIES} />
          </div>
          <div className="pdfs-field">
            <span className="pdfs-opt-label">工作表组织</span>
            <Select
              size="small"
              value={opts.excelMode}
              onChange={(v) => update({ excelMode: v })}
              options={[
                { value: 'per-table', label: '每表一个工作表' },
                { value: 'per-page', label: '每页一个工作表' },
                { value: 'single', label: '汇总到单工作表' },
              ]}
            />
          </div>
          <div className="pdfs-field">
            <span className="pdfs-opt-label">页码范围</span>
            <Input size="small" value={ranges} onChange={(e) => setRanges(e.target.value)} placeholder="空 = 全部，如 1-5" />
          </div>
        </>
      );

    case 'to-md':
      return (
        <>
          <div className="pdfs-field">
            <span className="pdfs-opt-label">页码范围</span>
            <Input size="small" value={ranges} onChange={(e) => setRanges(e.target.value)} placeholder="空 = 全部，如 1-5" />
          </div>
          <div className="pdfs-field pdfs-checks">
            <Checkbox checked={opts.ocrFallback && ocrReady} disabled={!ocrReady} onChange={(e) => update({ ocrFallback: e.target.checked })}>
              疑似扫描页自动 OCR（&lt;15 字且含图）
            </Checkbox>
          </div>
        </>
      );

    case 'text':
      return (
        <>
          <div className="pdfs-field">
            <span className="pdfs-opt-label">页码范围</span>
            <Input size="small" value={ranges} onChange={(e) => setRanges(e.target.value)} placeholder="空 = 全部，如 1-3,5" />
          </div>
          <div className="pdfs-field">
            <span className="pdfs-opt-label">同时生成文件</span>
            <Radio.Group
              size="small"
              optionType="button"
              buttonStyle="solid"
              className="pdfs-seg"
              value={opts.textExport}
              onChange={(e) => update({ textExport: e.target.value })}
              options={[{ value: 'none', label: '仅预览' }, { value: 'txt', label: 'TXT' }, { value: 'md', label: 'MD' }]}
            />
          </div>
          <div className="pdfs-field pdfs-checks">
            <Checkbox checked={opts.ocrFallback && ocrReady} disabled={!ocrReady} onChange={(e) => update({ ocrFallback: e.target.checked })}>
              疑似扫描页自动 OCR 兜底
            </Checkbox>
          </div>
        </>
      );

    case 'ocr':
      return (
        <>
          <div className="pdfs-field">
            <span className="pdfs-opt-label">OCR 输出方式</span>
            <Radio.Group
              size="small"
              optionType="button"
              buttonStyle="solid"
              className="pdfs-seg"
              value={opts.ocrMode}
              onChange={(e) => update({ ocrMode: e.target.value })}
              options={[{ value: 'searchable', label: '可搜索 PDF' }, { value: 'text', label: '仅提取文字' }]}
            />
          </div>
          <div className="pdfs-field">
            <span className="pdfs-opt-label">识别 DPI：{opts.ocrDpi}</span>
            <Slider min={120} max={240} step={10} value={opts.ocrDpi} onChange={(v) => update({ ocrDpi: v })} />
          </div>
          <div className="pdfs-field">
            <span className="pdfs-opt-label">页码范围</span>
            <Input size="small" value={ranges} onChange={(e) => setRanges(e.target.value)} placeholder="空 = 全部，如 1-3" />
          </div>
          {opts.ocrMode === 'text' && (
            <div className="pdfs-field">
              <span className="pdfs-opt-label">导出格式</span>
              <Select size="small" value={opts.ocrExport} onChange={(v) => update({ ocrExport: v })} options={[{ value: 'txt', label: 'TXT 文本' }, { value: 'md', label: 'Markdown' }, { value: 'none', label: '仅预览' }]} />
            </div>
          )}
        </>
      );

    case 'watermark':
      return (
        <>
          <div className="pdfs-field">
            <span className="pdfs-opt-label">水印类型</span>
            <Radio.Group
              size="small"
              optionType="button"
              buttonStyle="solid"
              className="pdfs-seg"
              value={opts.wmKind}
              onChange={(e) => update({ wmKind: e.target.value })}
              options={[{ value: 'text', label: '文字水印' }, { value: 'image', label: '图片水印' }]}
            />
          </div>
          {opts.wmKind === 'text' ? (
            <>
              <div className="pdfs-field">
                <span className="pdfs-opt-label">水印文字</span>
                <Input size="small" value={opts.wmText} onChange={(e) => update({ wmText: e.target.value })} placeholder="如 内部资料 · 严禁外传" />
              </div>
              <div className="pdfs-field">
                <span className="pdfs-opt-label">字号 / 颜色</span>
                <Space size={8}>
                  <InputNumber size="small" min={12} max={120} value={opts.wmSize} style={{ width: 92 }} onChange={(v) => update({ wmSize: v || 36 })} />
                  <input type="color" className="pdfs-color" value={opts.wmColor} onChange={(e) => update({ wmColor: e.target.value })} />
                </Space>
              </div>
            </>
          ) : (
            <>
              <ImagePickPreview
                path={opts.wmImagePath}
                label="水印图片"
                onPick={onPickWmImage}
                onClear={() => update({ wmImagePath: '' })}
              />
              <div className="pdfs-field">
                <span className="pdfs-opt-label">宽度比例：{Math.round(opts.wmScale * 100)}%</span>
                <Slider min={0.08} max={0.8} step={0.02} value={opts.wmScale} onChange={(v) => update({ wmScale: v })} />
              </div>
            </>
          )}
          <div className="pdfs-field">
            <span className="pdfs-opt-label">布局 / 角度</span>
            <Space size={6}>
              <Select size="small" style={{ width: 100 }} value={opts.wmLayout} onChange={(v) => update({ wmLayout: v })} options={[{ value: 'tile', label: '斜向平铺' }, { value: 'center', label: '居中单个' }, { value: 'corner', label: '右下角标' }]} />
              <InputNumber size="small" min={-90} max={90} value={opts.wmAngle} style={{ width: 84 }} addonAfter="°" onChange={(v) => update({ wmAngle: v ?? -30 })} />
            </Space>
          </div>
          <div className="pdfs-field">
            <span className="pdfs-opt-label">透明度：{Math.round(opts.wmOpacity * 100)}%</span>
            <Slider min={0.05} max={0.9} step={0.01} value={opts.wmOpacity} onChange={(v) => update({ wmOpacity: v })} />
          </div>
          <div className="pdfs-field pdfs-checks">
            <Checkbox checked={!opts.wmOverlay} onChange={(e) => update({ wmOverlay: !e.target.checked })}>
              置于文字下方（不遮挡阅读）
            </Checkbox>
          </div>
          <div className="pdfs-field">
            <span className="pdfs-opt-label">页码范围</span>
            <Input size="small" value={ranges} onChange={(e) => setRanges(e.target.value)} placeholder="空 = 全部页" />
          </div>
        </>
      );

    case 'pagenum':
      return (
        <>
          <div className="pdfs-field">
            <span className="pdfs-opt-label">页码模板</span>
            <Input size="small" value={opts.pnTemplate} onChange={(e) => update({ pnTemplate: e.target.value })} placeholder="第 {page} / {total} 页" />
            <span className="pdfs-hint">变量：{'{page}'} 页码、{'{total}'} 总页数、{'{name}'} 文件名</span>
          </div>
          <div className="pdfs-field">
            <span className="pdfs-opt-label">页眉（可选）</span>
            <Input size="small" value={opts.pnHeader} onChange={(e) => update({ pnHeader: e.target.value })} placeholder="如 {name}" />
          </div>
          <div className="pdfs-field">
            <span className="pdfs-opt-label">位置 / 颜色</span>
            <Space size={8}>
              <Select size="small" style={{ width: 140 }} value={opts.pnPos} onChange={(v) => update({ pnPos: v })} options={PAGENUM_POSITIONS} />
              <input type="color" className="pdfs-color" value={opts.pnColor} onChange={(e) => update({ pnColor: e.target.value })} title="文字颜色" />
            </Space>
          </div>
          <div className="pdfs-field">
            <span className="pdfs-opt-label">字号 / 边距 / 起始页</span>
            <Space size={6}>
              <InputNumber size="small" min={7} max={24} value={opts.pnSize} style={{ width: 62 }} onChange={(v) => update({ pnSize: v || 10 })} title="字号" />
              <InputNumber size="small" min={4} max={40} value={opts.pnMargin} style={{ width: 70 }} addonAfter="mm" onChange={(v) => update({ pnMargin: v || 12 })} title="边距" />
              <InputNumber size="small" min={1} max={9999} value={opts.pnStart} style={{ width: 62 }} onChange={(v) => update({ pnStart: v || 1 })} title="起始页号" />
            </Space>
          </div>
          <div className="pdfs-field">
            <span className="pdfs-opt-label">页码范围</span>
            <Input size="small" value={ranges} onChange={(e) => setRanges(e.target.value)} placeholder="空 = 全部页" />
          </div>
          <div className="pdfs-field pdfs-checks">
            <Checkbox checked={opts.pnSkipFirst} onChange={(e) => update({ pnSkipFirst: e.target.checked })}>跳过首页（封面）</Checkbox>
          </div>
        </>
      );

    case 'stamp':
      return (
        <>
          <ImagePickPreview
            path={opts.stampImagePath}
            label="签章 / 电子签名图片"
            onPick={onPickStampImage}
            onClear={() => update({ stampImagePath: '' })}
          />
          <div className="pdfs-field">
            <span className="pdfs-opt-label">应用页面</span>
            <Radio.Group
              size="small"
              optionType="button"
              buttonStyle="solid"
              className="pdfs-seg"
              value={opts.stampTarget}
              onChange={(e) => update({ stampTarget: e.target.value })}
              options={[
                { value: 'last', label: '末页' },
                { value: 'first', label: '首页' },
                { value: 'all', label: '全部' },
                { value: 'page', label: '指定' },
              ]}
            />
          </div>
          {opts.stampTarget === 'page' && (
            <div className="pdfs-field">
              <span className="pdfs-opt-label">页码（1 起算）</span>
              <InputNumber size="small" min={1} max={pdfInfo?.pages || 999} value={opts.stampPage} style={{ width: '100%' }} onChange={(v) => update({ stampPage: v || 1 })} />
            </div>
          )}
          <PresetBar
            items={STAMP_PRESETS.map((p) => ({
              label: p.label,
              onClick: () => update({ stampX: p.x, stampY: p.y }),
            }))}
          />
          <div className="pdfs-grid-2">
            <div className="pdfs-field">
              <span className="pdfs-opt-label">横向：{Math.round(opts.stampX * 100)}%</span>
              <Slider min={0.05} max={0.95} step={0.01} value={opts.stampX} onChange={(v) => update({ stampX: v })} />
            </div>
            <div className="pdfs-field">
              <span className="pdfs-opt-label">纵向：{Math.round(opts.stampY * 100)}%</span>
              <Slider min={0.05} max={0.95} step={0.01} value={opts.stampY} onChange={(v) => update({ stampY: v })} />
            </div>
          </div>
          <div className="pdfs-grid-2">
            <div className="pdfs-field">
              <span className="pdfs-opt-label">宽度：{Math.round(opts.stampWidth * 100)}%</span>
              <Slider min={0.08} max={0.55} step={0.01} value={opts.stampWidth} onChange={(v) => update({ stampWidth: v })} />
            </div>
            <div className="pdfs-field">
              <span className="pdfs-opt-label">不透明：{Math.round(opts.stampOpacity * 100)}%</span>
              <Slider min={0.2} max={1} step={0.02} value={opts.stampOpacity} onChange={(v) => update({ stampOpacity: v })} />
            </div>
          </div>
        </>
      );

    case 'redact':
      return (
        <>
          <PresetBar
            items={[
              { label: '一键敏感信息', onClick: () => update({ redactPatterns: ['phone', 'idcard', 'email'] }) },
              { label: '清空规则', onClick: () => update({ redactPatterns: [] }) },
            ]}
          />
          <div className="pdfs-field">
            <span className="pdfs-opt-label">自动识别规则</span>
            <Checkbox.Group
              options={REDACT_RULES}
              value={opts.redactPatterns}
              onChange={(vals) => update({ redactPatterns: vals })}
            />
          </div>
          <div className="pdfs-field">
            <span className="pdfs-opt-label">自定义关键词（逗号或换行分隔）</span>
            <Input.TextArea
              size="small"
              rows={2}
              value={opts.redactKeywords}
              onChange={(e) => update({ redactKeywords: e.target.value })}
              placeholder="如 张三, 合同编号2026"
            />
          </div>
          <div className="pdfs-field">
            <span className="pdfs-opt-label">遮盖颜色 / 页码范围</span>
            <Space size={8}>
              <input type="color" className="pdfs-color" value={opts.redactFill} onChange={(e) => update({ redactFill: e.target.value })} />
              <Input size="small" value={ranges} onChange={(e) => setRanges(e.target.value)} placeholder="空 = 全部页" />
            </Space>
          </div>
          <div className="pdfs-hint">使用真脱敏（apply_redactions），底层文字彻底删除无法复制恢复。</div>
        </>
      );

    case 'metadata':
      return (
        <>
          <div className="pdfs-field pdfs-checks">
            <Checkbox checked={opts.metaClearAll} onChange={(e) => update({ metaClearAll: e.target.checked })}>
              清空全部属性
            </Checkbox>
            <Checkbox checked={opts.metaScrubAnnots} onChange={(e) => update({ metaScrubAnnots: e.target.checked })}>
              移除批注{pdfInfo?.annot_count > 0 ? `（${pdfInfo.annot_count} 条）` : ''}
            </Checkbox>
          </div>
          {!opts.metaClearAll && (
            <>
              <div className="pdfs-field">
                <span className="pdfs-opt-label">标题</span>
                <Input size="small" value={opts.metaTitle} onChange={(e) => update({ metaTitle: e.target.value })} />
              </div>
              <div className="pdfs-field">
                <span className="pdfs-opt-label">作者</span>
                <Input size="small" value={opts.metaAuthor} onChange={(e) => update({ metaAuthor: e.target.value })} />
              </div>
              <div className="pdfs-field">
                <span className="pdfs-opt-label">主题</span>
                <Input size="small" value={opts.metaSubject} onChange={(e) => update({ metaSubject: e.target.value })} />
              </div>
              <div className="pdfs-field">
                <span className="pdfs-opt-label">关键词</span>
                <Input size="small" value={opts.metaKeywords} onChange={(e) => update({ metaKeywords: e.target.value })} />
              </div>
            </>
          )}
        </>
      );

    case 'protect':
      return (
        <>
          <div className="pdfs-field">
            <span className="pdfs-opt-label">
              打开密码（至少 4 位）
              {strength.label && <span style={{ color: strength.color, marginLeft: 8, fontWeight: 600 }}>强度：{strength.label}</span>}
            </span>
            <Input.Password size="small" value={opts.userPwd} onChange={(e) => update({ userPwd: e.target.value })} placeholder="必填" />
          </div>
          <div className="pdfs-field">
            <span className="pdfs-opt-label">确认打开密码</span>
            <Input.Password size="small" value={opts.userPwdConfirm} onChange={(e) => update({ userPwdConfirm: e.target.value })} placeholder="再次输入以核对" />
          </div>
          <div className="pdfs-field">
            <span className="pdfs-opt-label">权限密码（可选）</span>
            <Input.Password size="small" value={opts.ownerPwd} onChange={(e) => update({ ownerPwd: e.target.value })} placeholder="留空则同打开密码" />
          </div>
          <div className="pdfs-field pdfs-checks">
            <Checkbox checked={opts.allowPrint} onChange={(e) => update({ allowPrint: e.target.checked })}>允许打印</Checkbox>
            <Checkbox checked={opts.allowCopy} onChange={(e) => update({ allowCopy: e.target.checked })}>允许复制</Checkbox>
            <Checkbox checked={opts.allowAnnot} onChange={(e) => update({ allowAnnot: e.target.checked })}>允许批注</Checkbox>
          </div>
        </>
      );

    case 'unlock':
      return (
        <>
          <div className="pdfs-field">
            <span className="pdfs-opt-label">打开密码</span>
            <Input.Password size="small" value={opts.unlockPwd} onChange={(e) => update({ unlockPwd: e.target.value })} placeholder="该 PDF 的打开密码" />
          </div>
          {pdfInfo && (
            <div className="pdfs-hint">
              {pdfInfo.encrypted ? '检测到当前 PDF 已加密，输入口令后点「开始处理」。' : '当前 PDF 未加密，无需解密。'}
            </div>
          )}
        </>
      );

    default:
      return null;
  }
}
