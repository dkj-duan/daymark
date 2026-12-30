import React from 'react';
import { Alert, Button, Popconfirm, Space } from 'antd';
import { ExclamationCircleFilled } from '@ant-design/icons';

/**
 * 笔记页顶部状态横幅：并发冲突 / 保存与草稿异常 / 云同步状态 / 远端更新提示。
 */
export default function NotesBanners({
  conflicts,
  openUid,
  openNote,
  openHistory,
  acknowledgeConflict,
  saveError,
  draftError,
  compareSaved,
  saving,
  saveNow,
  syncStatusError,
  loadSyncInfo,
  remoteChanged,
  dirty,
  loadLatest,
}) {
  return (
    <>
      {conflicts.length > 0 && (
        <Alert
          className="fit-none notes-conflict"
          type="warning"
          showIcon
          icon={<ExclamationCircleFilled />}
          message={`同步检测到 ${conflicts.length} 处并发修改，已保留本机旧版本`}
          description={conflicts.map((c) => (
            <div key={c.revision_id} className="conflict-row">
              <span className="conflict-title">{c.title}</span>
              <Space size={6}>
                <Button size="small" onClick={() => openNote(c.uid)}>打开</Button>
                {openUid === c.uid && (
                  <Button size="small" type="primary" onClick={() => openHistory(c.revision_id)}>
                    比较版本
                  </Button>
                )}
                <Popconfirm
                  title="标记为已处理？"
                  description="冲突提醒将移除，历史版本仍会保留。"
                  onConfirm={() => acknowledgeConflict(c.revision_id)}
                  okText="确认"
                  cancelText="取消"
                >
                  <Button size="small">已处理</Button>
                </Popconfirm>
              </Space>
            </div>
          ))}
        />
      )}
      {(saveError || draftError) && (
        <Alert
          className="fit-none"
          type="error"
          showIcon
          message={saveError ? `笔记保存失败：${saveError}` : draftError}
          description={saveError && draftError ? draftError : undefined}
          action={saveError && (
            <Space>
              <Button size="small" onClick={compareSaved}>对照已保存版本</Button>
              <Button size="small" loading={saving} onClick={saveNow}>重试保存</Button>
            </Space>
          )}
        />
      )}
      {syncStatusError && (
        <Alert
          className="fit-none"
          type="warning"
          showIcon
          message={`无法读取云同步状态：${syncStatusError}`}
          action={<Button size="small" onClick={loadSyncInfo}>重试</Button>}
        />
      )}
      {remoteChanged && (
        <Alert
          className="fit-none"
          type="warning"
          showIcon
          message="这篇笔记在其他地方有更新，当前编辑内容尚未替换。"
          action={(
            <Button size="small" onClick={dirty ? compareSaved : loadLatest}>
              {dirty ? '比较并处理' : '加载最新版本'}
            </Button>
          )}
        />
      )}
    </>
  );
}
