import React from 'react';
import { createPortal } from 'react-dom';
import { Button, Input, Modal } from 'antd';
import {
  CloseOutlined, DiffOutlined, FilePdfOutlined, FolderOpenOutlined,
} from '@ant-design/icons';
import PreviewFrame, { previewProfile } from '../../features/files/PreviewFrame.jsx';

/**
 * 文件管理轻量弹层与浮动提示集合：预览浮层、新建弹窗、复制/移动弹窗、交棒提示条。
 */
export default function FmSimpleModals({
  viewer,
  viewerList,
  setViewer,
  previewExpanded,
  setPreviewExpanded,
  refreshPreview,
  enterOrOpen,
  doReveal,
  doCopyPath,
  createDlg,
  setCreateDlg,
  doCreate,
  busy,
  destOp,
  setDestOp,
  destDir,
  setDestDir,
  locPath,
  runTransfer,
  slotNotice,
  slotDismissed,
  setSlotDismissed,
  pdfNotice,
  pdfDismissed,
  setPdfDismissed,
  go,
}) {
  return (
    <>
      {viewer != null && viewerList[viewer] ? createPortal(
        <div className="fm-viewer" onMouseDown={(e) => { if (e.target === e.currentTarget) setViewer(null); }}>
          <div
            className={`fm-viewer-card${previewExpanded ? ' pv-wide' : ''}`}
            data-pv-kind={previewProfile(viewerList[viewer])}
          >
            <PreviewFrame
              file={viewerList[viewer]}
              position={viewer + 1}
              total={viewerList.length}
              onRefresh={refreshPreview}
              onStep={(delta) => setViewer((v) => Math.max(0, Math.min(viewerList.length - 1, v + delta)))}
              onOpen={enterOrOpen}
              onReveal={doReveal}
              onCopyPath={doCopyPath}
              expanded={previewExpanded}
              onExpand={() => setPreviewExpanded((v) => !v)}
              onClose={() => setViewer(null)}
            />
          </div>
        </div>,
        document.body,
      ) : null}

      <Modal
        title={createDlg?.kind === 'dir' ? '新建文件夹' : (createDlg?.kind === 'md' ? '新建 Markdown' : '新建文本文档')}
        open={!!createDlg}
        onOk={doCreate}
        confirmLoading={busy}
        okText="创建"
        cancelText="取消"
        onCancel={() => setCreateDlg(null)}
      >
        <Input
          value={createDlg?.name || ''}
          onChange={(e) => setCreateDlg((d) => ({ ...d, name: e.target.value }))}
          maxLength={200}
          onPressEnter={doCreate}
          autoFocus
        />
      </Modal>

      <Modal
        title={destOp?.op === 'move' ? '移动到…' : '复制到…'}
        open={!!destOp}
        onOk={async () => {
          if (!destOp || !String(destDir || '').trim()) return;
          await runTransfer(destOp.op, destOp.entries || [], String(destDir).trim());
          setDestOp(null);
          setDestDir('');
        }}
        confirmLoading={busy}
        okText={destOp?.op === 'move' ? '移动' : '复制'}
        cancelText="取消"
        onCancel={() => { setDestOp(null); setDestDir(''); }}
      >
        <div className="fm-confirm">
          <div className="fm-confirm-row">已选 {destOp?.entries?.length || 0} 项</div>
          <div className="fm-dest-row">
            <Input value={destDir} onChange={(e) => setDestDir(e.target.value)} placeholder="目标文件夹绝对路径" />
            <Button
              icon={<FolderOpenOutlined />}
              onClick={async () => {
                const dir = await window.pywebview?.api?.pick_folder?.(destDir || locPath || '');
                if (dir) setDestDir(dir);
              }}
            >
              选择
            </Button>
          </div>
          <div className="fm-confirm-note">重名时自动加「 (2)」后缀，不会覆盖现有文件</div>
        </div>
      </Modal>

      {(slotNotice || pdfNotice) ? (
        <div className="fm-notices">
          {slotNotice && slotDismissed !== slotNotice.fp ? (
            <div className="fm-cmp-notice">
              <DiffOutlined className="fm-cmp-notice-ico" />
              <span>内容对比 {slotNotice.n}/2 · {slotNotice.label}{slotNotice.ready ? ' · 已就位' : ''}</span>
              {slotNotice.ready ? <Button size="small" type="primary" onClick={() => go('#/compare')}>去对比</Button> : null}
              <Button size="small" type="text" icon={<CloseOutlined />} onClick={() => setSlotDismissed(slotNotice.fp)} />
            </div>
          ) : null}
          {pdfNotice && pdfDismissed !== `pdf-${pdfNotice.total}` ? (
            <div className="fm-cmp-notice">
              <FilePdfOutlined className="fm-cmp-notice-ico" />
              <span>
                PDF 工具：{pdfNotice.pdf ? `${pdfNotice.pdf} 个 PDF` : ''}
                {pdfNotice.pdf && pdfNotice.img ? ' · ' : ''}
                {pdfNotice.img ? `${pdfNotice.img} 张图片` : ''}
              </span>
              <Button size="small" type="primary" onClick={() => go('#/pdftools')}>去处理</Button>
              <Button size="small" type="text" icon={<CloseOutlined />} onClick={() => setPdfDismissed(`pdf-${pdfNotice.total}`)} />
            </div>
          ) : null}
        </div>
      ) : null}
    </>
  );
}
