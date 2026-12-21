import React, { useState } from 'react';
import { Button, Dropdown, Modal, Space, Tag, Tooltip } from 'antd';
import {
  ArrowRightOutlined, CopyOutlined, DiffOutlined, DownloadOutlined,
  FileExcelOutlined, FileMarkdownOutlined, FilePdfOutlined, FilePptOutlined,
  FileTextOutlined, FileWordOutlined, FileZipOutlined, FolderOpenOutlined,
  SaveOutlined, SwapOutlined,
} from '@ant-design/icons';
import { CHAIN_TARGETS, fileUrl, fmtBytes, IMAGE_EXT_RE, TOOL_LABEL } from './constants.js';
import OfficePreview from './OfficePreview.jsx';

const iconForFile = (name) => {
  const s = String(name || '').toLowerCase();
  if (s.endsWith('.docx')) return <FileWordOutlined className="icon word" />;
  if (s.endsWith('.pptx')) return <FilePptOutlined className="icon ppt" />;
  if (s.endsWith('.xlsx')) return <FileExcelOutlined className="icon excel" />;
  if (s.endsWith('.md')) return <FileMarkdownOutlined className="icon md" />;
  if (s.endsWith('.txt')) return <FileTextOutlined className="icon txt" />;
  if (s.endsWith('.zip')) return <FileZipOutlined className="icon zip" />;
  return <FilePdfOutlined className="icon" />;
};

