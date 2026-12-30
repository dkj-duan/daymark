import React, { useEffect, useState } from 'react';
import { App as AntApp, Button, Input, InputNumber, Modal, Radio, Select } from 'antd';
import ProjectTagPicker from '../components/ProjectTagPicker.jsx';
import { ENV_OPTIONS } from '../features/ssh/sshEnv.js';
import { api } from '../lib/api.js';

/* 主机新建/编辑弹窗。表单状态在父级（hostModal），这里纯受控渲染：
   编辑时密码留空 = 保留原密码（后端约定，见 api_ssh.ssh_host_save）。
   布局约定：必填在上（名称 / 主机:端口 / 用户名:认证 / 凭据），可选靠后（环境/跳板机/分组/项目）。 */
export default function SshHostModal({ form, hosts, onChange, onSave, onClose }) {
  const { message } = AntApp.useApp();
  const [vaultState, setVaultState] = useState({ locked: true, has_vault: false, items: [] });
  const [masterInput, setMasterInput] = useState('');
  const [unlocking, setUnlocking] = useState(false);

  const loadVault = async (aliveRef) => {
    try {
      const st = await api('GET', '/api/passwords/status');
      if (aliveRef && !aliveRef.current) return;
      if (st?.has_vault && !st.locked) {
        const d = await api('GET', '/api/passwords/items').catch(() => ({ items: [] }));
        if (!aliveRef || aliveRef.current) {
          setVaultState({ locked: false, has_vault: true, items: d.items || [] });
        }
      } else {
        setVaultState({ locked: true, has_vault: !!st?.has_vault, items: [] });
      }
    } catch {
      if (!aliveRef || aliveRef.current) {
        setVaultState({ locked: true, has_vault: false, items: [] });
      }
    }
  };

  useEffect(() => {
    if (!form) return undefined;
    setMasterInput('');
    const aliveRef = { current: true };
    loadVault(aliveRef);
    return () => { aliveRef.current = false; };
  }, [!!form]); // eslint-disable-line react-hooks/exhaustive-deps

  const unlockVaultInline = async () => {
    if (!masterInput) { message.warning('请输入密码库主密码'); return; }
    setUnlocking(true);
    try {
      await api('POST', '/api/passwords/unlock', { master: masterInput });
      setMasterInput('');
      await loadVault(null);
      message.success('密码库已解锁（10 分钟无操作自动锁定）');
    } catch (e) {
      message.error(e.message || '解锁失败');
    } finally {
      setUnlocking(false);
    }
  };

  const jumpOptions = [
    { value: 0, label: '直连（不使用跳板机）' },
    ...hosts
      .filter((h) => !form?.id || h.id !== form.id)
      .map((h) => ({ value: h.id, label: `${h.name || h.host}（${h.username}@${h.host}:${h.port}）` })),
  ];
  const vaultOptions = [
    { value: '', label: '不引用（使用上方本机独立密码）' },
    ...vaultState.items.map((it) => ({
      value: it.id,
      label: `${it.title}${it.username ? `（${it.username}）` : ''}`,
    })),
  ];
  if (form?.vault_item_id && !vaultOptions.some((o) => o.value === form.vault_item_id)) {
    vaultOptions.push({
      value: form.vault_item_id,
      label: `已关联密码库条目（#${String(form.vault_item_id).slice(0, 8)}，解锁后可见名称）`,
    });
  }
  return (
    <Modal title={form?.id ? '编辑连接' : '新建连接'}
      open={!!form} onOk={onSave} onCancel={onClose}
      okText="保存" cancelText="取消" zIndex={1100} destroyOnClose
      width={480}>
      {form && (
        <div className="ssh-form">
          <div className="ssh-form-item">
            <label>连接名称</label>
            <Input placeholder="如：生产机" value={form.name}
              onChange={(e) => onChange((f) => ({ ...f, name: e.target.value }))} />
          </div>
          <div className="ssh-form-row">
            <div className="ssh-form-item grow">
              <label>主机地址</label>
              <Input placeholder="IP 或域名" value={form.host}
                onChange={(e) => onChange((f) => ({ ...f, host: e.target.value }))} />
            </div>
            <div className="ssh-form-item port">
              <label>端口</label>
              <InputNumber min={1} max={65535} value={form.port}
                onChange={(v) => onChange((f) => ({ ...f, port: v || 22 }))} />
            </div>
          </div>
          <div className="ssh-form-row">
            <div className="ssh-form-item grow">
              <label>用户名</label>
              <Input placeholder="root" value={form.username}
                onChange={(e) => onChange((f) => ({ ...f, username: e.target.value }))} />
            </div>
            <div className="ssh-form-item">
              <label>认证方式</label>
              <Radio.Group value={form.auth_type} buttonStyle="solid"
                optionType="button"
                onChange={(e) => onChange((f) => ({ ...f, auth_type: e.target.value }))}
                options={[{ value: 'password', label: '密码' },
                  { value: 'key', label: '私钥' }]} />
            </div>
          </div>
          {form.auth_type === 'password' ? (
            <>
              <div className="ssh-form-item">
                <label>引用密码库条目（可选，不拷贝明文）</label>
                <Select
                  showSearch
                  optionFilterProp="label"
                  value={form.vault_item_id || ''}
                  onChange={(v) => onChange((f) => ({ ...f, vault_item_id: v || '' }))}
                  options={vaultOptions}
                />
                {vaultState.has_vault && vaultState.locked && (
                  <div style={{ display: 'flex', gap: 6, alignItems: 'center', marginTop: 6 }}>
                    <Input.Password
                      size="small"
                      placeholder="输入主密码就地解锁密码库以选择条目"
                      value={masterInput}
                      onChange={(e) => setMasterInput(e.target.value)}
                      onPressEnter={unlockVaultInline}
                    />
                    <Button size="small" type="primary" loading={unlocking} onClick={unlockVaultInline}>
                      解锁
                    </Button>
                  </div>
                )}
                {!vaultState.has_vault && (
                  <div style={{ fontSize: 11.5, color: 'var(--ink-muted)', marginTop: 4 }}>
                    尚未建立密码库，可前往「工具 → 密码管理」初始化主密码后在此引用。
                  </div>
                )}
              </div>
              {!form.vault_item_id && (
                <div className="ssh-form-item">
                  <label>密码</label>
                  <Input.Password placeholder="保存在本机，不会上传"
                    value={form.password || ''}
                    onChange={(e) => onChange((f) => ({ ...f, password: e.target.value }))} />
                </div>
              )}
            </>
          ) : (
            <div className="ssh-form-item">
              <label>私钥路径</label>
              <Input placeholder="如 C:\Users\你\.ssh\id_rsa" value={form.key_path}
                onChange={(e) => onChange((f) => ({ ...f, key_path: e.target.value }))} />
            </div>
          )}
          <div className="ssh-form-row">
            <div className="ssh-form-item" style={{ width: 150, flex: 'none' }}>
              <label>环境标签</label>
              <Select
                value={form.env_tag || ''}
                onChange={(v) => onChange((f) => ({ ...f, env_tag: v || '' }))}
                options={ENV_OPTIONS.map((o) => ({ value: o.value, label: o.label }))}
              />
            </div>
            <div className="ssh-form-item grow">
              <label>分组（可选）</label>
              <Input list="ssh-group-names" placeholder="如：生产环境"
                value={form.group_name || ''}
                onChange={(e) => onChange((f) => ({ ...f, group_name: e.target.value }))} />
              <datalist id="ssh-group-names">
                {[...new Set(hosts.map((h) => (h.group_name || '').trim())
                  .filter(Boolean))].map((g) => (
                  <option key={g} value={g} />
                ))}
              </datalist>
            </div>
          </div>
          <div className="ssh-form-item">
            <label>通过跳板机连接（ProxyJump，可选）</label>
            <Select
              showSearch
              optionFilterProp="label"
              value={Number(form.jump_host_id || 0)}
              onChange={(v) => onChange((f) => ({ ...f, jump_host_id: Number(v || 0) }))}
              options={jumpOptions}
            />
          </div>
          <div className="ssh-form-item">
            <label>所属项目（可选）</label>
            <ProjectTagPicker
              kind="ssh"
              mode="select"
              size="middle"
              value={form.project_ids || []}
              onChange={(ids) => onChange((f) => ({ ...f, project_ids: ids }))}
            />
          </div>
        </div>
      )}
    </Modal>
  );
}
