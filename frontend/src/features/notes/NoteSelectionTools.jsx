import React, { useRef, useState } from 'react';
import { createPortal } from 'react-dom';
import { isTextSelection } from '@tiptap/core';
import { BubbleMenu } from '@tiptap/react';
import { Button, Input, Modal } from 'antd';
import { EditorFormatButtons } from '../../components/EditorFormatButtons.jsx';

export function hasNoteTextSelection({ doc, selection }) {
  return isTextSelection(selection) && !selection.empty
    && doc.textBetween(selection.from, selection.to, ' ').trim().length > 0;
}

export function NoteSelectionTools({ editor, onLink }) {
  const [portalHost, setPortalHost] = useState(null);
  return (
    <BubbleMenu editor={editor} pluginKey="noteSelectionTools" updateDelay={100}
      shouldShow={({ editor: active, view, state, element }) => (
        active.isEditable && (view.hasFocus() || element.contains(document.activeElement))
        && hasNoteTextSelection(state)
      )}
      tippyOptions={{ appendTo: () => document.body, maxWidth: 'none', zIndex: 401, duration: [120, 70] }}>
      {/* Tiptap 将整个菜单搬到 body，Portal 让 React 的事件仍绑定到菜单内部。 */}
      <div ref={setPortalHost} />
      {portalHost && createPortal(<div className="ntt-selection-tools" role="toolbar" aria-label="选区格式">
        <EditorFormatButtons editor={editor} onLink={onLink} />
      </div>, portalHost)}
    </BubbleMenu>
  );
}

export function NoteLinkDialog({ request, onChange, onApply, onRemove, onClose }) {
  const input = useRef(null);
  return (
    <Modal open={Boolean(request)} title="编辑链接" width={420} centered destroyOnHidden
      focusTriggerAfterClose={false}
      afterOpenChange={(open) => { if (open) input.current?.focus({ cursor: 'all' }); }}
      onCancel={onClose} onOk={onApply} cancelText="取消" okText="应用"
      okButtonProps={{ disabled: !request?.href.trim() }}
      footer={request?.canRemove ? (buttons) => <><Button onClick={onRemove}>移除链接</Button>{buttons}</> : undefined}>
      <Input ref={input} aria-label="链接地址" placeholder="https://example.com"
        value={request?.href ?? ''} onChange={(event) => onChange(event.target.value)}
        onPressEnter={onApply} />
    </Modal>
  );
}
