import React, { useEffect, useState } from 'react';
import { App as AntApp, Button, Checkbox, Empty, Modal, Spin, Tag } from 'antd';
import { api } from '../../lib/api.js';
import { envMeta } from './sshEnv.js';

/**
 * 扫描并批量导入本机 ~/.ssh/config 主机配置（只读解析，不触碰私钥内容）。
 */
export default function SshConfigImportModal({ open, onClose, onImported }) {
  const { message } = AntApp.useApp();
  const [loading, setLoading] = useState(false);
  const [importing, setImporting] = useState(false);
  const [path, setPath] = useState('');
  const [entries, setEntries] = useState([]);
  const [selected, setSelected] = useState([]);

  useEffect(() => {
    if (!open) return;
    let alive = true;
    setLoading(true);
    api('GET', '/api/ssh/config/scan')
      .then((d) => {
        if (!alive) return;
        const list = d?.entries || [];
        setPath(d?.path || '~/.ssh/config');
        setEntries(list);
        setSelected(list.filter((e) => e.suggested).map((e) => e.alias));
      })
      .catch((e) => {
        if (alive) message.error(e.message || '扫描 SSH config 失败');
      })
      .finally(() => { if (alive) setLoading(false); });
    return () => { alive = false; };
  }, [open, message]);

  const toggle = (alias) => {
    setSelected((prev) => (prev.includes(alias) ? prev.filter((x) => x !== alias) : [...prev, alias]));
  };

  const handleImport = async () => {
    const picked = entries.filter((e) => selected.includes(e.alias));
    if (!picked.length) { message.warning('请先勾选至少一台主机'); return; }
    setImporting(true);
    try {
      const d = await api('POST', '/api/ssh/config/import', { entries: picked });
      message.success(`已导入 ${d.added || 0} 台主机${d.skipped ? `（跳过 ${d.skipped} 台重复/无效）` : ''}`);
      onImported?.(d.hosts || []);
      onClose();
    } catch (e) {
      message.error(e.message || '导入失败');
    } finally {
      setImporting(false);
    }
  };

  return (
    <Modal
      title="从 ~/.ssh/config 导入主机"
      open={open}
      onCancel={onClose}
      onOk={handleImport}
      okText={`导入所选（${selected.length}）`}
      cancelText="取消"
      confirmLoading={importing}
      okButtonProps={{ disabled: !selected.length || loading }}
      width={600}
      destroyOnClose
    >
      <div className="ssh-cfg-meta">
        <span>配置路径：<code>{path || '~/.ssh/config'}</code></span>
        {entries.length > 0 && (
          <Button
            size="small"
            type="link"
            onClick={() => setSelected(
              selected.length === entries.filter((e) => !e.already_exists).length
                ? []
                : entries.filter((e) => !e.already_exists).map((e) => e.alias),
            )}
          >
            {selected.length === entries.filter((e) => !e.already_exists).length ? '全不选' : '全选未导入'}
          </Button>
        )}
      </div>
      {loading ? (
        <div style={{ padding: 32, textAlign: 'center' }}><Spin /></div>
      ) : !entries.length ? (
        <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="未在 ~/.ssh/config 中发现可导入的主机配置" />
      ) : (
        <div className="ssh-cfg-list">
          {entries.map((e) => {
            const meta = envMeta(e.env_tag);
            const checked = selected.includes(e.alias);
            return (
              <label key={e.alias} className={`ssh-cfg-row${e.already_exists ? ' is-dup' : ''}`}>
                <Checkbox
                  checked={checked}
                  disabled={e.already_exists}
                  onChange={() => toggle(e.alias)}
                />
                <div className="ssh-cfg-info">
                  <div className="ssh-cfg-title">
                    <b>{e.alias}</b>
                    {meta.short && <Tag className={`ssh-env-tag is-${meta.tone}`}>{meta.short}</Tag>}
                    {e.proxy_jump && <Tag>跳板: {e.proxy_jump}</Tag>}
                    {e.already_exists && <Tag>已存在</Tag>}
                  </div>
                  <div className="ssh-cfg-sub">
                    {e.username}@{e.host}:{e.port}
                    {e.key_path ? ` · 私钥${e.key_exists ? '' : '(未找到文件)'}` : ' · 密码认证'}
                  </div>
                </div>
              </label>
            );
          })}
        </div>
      )}
    </Modal>
  );
}
