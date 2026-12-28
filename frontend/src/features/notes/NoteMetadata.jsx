/* 笔记分组和标签的预览与编辑界面，变更由 NotesTab 的自动保存处理。 */
import React, { useEffect, useId, useRef, useState } from 'react';
import { Button, Select, Tooltip } from 'antd';
import { CheckOutlined, EditOutlined, FolderAddOutlined, FolderOpenOutlined } from '@ant-design/icons';
import ProjectTagPicker from '../../components/ProjectTagPicker.jsx';

export default function NoteMetadata({ value, groups, availableTags, onGroupChange, onTagsChange, onCreateGroup, noteUid, go }) {
  const [isEditing, setEditing] = useState(false);
  const groupInput = useRef(null);
  const contentId = useId();
  const { group, tags } = value;
  const tagNames = [...new Set(tags.split(',').map((tag) => tag.trim()).filter(Boolean))];

  useEffect(() => {
    if (isEditing) groupInput.current?.focus();
  }, [isEditing]);

  return (
    <div className={`nf-metadata${isEditing ? ' is-editing' : ''}`}>
      <div id={contentId} className={isEditing ? 'nf-meta-fields' : 'nf-meta-preview'}>
        {isEditing ? (
          <>
            <div className="nf-meta-group-field">
              <Select
                ref={groupInput}
                showSearch
                optionFilterProp="label"
                size="small"
                className="nf-group"
                value={group}
                onChange={onGroupChange}
                options={groups}
                aria-label="笔记分组"
                virtual={false}
              />
              <Tooltip title="新建分组并移入当前笔记">
                <Button size="small" className="nf-group-add" type="text" icon={<FolderAddOutlined />}
                  aria-label="新建分组" onClick={onCreateGroup} />
              </Tooltip>
            </div>
            <Select mode="tags" size="small" className="nf-tags" value={tagNames}
              onChange={onTagsChange} options={availableTags.map(({ tag }) => ({ value: tag, label: tag }))}
              placeholder="添加标签，回车确认" tokenSeparators={[',']} aria-label="笔记标签" virtual={false} />
          </>
        ) : (
          <>
            <Tooltip title="点击修改分组或标签">
              <button
                type="button"
                className="nf-meta-folder is-clickable"
                onClick={() => setEditing(true)}
              >
                <FolderOpenOutlined /><span>{group || '未分组'}</span>
              </button>
            </Tooltip>
            {tagNames.length > 0 && (
              <ul className="nf-meta-tag-list" aria-label="笔记标签">
                {tagNames.map((tag) => <li className="nf-meta-tag" key={tag}>{tag}</li>)}
              </ul>
            )}
            {noteUid && <ProjectTagPicker kind="note" entityId={noteUid} go={go} />}
          </>
        )}
      </div>
      <Button size="small" type={isEditing ? 'default' : 'text'} className="nf-meta-toggle"
        icon={isEditing ? <CheckOutlined /> : <EditOutlined />} aria-controls={contentId} aria-expanded={isEditing}
        aria-label={isEditing ? '完成分组和标签编辑' : '编辑分组和标签'}
        onClick={() => setEditing(!isEditing)}>
        {isEditing ? '完成' : '编辑'}
      </Button>
    </div>
  );
}
