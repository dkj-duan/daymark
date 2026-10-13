import React from 'react';
import { Input, InputNumber, Modal, Segmented, Switch } from 'antd';

/**
 * 转发新建/编辑弹窗（SshForwardCard 专用）。
 * 2026-10 反馈「新增方式太不友好」后的重构，四条要点：
 * ① 方向先行——「本地转发」和「内网穿透」是两种心智模型，字段随方向整组
 *    切换，不再共用一张表换来换去的标签；
 * ② 实时链路预览——边填边看「外部访问 → 服务器:8888 → 本机 127.0.0.1:8890」，
 *    不用脑内拼图；
 * ③ 校验前置——名称/地址为空时「保存」置灰，不再点了没反应；
 * ④ 提示收敛成一句话——GatewayPorts 教程撤掉：启动时会自动核实服务器实际
 *    绑定，被 sshd 静默降级会弹带修复命令的告警（ssh_tools.probe_public_forward）。
 * 表单里的分段控件按约定用 antd Segmented（页面级视图切换才用 SegTabs）。
 */
export default function SshForwardFormModal({ form, onChange, onSave, onCancel }) {
  if (!form) return null;
  const isR = (form.direction || 'L') === 'R';
  const patch = (p) => onChange({ ...form, ...p });
  const valid = !!String(form.name || '').trim()
    && !!String(form.remote_host || '').trim()
    && form.listen_port > 0 && form.remote_port > 0;

  return (
    <Modal
      title={form.id ? '编辑转发' : '新建转发'}
      open
      onCancel={onCancel}
      onOk={onSave}
      okText="保存"
      cancelText="取消"
      okButtonProps={{ disabled: !valid }}
      width={440}
    >
      <div className="ssh-form">
        <div className="ssh-form-item">
          <label>方向</label>
          <Segmented
            value={isR ? 'R' : 'L'}
            onChange={(v) => patch({ direction: v })}
            options={[
              { label: '本地转发', value: 'L' },
              { label: '内网穿透', value: 'R' },
            ]}
          />
          <span className="fwd-hint">
            {isR
              ? '把本机服务暴露到服务器端口上，外部通过 服务器IP:端口 访问'
              : '本机开一个端口，访问它等于访问服务器上的服务'}
          </span>
        </div>

        <div className="ssh-form-item">
          <label>名称</label>
          <Input
            placeholder={isR ? '如：给同事看我的开发页' : '如：本地数据库'}
            value={form.name}
            maxLength={40}
            onChange={(e) => patch({ name: e.target.value })}
          />
        </div>

        {isR ? (
          <>
            <div className="ssh-form-item">
              <label>服务器端口（对外）</label>
              <InputNumber min={1} max={65535} style={{ width: '100%' }}
                placeholder="外部访问的端口，如 8888"
                value={form.listen_port}
                onChange={(v) => patch({ listen_port: v || 1 })} />
            </div>
            <div className="ssh-form-item">
              <label>本机服务地址</label>
              <Input placeholder="127.0.0.1" value={form.remote_host}
                onChange={(e) => patch({ remote_host: e.target.value })} />
            </div>
            <div className="ssh-form-item">
              <label>本机服务端口</label>
              <InputNumber min={1} max={65535} style={{ width: '100%' }}
                placeholder="你本地服务的端口，如 8890"
                value={form.remote_port}
                onChange={(v) => patch({ remote_port: v || 1 })} />
            </div>
            <div className="ssh-form-item">
              <label>公网可访问</label>
              <div className="fwdf-switch">
                <Switch size="small" checked={!!form.public}
                  onChange={(v) => patch({ public: v })} />
                <span className="fwd-hint">
                  {form.public
                    ? '外部直接访问；启动时自动核实服务器绑定，被降级会告警'
                    : '不开则只有服务器本机可访问'}
                </span>
              </div>
            </div>
          </>
        ) : (
          <>
            <div className="ssh-form-item">
              <label>本地端口</label>
              <InputNumber min={1} max={65535} style={{ width: '100%' }}
                placeholder="本机开的端口，如 8080"
                value={form.listen_port}
                onChange={(v) => patch({ listen_port: v || 1 })} />
            </div>
            <div className="ssh-form-item">
              <label>远端地址（服务器侧）</label>
              <Input placeholder="127.0.0.1" value={form.remote_host}
                onChange={(e) => patch({ remote_host: e.target.value })} />
            </div>
            <div className="ssh-form-item">
              <label>远端端口</label>
              <InputNumber min={1} max={65535} style={{ width: '100%' }}
                placeholder="服务器上的服务端口，如 5432"
                value={form.remote_port}
                onChange={(v) => patch({ remote_port: v || 1 })} />
            </div>
          </>
        )}

        <div className="fwdf-preview">
          <span className={`fwdf-tag${isR ? ' r' : ''}`}>{isR ? '穿透' : '本地'}</span>
          <span className="fwdf-flow">
            {isR
              ? `${form.public ? '外部访问' : '服务器本机'} → 服务器:${form.listen_port || '?'}`
                + ` → 本机 ${String(form.remote_host || '').trim() || '?'}:${form.remote_port || '?'}`
              : `本机 127.0.0.1:${form.listen_port || '?'}`
                + ` → 服务器上的 ${String(form.remote_host || '').trim() || '?'}:${form.remote_port || '?'}`}
          </span>
        </div>
      </div>
    </Modal>
  );
}
