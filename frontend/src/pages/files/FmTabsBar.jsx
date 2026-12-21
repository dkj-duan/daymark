import React, { useState } from 'react';
import { CloseOutlined, FolderOutlined, HomeOutlined, PlusOutlined } from '@ant-design/icons';
import { baseName } from '../../features/files/fmShared.jsx';

/** 多标签栏（Win11 资源管理器 / Files App 风格）：支持新建、关闭、切换及拖入文件移动/复制。 */
export default function FmTabsBar({
  tabs, activeId, onSwitch, onAdd, onClose, onDropOnTab,
}) {
  const [overId, setOverId] = useState(null);

  return (
    <div className="fm-tabs" role="tablist" aria-label="文件标签页">
      <div className="fm-tabs-track fm-scroll-x">
        {tabs.map((tab) => {
          const isAct = tab.id === activeId;
          const label = tab.path ? (baseName(tab.path) || tab.path) : '起始页';
          const canDrop = !!tab.path && !isAct;
          return (
            <div
              key={tab.id}
              role="tab"
              aria-selected={isAct}
              className={`fm-tab${isAct ? ' on' : ''}${overId === tab.id ? ' drop-target' : ''}`}
              title={tab.path || '起始页（驱动器与常用位置）'}
              onClick={() => onSwitch(tab.id)}
              onAuxClick={(e) => {
                if (e.button === 1 && tabs.length > 1) {
                  e.preventDefault();
                  onClose(tab.id);
                }
              }}
              onDragOver={(e) => {
                if (!canDrop || !e.dataTransfer.types.includes('application/x-vigil-fm')) return;
                e.preventDefault();
                e.dataTransfer.dropEffect = e.ctrlKey ? 'copy' : 'move';
                setOverId(tab.id);
              }}
              onDragLeave={() => { if (overId === tab.id) setOverId(null); }}
              onDrop={(e) => {
                setOverId(null);
                if (!canDrop) return;
                const raw = e.dataTransfer.getData('application/x-vigil-fm');
                if (!raw) return;
                e.preventDefault();
                e.stopPropagation();
                try {
                  const items = JSON.parse(raw);
                  if (Array.isArray(items) && items.length) {
                    onDropOnTab(items, tab.path, e.ctrlKey ? 'copy' : 'move');
                  }
                } catch { /* ignore */ }
              }}
            >
              {tab.path ? <FolderOutlined className="fm-tab-ico" /> : <HomeOutlined className="fm-tab-ico" />}
              <span className="fm-tab-lbl">{label}</span>
              {tabs.length > 1 && (
                <button
                  type="button"
                  className="fm-tab-x"
                  title="关闭标签页（Ctrl+W）"
                  onClick={(e) => { e.stopPropagation(); onClose(tab.id); }}
                >
                  <CloseOutlined />
                </button>
              )}
            </div>
          );
        })}
      </div>
      <button
        type="button"
        className="fm-tab-add"
        title="新建标签页（Ctrl+T）"
        onClick={onAdd}
      >
        <PlusOutlined />
      </button>
    </div>
  );
}
