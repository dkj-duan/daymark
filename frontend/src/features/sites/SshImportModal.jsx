import React, { useEffect, useState } from 'react';
import { App, AutoComplete, Button, Checkbox, Empty, Modal, Select, Tag } from 'antd';
import { ApiOutlined, CloudDownloadOutlined, DownOutlined } from '@ant-design/icons';
import { api } from '../../lib/api.js';

export default function SshImportModal({ open, groups = [], onClose, onImported }) {
  const { message } = App.useApp();
  const [hosts, setHosts] = useState([]);
  const [hostId, setHostId] = useState(null);
  const [group, setGroup] = useState('');
  const [sites, setSites] = useState([]);
  const [picked, setPicked] = useState([]);
  const [busy, setBusy] = useState('');

  useEffect(() => {
    if (!open) return;
    api('GET', '/api/ssh/hosts')
      .then((d) => setHosts(d.hosts || []))
      .catch(() => setHosts([]));
  }, [open]);

  const discover = async () => {
    if (!hostId) { message.warning('请先选择一台 SSH 主机'); return; }
    setBusy('scan');
    try {
      const res = await api('POST', '/api/monitors/discover-ssh', { ssh_host_id: hostId });
      const list = res.sites || [];
      setSites(list);
      setPicked(list.filter((s) => !s.exists).map((s) => s.target));
      if (!list.length) message.info('未在 Nginx 配置中发现站点');
    } catch (e) {
      message.error(e.message || '发现站点失败');
    } finally {
      setBusy('');
    }
  };

  const doImport = async () => {
    const chosen = sites.filter((s) => picked.includes(s.target));
    if (!chosen.length) { message.warning('请勾选要导入的站点'); return; }
    setBusy('import');
    try {
      const res = await api('POST', '/api/monitors/import-ssh', {
        ssh_host_id: hostId,
        group: group.trim(),
        sites: chosen,
      });
      message.success(`已导入 ${res.created || 0} 个监控并自动绑定 SSH`);
      onImported?.();
      onClose?.();
    } catch (e) {
      message.error(e.message || '导入失败');
    } finally {
      setBusy('');
    }
  };

  return (
    <Modal
      open={open}
      title={<><CloudDownloadOutlined /> 从 SSH / Nginx 一键发现并导入监控</>}
      onCancel={onClose}
      width={600}
      okText={`导入已选（${picked.length}）`}
      cancelText="取消"
      okButtonProps={{ loading: busy === 'import', disabled: !picked.length }}
      onOk={doImport}
    >
      <div className="sm-import-top">
        <Select
          style={{ flex: 1, minWidth: 200 }}
          placeholder="选择已保存的 Linux SSH 主机"
          value={hostId || undefined}
          onChange={(v) => { setHostId(v || null); setSites([]); setPicked([]); }}
          options={hosts.map((h) => ({ value: h.id, label: `${h.name || h.host} (${h.username}@${h.host})` }))}
        />
        <Button type="primary" icon={<ApiOutlined />} loading={busy === 'scan'} disabled={!hostId} onClick={discover}>
          扫描站点
        </Button>
      </div>
      <div style={{ marginTop: 10 }}>
        <AutoComplete
          allowClear
          style={{ width: '100%' }}
          placeholder="导入后统一分组（可选，下拉选择或直接输入）"
          suffixIcon={<DownOutlined style={{ fontSize: 11, color: 'var(--text3)' }} />}
          value={group}
          onChange={(v) => setGroup(v || '')}
          options={groups.map((g) => ({ value: g, label: g }))}
          filterOption={(input, option) => {
            const q = String(input || '').trim().toLowerCase();
            if (!q || groups.some((g) => g.toLowerCase() === q)) return true;
            return String(option?.value || '').toLowerCase().includes(q);
          }}
        />
      </div>
      <div className="sm-import-list">
        {!sites.length ? (
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="选择 SSH 主机后点击「扫描站点」（纯只读 nginx -T 解析）" />
        ) : sites.map((s) => (
          <label key={s.target} className="sm-import-row">
            <Checkbox
              checked={picked.includes(s.target)}
              onChange={(e) => {
                setPicked((prev) => (e.target.checked ? [...prev, s.target] : prev.filter((x) => x !== s.target)));
              }}
            />
            <div className="sm-import-info">
              <b>{s.target}</b>
              {s.cert_path && <small>{s.cert_path}</small>}
            </div>
            <div className="sm-import-tags">
              {s.ssl && <Tag color="blue" style={{ margin: 0 }}>HTTPS</Tag>}
              {s.exists && <Tag style={{ margin: 0 }}>已存在</Tag>}
            </div>
          </label>
        ))}
      </div>
    </Modal>
  );
}
