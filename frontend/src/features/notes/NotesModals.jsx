import React from 'react';
import { Button, Empty, Input, Modal, Select, Spin, Tooltip } from 'antd';
import { FolderAddOutlined } from '@ant-design/icons';
import dayjs from 'dayjs';

/**
 * 笔记页的弹层集合：新建草稿、回收站、未保存离开确认、新建/重命名分组。
 */
export default function NotesModals({
  // 新建笔记
  newNoteDraft,
  setNewNoteDraft,
  newNoteBusy,
  cancelNewNote,
  submitNewNote,
  groups,
  ungrouped,
  inlineGroupOpen,
  setInlineGroupOpen,
  inlineGroupName,
  setInlineGroupName,
  inlineGroupBusy,
  submitInlineGroup,
  // 回收站
  trash,
  setTrash,
  trashBusy,
  restoreTrashNote,
  deleteTrashNote,
  // 未保存确认
  leaving,
  saving,
  onStay,
  onLeave,
  // 新建分组
  groupModalOpen,
  groupAssignUid,
  groupName,
  setGroupName,
  groupBusy,
  submitGroup,
  closeGroupModal,
  // 重命名分组
  renameGroupTarget,
  setRenameGroupTarget,
  renameGroupBusy,
  submitRenameGroup,
}) {
  return (
    <>
      <Modal
        open={newNoteDraft !== null}
        title="新建笔记"
        onCancel={cancelNewNote}
        onOk={submitNewNote}
        okText="创建笔记"
        cancelText="取消"
        confirmLoading={newNoteBusy}
        maskClosable={!newNoteBusy}
        closable={!newNoteBusy}
        keyboard={!newNoteBusy}
        cancelButtonProps={{ disabled: newNoteBusy }}
      >
        <div className="notes-new-folder-row">
          <span className="notes-new-folder-lbl">所属分组</span>
          <Select
            showSearch
            optionFilterProp="label"
            className="notes-new-folder-sel"
            value={newNoteDraft?.folder ?? ''}
            onChange={(val) => setNewNoteDraft((old) => old && { ...old, folder: val ?? '' })}
            options={[
              { value: '', label: `未分组 (${ungrouped || 0})` },
              ...(groups || []).map((g) => ({ value: g.name, label: `${g.name} (${g.count || 0})` })),
            ]}
            aria-label="选择新笔记所属分组"
            virtual={false}
          />
          <Tooltip title="新建分组并选中">
            <Button
              icon={<FolderAddOutlined />}
              onClick={() => setInlineGroupOpen((v) => !v)}
              aria-label="新建分组"
            />
          </Tooltip>
        </div>
        {inlineGroupOpen && (
          <div className="notes-new-inline-group">
            <Input
              size="small"
              autoFocus
              maxLength={60}
              value={inlineGroupName}
              placeholder="输入新分组名，回车创建"
              onChange={(e) => setInlineGroupName(e.target.value)}
              onPressEnter={submitInlineGroup}
            />
            <Button size="small" type="primary" loading={inlineGroupBusy} onClick={submitInlineGroup}>
              创建
            </Button>
            <Button size="small" onClick={() => { setInlineGroupOpen(false); setInlineGroupName(''); }}>
              取消
            </Button>
          </div>
        )}
        <Input
          autoFocus={!inlineGroupOpen}
          value={newNoteDraft?.title || ''}
          maxLength={200}
          placeholder="笔记标题（可选）"
          aria-label="新笔记标题"
          onChange={(e) => setNewNoteDraft((old) => old && { ...old, title: e.target.value })}
          onKeyDown={(e) => {
            if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
              e.preventDefault();
              submitNewNote();
            }
          }}
        />
        <Input.TextArea
          className="notes-new-body"
          value={newNoteDraft?.body || ''}
          rows={7}
          placeholder="写点什么…（支持 Markdown，Ctrl+Enter 快速创建）"
          aria-label="新笔记正文"
          onChange={(e) => setNewNoteDraft((old) => old && { ...old, body: e.target.value })}
          onKeyDown={(e) => {
            if ((e.ctrlKey || e.metaKey) && e.key === 'Enter') {
              e.preventDefault();
              submitNewNote();
            }
          }}
        />
      </Modal>

      <Modal
        open={trash !== null}
        title="笔记回收站"
        footer={null}
        width={600}
        onCancel={() => setTrash(null)}
      >
        <p className="notes-trash-hint">恢复或永久删除会同步到其他设备。旧笔记的附件可能需要重新下载。</p>
        <div className="notes-trash-list">
          {trashBusy && !trash?.length && <div className="notes-trash-empty"><Spin /></div>}
          {!trashBusy && !trash?.length && (
            <div className="notes-trash-empty"><Empty description="回收站为空" /></div>
          )}
          {(trash || []).map((item) => (
            <div key={item.uid} className="notes-trash-row">
              <div className="notes-trash-details">
                <div className="notes-trash-title" title={item.title || '无标题'}>
                  {item.title || '无标题'}
                </div>
                <div className="notes-trash-date">
                  删除于 {dayjs(item.deleted_at).format('YYYY-MM-DD HH:mm')}
                </div>
              </div>
              <div className="notes-trash-actions">
                <Button size="small" disabled={trashBusy} onClick={() => restoreTrashNote(item.uid)}>
                  恢复
                </Button>
                <Button size="small" danger disabled={trashBusy} onClick={() => deleteTrashNote(item)}>
                  删除
                </Button>
              </div>
            </div>
          ))}
        </div>
      </Modal>

      <Modal
        open={leaving}
        title="这篇笔记有未保存的改动"
        onCancel={onStay}
        footer={[
          <Button key="stay" onClick={onStay}>继续编辑</Button>,
          <Button key="drop" danger onClick={() => onLeave(false)}>不保存离开</Button>,
          <Button key="save" type="primary" loading={saving} onClick={() => onLeave(true)}>
            保存并切换
          </Button>,
        ]}
      >
        <p style={{ margin: 0, color: 'var(--text2)' }}>正文还没落盘，先保存再切走吗？</p>
      </Modal>

      <Modal
        open={groupModalOpen}
        title={groupAssignUid ? '新建分组并放入当前笔记' : '新建分组'}
        okText="创建"
        confirmLoading={groupBusy}
        onOk={submitGroup}
        onCancel={closeGroupModal}
      >
        <Input
          autoFocus
          maxLength={60}
          value={groupName}
          placeholder="例如：运维、项目、学习"
          onChange={(e) => setGroupName(e.target.value)}
          onPressEnter={submitGroup}
        />
      </Modal>

      <Modal
        open={renameGroupTarget !== null}
        title="重命名分组"
        okText="保存"
        cancelText="取消"
        confirmLoading={renameGroupBusy}
        onOk={submitRenameGroup}
        onCancel={() => { if (!renameGroupBusy) setRenameGroupTarget(null); }}
      >
        <Input
          autoFocus
          maxLength={60}
          value={renameGroupTarget?.newName || ''}
          placeholder="输入新的分组名称"
          onChange={(e) => setRenameGroupTarget((old) => old && { ...old, newName: e.target.value })}
          onPressEnter={submitRenameGroup}
        />
      </Modal>
    </>
  );
}
