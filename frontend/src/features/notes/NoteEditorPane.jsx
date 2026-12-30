import React from 'react';
import { Button, Empty, Space, Spin, Tooltip } from 'antd';
import {
  CheckSquareOutlined, DeleteOutlined, FolderAddOutlined, HistoryOutlined,
  LinkOutlined, PictureOutlined, PlusOutlined, ProfileOutlined, SnippetsOutlined,
} from '@ant-design/icons';
import TiptapEditor from '../../components/TiptapEditor.jsx';
import NoteExport from './NoteExport.jsx';
import NoteMetadata from './NoteMetadata.jsx';

/**
 * 笔记页右侧主编辑区：空态 / 自动打开加载态 / 标题操作栏 + 元数据 + TipTap 编辑器 + 状态栏。
 */
export default function NoteEditorPane({
  openUid,
  autoPending,
  items,
  focusNow,
  title,
  onTitleChange,
  onTitleBlur,
  beforeExport,
  openTodoFromNote,
  openTemplates,
  openLinks,
  openHistory,
  loadingNote,
  headingsCount,
  outlineVisible,
  outlineControlId,
  toggleOutline,
  doDelete,
  current,
  go,
  group,
  noteTags,
  groupOptions,
  tags,
  onGroupChange,
  onTagsChange,
  onCreateGroup,
  editorScrollRef,
  onEditorScroll,
  body,
  onEditorReady,
  openNote,
  onEditorChange,
  saveNow,
  handleFiles,
  summonAi,
  onCtxRelay,
  toggleAi,
  onPickImages,
  dirty,
  status,
  liveCount,
  imgCount,
  createNote,
  openGroupModal,
}) {
  if (!openUid) {
    if (autoPending) {
      return (
        <div className="notes-main-empty" aria-label="正在打开笔记">
          <Spin size="large" />
        </div>
      );
    }
    return (
      <div className="notes-main-empty">
        <Empty
          image={Empty.PRESENTED_IMAGE_SIMPLE}
          description={items?.length ? '从左侧选择一篇笔记，或新建一篇' : '还没有笔记'}
        />
        <Space size={8}>
          <Button type="primary" icon={<PlusOutlined />} onClick={() => createNote()}>新建笔记</Button>
          <Button icon={<SnippetsOutlined />} onClick={openTemplates}>从模板新建</Button>
          <Button icon={<FolderAddOutlined />} onClick={() => openGroupModal()}>新建分组</Button>
        </Space>
      </div>
    );
  }

  return (
    <div className={`notes-full${focusNow === `note-${openUid}` ? ' focus-hit' : ''}`}>
      <div className="fit-none nf-top">
        <input
          className="nf-title"
          placeholder="无标题"
          value={title}
          maxLength={200}
          onChange={onTitleChange}
          onBlur={onTitleBlur}
        />
        <div className="nf-ops">
          <Tooltip title="导出这篇笔记">
            <NoteExport noteUid={openUid} beforeStart={beforeExport} />
          </Tooltip>
          <Tooltip title="从选中文字创建待办">
            <Button
              size="small"
              type="text"
              icon={<CheckSquareOutlined />}
              onClick={openTodoFromNote}
              aria-label="从笔记创建待办"
            />
          </Tooltip>
          <Tooltip title="模板库（插入模板或将当前笔记存为模板）">
            <Button
              size="small"
              type="text"
              icon={<SnippetsOutlined />}
              onClick={openTemplates}
              aria-label="笔记模板库"
            />
          </Tooltip>
          <Tooltip title="插入链接或查看反向引用（正文中也可输入 [[ 实时联想）">
            <Button
              size="small"
              type="text"
              icon={<LinkOutlined />}
              onClick={openLinks}
              aria-label="关联笔记"
            />
          </Tooltip>
          <Tooltip title="查看版本历史">
            <Button
              size="small"
              type="text"
              icon={<HistoryOutlined />}
              onClick={() => openHistory()}
              aria-label="查看版本历史"
            />
          </Tooltip>
          {!loadingNote && headingsCount > 0 && (
            <Tooltip title={outlineVisible ? '隐藏大纲' : '显示大纲'}>
              <Button
                size="small"
                className={`icon-only notes-outline-toggle${outlineVisible ? ' is-on' : ''}`}
                type="text"
                icon={<ProfileOutlined />}
                onClick={toggleOutline}
                aria-expanded={outlineVisible}
                aria-controls={outlineVisible ? outlineControlId : undefined}
                aria-label={outlineVisible ? '隐藏大纲' : '显示大纲'}
              />
            </Tooltip>
          )}
          <span className="nf-ops-sep" aria-hidden="true" />
          <Button
            size="small"
            className="icon-only"
            title="删除这篇笔记"
            danger
            type="text"
            icon={<DeleteOutlined />}
            onClick={doDelete}
            aria-label="删除这篇笔记"
          />
        </div>
      </div>

      {current?.uid === openUid ? (
        <NoteMetadata
          key={openUid}
          noteUid={openUid}
          go={go}
          value={{ group, tags: noteTags }}
          groups={groupOptions}
          availableTags={tags}
          onGroupChange={onGroupChange}
          onTagsChange={onTagsChange}
          onCreateGroup={() => onCreateGroup(openUid)}
        />
      ) : <div className="nf-metadata" aria-hidden="true" />}

      <div className="ne-editor" ref={editorScrollRef} onScroll={onEditorScroll}>
        {loadingNote && (
          <div className="ne-loading" aria-label="正在加载笔记">
            <Spin size="large" />
          </div>
        )}
        <TiptapEditor
          key={`ntt-${openUid}`}
          value={body}
          noteTools
          currentNoteUid={openUid}
          placeholder="开始写笔记，输入 / 插入块，输入 [[ 联想双链笔记"
          onReady={onEditorReady}
          onOpenNote={openNote}
          onChange={onEditorChange}
          onSaveShortcut={saveNow}
          onImages={handleFiles}
          onSpaceSummon={summonAi}
          onContextMenuRelay={onCtxRelay}
          onAiToggle={toggleAi}
          onPickImages={onPickImages}
        />
      </div>

      <div className="notes-statusbar">
        <span className={`sb-status${dirty ? ' dirty' : ''}`}>{status}</span>
        <span className="sb-sep">·</span>
        <span>{liveCount} 字</span>
        <span className="sb-flex" />
        {imgCount > 0 && (
          <span className="sb-item" title="正文图片"><PictureOutlined /> {imgCount}</span>
        )}
      </div>
    </div>
  );
}