const downloadText = (filename, text) => {
  const blob = new Blob([text], { type: 'text/plain;charset=utf-8' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
};

export default function ResultView({
  result, sourcePath, savedMap, savingAll, targetDir,
  onSaveItems, onSaveOne, onOpenSaved, onOpenSaveDir, onCopyText, onChainTo,
}) {
  const [compare, setCompare] = useState(false);
  const [lightbox, setLightbox] = useState(null);

  const files = result.files || [];
  const isTextLike = result.tool === 'text' || (result.tool === 'ocr' && result.mode === 'text');
  const isMd = result.tool === 'to-md';
  const imageFiles = files.filter((f) => IMAGE_EXT_RE.test(f.name));
  const otherFiles = files.filter((f) => !IMAGE_EXT_RE.test(f.name));
  const singlePdf = files.length === 1 && /\.pdf$/i.test(files[0].name);
  const singleOffice = files.length === 1 && /\.(docx|pptx)$/i.test(files[0].name);
  const canCompare = singlePdf && !!sourcePath && /\.pdf$/i.test(sourcePath);

  const chainMenu = {
    items: CHAIN_TARGETS
      .filter((k) => k !== result.tool)
      .map((k) => ({ key: k, label: TOOL_LABEL[k] || k })),
    onClick: ({ key }) => onChainTo(files[0].path, key),
  };

  const fullText = isTextLike
    ? (result.pages || []).map((p) => p.text).join('\n\n')
    : (isMd ? (result.markdown || '') : '');

  if (isTextLike || isMd) {
    return (
      <div className="card pdfs-result pdfs-anim-in">
        <div className="pdfs-result-head">
          <Space size={8} wrap>
            <span>
              {isMd ? 'Markdown 预览' : '识别结果'} · {result.count || result.pages?.length || 1} 页 · {result.chars || 0} 字
            </span>
            {result.tables > 0 && <Tag color="blue">{result.tables} 个表格</Tag>}
            {result.ocr_pages > 0 && <Tag color="purple">OCR {result.ocr_pages} 页</Tag>}
          </Space>
          <Space size={6} wrap>
            <Button size="small" icon={<CopyOutlined />} onClick={() => onCopyText(fullText)}>复制全部</Button>
            {isMd ? (
              <Button size="small" icon={<DownloadOutlined />} onClick={() => downloadText('导出结果.md', fullText)}>下载 MD</Button>
            ) : (
              <>
                <Button size="small" icon={<DownloadOutlined />} onClick={() => downloadText('提取文字.txt', fullText)}>TXT</Button>
                <Button size="small" icon={<DownloadOutlined />} onClick={() => {
                  const md = (result.pages || []).map((p) => `## 第 ${p.page} 页\n\n${p.text || '（无文字）'}`).join('\n\n');
                  downloadText('提取文字.md', md);
                }}>MD</Button>
              </>
            )}
            {files.length > 0 && (
              <Button size="small" type="primary" icon={<SaveOutlined />} loading={savingAll} onClick={() => onSaveItems(files)}>
                保存文件
              </Button>
            )}
          </Space>
        </div>
        <div className="pdfs-result-body pdfs-scroll">
          {isMd ? (
            <div className="pdfs-textout">
              <div className="pdfs-text-page">
                <pre>{result.markdown || '（未提取到内容）'}</pre>
              </div>
            </div>
          ) : (
            <div className="pdfs-textout">
              {(result.pages || []).map((p) => (
                <div key={p.page} className="pdfs-text-page">
                  <span className="no">第 {p.page} 页{p.ocr ? ' · OCR' : ''}</span>
                  <pre>{p.text || '（本页无文字）'}</pre>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>
    );
  }

  return (
    <div className="card pdfs-result pdfs-anim-in">
      <div className="pdfs-result-head">
        <Space size={8} wrap>
          <span>
            已生成 {files.length} 个文件
            {result.pages ? ` · ${result.pages} 页` : ''}
          </span>
          {result.tables != null && <Tag color="blue">{result.tables} 个表格 · {result.sheets} 个工作表</Tag>}
          {result.redactions != null && <Tag color="volcano">已脱敏 {result.redactions} 处</Tag>}
          {result.cropped != null && <Tag color="cyan">已裁剪 {result.cropped} 页</Tag>}
          {result.removed_annots > 0 && <Tag color="orange">移除批注 {result.removed_annots} 条</Tag>}
          {result.before != null && (
            <>
              <Tag>{fmtBytes(result.before)} → {fmtBytes(result.after)}</Tag>
              <Tag color={result.ratio > 0 ? 'green' : 'orange'}>
                {result.ratio > 0 ? `缩小 ${result.ratio}%` : '已是最小体积'}
              </Tag>
            </>
          )}
        </Space>
        <Space size={6} wrap>
          {singlePdf && (
            <Dropdown menu={chainMenu} trigger={['click']}>
              <Button size="small" icon={<ArrowRightOutlined />}>继续处理</Button>
            </Dropdown>
          )}
          {canCompare && (
            <>
              <Button
                size="small"
                icon={<SwapOutlined />}
                type={compare ? 'primary' : 'default'}
                ghost={compare}
                onClick={() => setCompare((v) => !v)}
              >
                {compare ? '退出对照' : '对比原件'}
              </Button>
              <Tooltip title="打开内容对比页做逐页差异高亮">
                <Button size="small" icon={<DiffOutlined />} href="#/compare" />
              </Tooltip>
            </>
          )}
          <Button
            size="small"
            type="primary"
            icon={<SaveOutlined />}
            loading={savingAll}
            disabled={!files.length}
            onClick={() => onSaveItems(files)}
          >
            全部保存
          </Button>
          <Button
            size="small"
            icon={<FolderOpenOutlined />}
            onClick={onOpenSaveDir}
            title={(targetDir || '').trim() || '默认数据目录/pdfs'}
          >
            打开目录
          </Button>
        </Space>
      </div>

      {/* 单 PDF 内嵌预览（支持与原文件左右对照） */}
      {singlePdf && (
        compare ? (
          <div className="pdfs-compare">
            <div className="pdfs-compare-pane">
              <div className="pdfs-compare-lbl">原文件</div>
              <iframe className="pdfs-preview" src={fileUrl(sourcePath)} title="原文件预览" />
            </div>
            <div className="pdfs-compare-pane">
              <div className="pdfs-compare-lbl">处理结果</div>
              <iframe className="pdfs-preview" src={fileUrl(files[0].path)} title="结果预览" />
            </div>
          </div>
        ) : (
          <iframe className="pdfs-preview" src={fileUrl(files[0].path)} title="结果预览" />
        )
      )}

      {/* Word / PPT 页内直接预览（复用 docx-preview / pptx-preview） */}
      {singleOffice && (
        <OfficePreview file={files[0]} onSave={onSaveOne} />
      )}

      {/* 图片结果预览（含单页） */}
      {imageFiles.length > 0 && (
        <div className="pdfs-result-body pdfs-scroll">
          {otherFiles.length > 0 && (
            <div className="pdfs-file-list" style={{ marginBottom: 10 }}>
              {otherFiles.map((f) => {
                const savedPath = savedMap[f.path];
                return (
                  <div key={f.path} className="pdfs-file-row">
                    {iconForFile(f.name)}
                    <span className="name" title={f.name}>{f.name}</span>
                    <span className="dir">{fmtBytes(f.size)}</span>
                    {savedPath ? (
                      <Tooltip title={savedPath}>
                        <Button size="small" type="text" icon={<FolderOpenOutlined />} onClick={() => onOpenSaved(savedPath)}>已保存</Button>
                      </Tooltip>
                    ) : (
                      <Button size="small" type="text" icon={<SaveOutlined />} onClick={() => onSaveOne(f)}>保存</Button>
                    )}
                  </div>
                );
              })}
            </div>
          )}
          <div className={imageFiles.length === 1 ? 'pdfs-img-single' : 'pdfs-img-grid'}>
            {imageFiles.map((f) => {
              const savedPath = savedMap[f.path];
              return (
                <div key={f.path} className="pdfs-img-cell">
                  <img
                    src={fileUrl(f.path)}
                    alt={f.name}
                    onClick={() => setLightbox(f)}
                    style={{ cursor: 'zoom-in' }}
                  />
                  <div className="pdfs-img-foot">
                    <span title={f.name}>{f.name}</span>
                    {savedPath ? (
                      <Button size="small" type="text" icon={<FolderOpenOutlined />} onClick={() => onOpenSaved(savedPath)} title="打开已保存文件" />
                    ) : (
                      <Button size="small" type="text" icon={<SaveOutlined />} onClick={() => onSaveOne(f)} title="保存此图" />
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      {/* Excel / 多 PDF 产物列表 */}
      {!singlePdf && !singleOffice && imageFiles.length === 0 && (
        <div className="pdfs-result-body pdfs-scroll">
          <div className="pdfs-file-list">
            {files.map((f) => {
              const savedPath = savedMap[f.path];
              return (
                <div key={f.path} className="pdfs-file-row">
                  {iconForFile(f.name)}
                  <span className="name" title={f.name}>{f.name}</span>
                  <span className="dir">{fmtBytes(f.size)}</span>
                  {savedPath ? (
                    <Tooltip title={savedPath}>
                      <Button size="small" type="text" icon={<FolderOpenOutlined />} onClick={() => onOpenSaved(savedPath)}>已保存</Button>
                    </Tooltip>
                  ) : (
                    <Button size="small" type="text" icon={<SaveOutlined />} onClick={() => onSaveOne(f)}>保存</Button>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      )}

      <Modal
        open={!!lightbox}
        title={lightbox ? `${lightbox.name}（${fmtBytes(lightbox.size)}）` : ''}
        footer={lightbox && (
          <Space>
            <Button onClick={() => setLightbox(null)}>关闭</Button>
            <Button type="primary" icon={<SaveOutlined />} onClick={() => onSaveOne(lightbox)}>
              {savedMap[lightbox.path] ? '打开已保存文件' : '保存图片'}
            </Button>
          </Space>
        )}
        onCancel={() => setLightbox(null)}
        width={820}
        centered
      >
        {lightbox && (
          <div style={{ textAlign: 'center', maxHeight: '72vh', overflow: 'auto' }}>
            <img src={fileUrl(lightbox.path)} alt={lightbox.name} style={{ maxWidth: '100%', borderRadius: 6 }} />
          </div>
        )}
      </Modal>
    </div>
  );
}
