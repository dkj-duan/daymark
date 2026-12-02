import React, { useEffect, useRef, useState } from 'react';

export default function ClipboardImagePreview({ imageId, onClose }) {
  const dialogRef = useRef(null);
  const [actualSize, setActualSize] = useState(false);
  const [failed, setFailed] = useState(false);

  useEffect(() => { dialogRef.current?.showModal(); }, []);

  return (
    <dialog className="cb-preview" ref={dialogRef} aria-label="图片预览" onClose={onClose}>
      <div className="cb-preview-head">
        <button type="button" className="cb-action" onClick={() => setActualSize(!actualSize)}
          disabled={failed}>{actualSize ? '适应窗口' : '原始尺寸'}</button>
        <button type="button" className="cb-action" autoFocus
          onClick={() => dialogRef.current?.close()}>关闭</button>
      </div>
      <div className={`cb-preview-body${actualSize ? ' actual' : ''}`}>
        {failed ? <span role="status">图片已不存在或无法读取</span> : (
          <img src={`/api/clipboard/image/${imageId}.png?size=original`}
            alt="剪贴板原图" onError={() => setFailed(true)} />
        )}
      </div>
    </dialog>
  );
}
