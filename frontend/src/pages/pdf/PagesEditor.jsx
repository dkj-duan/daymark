import React, { useEffect, useRef, useState } from 'react';
import { Button, Checkbox, Dropdown, Modal, Space, Tooltip } from 'antd';
import {
  ClearOutlined, CopyOutlined, FileAddOutlined, ReloadOutlined, RotateLeftOutlined,
  RotateRightOutlined, UndoOutlined, RedoOutlined, ZoomInOutlined,
} from '@ant-design/icons';
import { fileUrl } from './constants.js';

export default function PagesEditor({
  editPages, loading, error, onReset,
  history, onCommit, onUndo, onRedo,
}) {
  const dragIdxRef = useRef(null);
  const [dropIdx, setDropIdx] = useState(null);
  const [selected, setSelected] = useState(new Set());
  const [zoomItem, setZoomItem] = useState(null);

  const toggleSelect = (idx) => setSelected((prev) => {
    const next = new Set(prev);
    if (next.has(idx)) next.delete(idx);
    else next.add(idx);
    return next;
  });

  const selectBy = (mode) => {
    if (!editPages) return;
    if (mode === 'all') setSelected(new Set(editPages.map((_, i) => i)));
    else if (mode === 'none') setSelected(new Set());
    else if (mode === 'odd') setSelected(new Set(editPages.map((_, i) => i).filter((i) => i % 2 === 0)));
    else if (mode === 'even') setSelected(new Set(editPages.map((_, i) => i).filter((i) => i % 2 === 1)));
    else if (mode === 'invert') {
      setSelected((prev) => new Set(editPages.map((_, i) => i).filter((i) => !prev.has(i))));
    }
  };

  const applyChange = (fn) => {
    if (!editPages) return;
    onCommit(fn(editPages));
  };

  const rotateAt = (idx, delta = 90) => {
    applyChange((list) => list.map((p, k) => (
      k === idx ? { ...p, rotate: (p.rotate + delta + 360) % 360 } : p
    )));
  };

  const batchRotate = (delta) => {
    if (!editPages?.length) return;
    const targets = selected.size ? selected : new Set(editPages.map((_, i) => i));
    applyChange((list) => list.map((p, k) => (
      targets.has(k) ? { ...p, rotate: (p.rotate + delta + 360) % 360 } : p
    )));
  };

  const removeAt = (idx) => {
    applyChange((list) => list.filter((_, k) => k !== idx));
    setSelected(new Set());
  };

  const batchDelete = () => {
    if (!selected.size || !editPages?.length) return;
    applyChange((list) => list.filter((_, k) => !selected.has(k)));
    setSelected(new Set());
  };

  const duplicateAt = (idx) => {
    applyChange((list) => {
      const next = [...list];
      next.splice(idx + 1, 0, { ...list[idx], uid: `${list[idx].uid || idx}-dup-${Date.now()}` });
      return next;
    });
  };

  const insertBlankAfter = (idx) => {
    applyChange((list) => {
      const next = [...list];
      next.splice(idx + 1, 0, {
        blank: true,
        rotate: 0,
        uid: `blank-${Date.now()}-${Math.random()}`,
      });
      return next;
    });
  };

  const reorder = (from, to) => {
    if (from == null || to == null || from === to) return;
    applyChange((list) => {
      const next = [...list];
      const [moved] = next.splice(from, 1);
      next.splice(to, 0, moved);
      return next;
    });
    setSelected(new Set());
  };

  /* 键盘快捷键：Ctrl+Z / Ctrl+Shift+Z / Ctrl+Y / Ctrl+A / Delete / Esc */
  useEffect(() => {
    const onKey = (e) => {
      const tag = (e.target?.tagName || '').toLowerCase();
      if (tag === 'input' || tag === 'textarea' || e.target?.isContentEditable) return;
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'z') {
        e.preventDefault();
        if (e.shiftKey) onRedo();
        else onUndo();
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'y') {
        e.preventDefault();
        onRedo();
      } else if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === 'a') {
        if (editPages?.length) {
          e.preventDefault();
          setSelected(new Set(editPages.map((_, i) => i)));
        }
      } else if ((e.key === 'Delete' || e.key === 'Backspace') && selected.size) {
        e.preventDefault();
        batchDelete();
      } else if (e.key === 'Escape' && selected.size) {
        setSelected(new Set());
      }
    };
    window.addEventListener('keydown', onKey);
    return () => window.removeEventListener('keydown', onKey);
  });

  const selectMenu = {
    items: [
      { key: 'all', label: '全选（Ctrl+A）' },
      { key: 'odd', label: '奇数页' },
      { key: 'even', label: '偶数页' },
      { key: 'invert', label: '反选' },
      { key: 'none', label: '取消选择（Esc）' },
    ],
    onClick: ({ key }) => selectBy(key),
  };

  return (
    <div className="card pdfs-pages">
      <div className="pdfs-pages-head">
        <Space size={8} wrap>
          <span>页面编辑</span>
          <span className="pdfs-hint">
            共 {editPages?.length ?? 0} 页{selected.size ? ` · 已选 ${selected.size} 页` : ''}
          </span>
          <Dropdown menu={selectMenu} trigger={['click']}>
            <Button size="small" disabled={!editPages?.length}>选择</Button>
          </Dropdown>
        </Space>
        <Space size={4} wrap>
          <Tooltip title="左旋 90°（未选择则全部）">
            <Button size="small" icon={<RotateLeftOutlined />} disabled={!editPages?.length} onClick={() => batchRotate(-90)} />
          </Tooltip>
          <Tooltip title="右旋 90°（未选择则全部）">
            <Button size="small" icon={<RotateRightOutlined />} disabled={!editPages?.length} onClick={() => batchRotate(90)} />
          </Tooltip>
          <Tooltip title="删除所选（Delete）">
            <Button size="small" danger icon={<ClearOutlined />} disabled={!selected.size} onClick={batchDelete} />
          </Tooltip>
          <Tooltip title="撤销（Ctrl+Z）">
            <Button size="small" icon={<UndoOutlined />} disabled={!history.past.length} onClick={onUndo} />
          </Tooltip>
          <Tooltip title="重做（Ctrl+Shift+Z）">
            <Button size="small" icon={<RedoOutlined />} disabled={!history.future.length} onClick={onRedo} />
          </Tooltip>
          <Button size="small" icon={<ReloadOutlined />} disabled={!editPages || loading} onClick={() => { setSelected(new Set()); onReset(); }}>
            重置
          </Button>
        </Space>
      </div>

      {loading ? (
        <div className="pdfs-pages-loading"><ReloadOutlined spin /> 正在渲染缩略图…</div>
      ) : error ? (
        <div className="pdfs-pages-loading">{error}</div>
      ) : (
        <div className="pdfs-pages-scroll pdfs-scroll">
          <div className="pdfs-pages-grid">
            {(editPages || []).map((p, i) => {
              const isSel = selected.has(i);
              const isDrop = dropIdx === i && dragIdxRef.current !== null && dragIdxRef.current !== i;
              return (
                <div
                  key={p.uid || `${p.blank ? 'b' : p.page}-${i}`}
                  className={`pdfs-page-card${isSel ? ' sel' : ''}${isDrop ? ' drop-over' : ''}`}
                  draggable
                  onDragStart={(e) => {
                    dragIdxRef.current = i;
                    e.dataTransfer.effectAllowed = 'move';
                  }}
                  onDragOver={(e) => {
                    if (dragIdxRef.current == null) return;
                    e.preventDefault();
                    setDropIdx(i);
                  }}
                  onDragLeave={() => { if (dropIdx === i) setDropIdx(null); }}
                  onDrop={(e) => {
                    e.preventDefault();
                    const from = dragIdxRef.current;
                    dragIdxRef.current = null;
                    setDropIdx(null);
                    reorder(from, i);
                  }}
                  onDragEnd={() => { dragIdxRef.current = null; setDropIdx(null); }}
                  onClick={() => toggleSelect(i)}
                >
                  <div className="ph">
                    {p.blank ? (
                      <div className="pdfs-blank-thumb">空白页</div>
                    ) : (
                      <img
                        src={fileUrl(p.thumb)}
                        alt={`第${p.page}页`}
                        style={{
                          transform: `rotate(${p.rotate}deg)`,
                          ...(p.rotate % 180 === 90 ? { width: 'auto', height: 96 } : {}),
                        }}
                      />
                    )}
                    <span className="no">
                      {i + 1}
                      {p.blank ? ' · 空白' : p.page !== i + 1 ? ` (原${p.page})` : ''}
                      {p.rotate ? ` · ${p.rotate}°` : ''}
                    </span>
                    <Checkbox
                      className="sel-box"
                      checked={isSel}
                      onClick={(e) => e.stopPropagation()}
                      onChange={() => toggleSelect(i)}
                    />
                  </div>
                  <div className="ops" onClick={(e) => e.stopPropagation()}>
                    {!p.blank && (
                      <Tooltip title="放大预览">
                        <Button size="small" type="text" icon={<ZoomInOutlined />} onClick={() => setZoomItem(p)} />
                      </Tooltip>
                    )}
                    <Tooltip title="旋转 90°">
                      <Button size="small" type="text" icon={<RotateRightOutlined />} onClick={() => rotateAt(i, 90)} />
                    </Tooltip>
                    <Tooltip title="复制此页">
                      <Button size="small" type="text" icon={<CopyOutlined />} onClick={() => duplicateAt(i)} />
                    </Tooltip>
                    <Tooltip title="在后插入空白页">
                      <Button size="small" type="text" icon={<FileAddOutlined />} onClick={() => insertBlankAfter(i)} />
                    </Tooltip>
                    <Tooltip title="删除">
                      <Button size="small" type="text" danger icon={<ClearOutlined />} onClick={() => removeAt(i)} />
                    </Tooltip>
                  </div>
                </div>
              );
            })}
          </div>
        </div>
      )}

      <Modal
        open={!!zoomItem}
        title={zoomItem ? `原第 ${zoomItem.page} 页预览` : ''}
        footer={null}
        onCancel={() => setZoomItem(null)}
        width={680}
        centered
      >
        {zoomItem && (
          <div style={{ textAlign: 'center', padding: 12 }}>
            <img
              src={fileUrl(zoomItem.thumb)}
              alt={`第${zoomItem.page}页`}
              style={{
                maxWidth: '100%',
                maxHeight: '70vh',
                transform: `rotate(${zoomItem.rotate}deg)`,
                border: '1px solid var(--border)',
                borderRadius: 8,
              }}
            />
          </div>
        )}
      </Modal>
    </div>
  );
}
