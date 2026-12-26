import React, { useState } from 'react';
import { App, Alert, Button, Checkbox, Input, Modal, Select, Space } from 'antd';
import { api } from '../../../lib/api.js';

export default function BackupSettings() {
  const { message } = App.useApp();
  const [open, setOpen] = useState(false);
  const [backups, setBackups] = useState([]);
  const [selected, setSelected] = useState('');
  const [checking, setChecking] = useState(false);
  const [preview, setPreview] = useState(null);
  const [target, setTarget] = useState('');
  const [activate, setActivate] = useState(false);
  const [restoring, setRestoring] = useState(false);
  const [result, setResult] = useState(null);

  const showBackups = async () => {
    try {
      const { items } = await api('GET', '/api/data-dir/backups');
      setBackups(items);
      setSelected(items[0]?.id || '');
      setPreview(null);
      setResult(null);
      setTarget('');
      setActivate(false);
      setOpen(true);
    } catch (error) {
      message.error(error.message || '无法读取备份');
    }
  };

  const check = async () => {
    setChecking(true);
    setPreview(null);
    try {
      setPreview(await api('GET', `/api/data-dir/backups/check?id=${encodeURIComponent(selected)}`));
    } catch (error) {
      message.error(error.message || '校验失败');
    } finally {
      setChecking(false);
    }
  };

  const pickFolder = async () => {
    try {
      const folder = await window.pywebview.api.pick_folder();
      if (folder) setTarget(folder);
    } catch (error) {
      message.error(error.message || '无法打开目录选择器');
    }
  };

  const restore = async () => {
    setRestoring(true);
    try {
      setResult(await api('POST', '/api/data-dir/backups/restore', { id: selected, target, activate }));
    } catch (error) {
      message.error(error.message || '恢复失败');
    } finally {
      setRestoring(false);
    }
  };

  return (
    <div className="backup-settings-entry">
      <Button size="small" onClick={showBackups}>查看备份</Button>
      <Modal title="本地备份" open={open} onCancel={() => setOpen(false)} closable={!restoring}
        maskClosable={!restoring} footer={null} keyboard={!restoring}>
        {backups.length ? (
          <Space direction="vertical" size="middle" style={{ width: '100%' }}>
            <Space wrap>
              <Select className="w-lg" value={selected} disabled={checking || restoring || !!result}
                onChange={(id) => { setSelected(id); setPreview(null); }}
                options={backups.map((entry) => ({ value: entry.id, label: `${new Date(entry.created_at).toLocaleString()}${entry.legacy ? ' · 仅数据库' : ''}` }))} />
              <Button loading={checking} disabled={restoring || !!result} onClick={check}>校验备份</Button>
            </Space>
            {preview?.legacy && <Alert type={preview.database_ok ? 'info' : 'error'}
              message={preview.database_ok ? '旧版备份只含数据库，校验通过' : '数据库校验失败'} />}
            {preview && !preview.legacy && !preview.can_restore && <Alert type="error" message="备份校验失败"
              description={preview.problems.slice(0, 4).join('、')} />}
            {preview?.can_restore && preview.database_only && <Alert type="warning"
              message="数据库备份校验通过"
              description="恢复后可读取数据库里的内容。附件、图片和录屏需要单独找回。" />}
            {preview?.can_restore && !preview.database_only && <Alert type={preview.missing?.length ? 'warning' : 'success'}
              message={preview.missing?.length ? `备份校验通过，制作备份时有 ${preview.missing.length} 个源文件已缺失` : '备份校验通过'} />}
            {preview?.can_restore && !result && <Space direction="vertical" style={{ width: '100%' }}>
              <Space.Compact style={{ width: '100%' }}>
                <Input value={target} disabled={restoring} onChange={(e) => setTarget(e.target.value)}
                  placeholder="恢复到一个空目录" aria-label="恢复目录" />
                {window.pywebview?.api?.pick_folder && <Button disabled={restoring} onClick={pickFolder}>选择目录</Button>}
              </Space.Compact>
              <Checkbox checked={activate} disabled={restoring} onChange={(e) => setActivate(e.target.checked)}>
                下次启动时使用恢复后的数据
              </Checkbox>
              <Button type="primary" disabled={!target.trim()} loading={restoring} onClick={restore}>恢复到新目录</Button>
            </Space>}
            {result && <Alert type="success" message="恢复完成" description={result.activated
              ? `已保存到 ${result.target}，下次启动时启用。`
              : `已保存到 ${result.target}。`} />}
          </Space>
        ) : <Alert type="info" message="目前没有本地备份" />}
      </Modal>
    </div>
  );
}
