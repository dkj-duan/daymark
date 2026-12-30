import React, { useEffect, useState } from 'react';
import { App as AntApp, Button, Input, Switch, Tag } from 'antd';
import {
  CheckCircleFilled, CodeOutlined, CopyOutlined, LinkOutlined, PlayCircleOutlined,
} from '@ant-design/icons';
import { api } from '../../../lib/api.js';
import { PanelHead, SettingTile, SettingsSection } from '../fields.jsx';

/**
 * 设置 → 工具与传输 → SSH 与堡垒机：
 * 将日迹配置为 USM / 齐治 / JumpServer 等堡垒机的本地 SSH 客户端，并调节 L1/L2/L3 复用兼容策略。
 */
export default function SshExternalPanel({ sshCfg = {}, setSsh }) {
  const { message } = AntApp.useApp();
  const [info, setInfo] = useState(null);
  const [protoBusy, setProtoBusy] = useState(false);
  const [sample, setSample] = useState('-ssh -P 2222 -l admin#root#10.0.0.5 -pw demo-token 127.0.0.1');
  const [parsed, setParsed] = useState(null);
  const [parseBusy, setParseBusy] = useState(false);

  useEffect(() => {
    let alive = true;
    api('GET', '/api/ssh/external/client-info')
      .then((d) => { if (alive) setInfo(d); })
      .catch(() => {});
    return () => { alive = false; };
  }, []);

  const copyText = async (text, label) => {
    try {
      await navigator.clipboard.writeText(String(text || ''));
      message.success(`已复制${label}`);
    } catch {
      message.warning('复制失败，请手动选中复制');
    }
  };

  const toggleProtocol = async () => {
    const next = !info?.protocol?.registered;
    setProtoBusy(true);
    try {
      const res = await api('POST', '/api/ssh/external/protocol', { enable: next });
      setInfo((cur) => (cur ? { ...cur, protocol: res.protocol } : cur));
      message.success(next ? '已注册 ssh:// 协议关联' : '已卸载 ssh:// 协议关联');
    } catch (e) {
      message.error(e.message || '操作失败');
    } finally {
      setProtoBusy(false);
    }
  };

  const testParse = async () => {
    setParseBusy(true);
    try {
      const res = await api('POST', '/api/ssh/external/parse', { text: sample });
      setParsed(res.parsed || null);
      if (!res.parsed) message.warning('未能识别为有效的 SSH 启动参数');
    } catch (e) {
      message.error(e.message || '解析失败');
    } finally {
      setParseBusy(false);
    }
  };

  const launchPath = info?.launch?.display_path || info?.launch?.executable || '';
  const templates = info?.templates || [];
  const protoSupported = info?.protocol?.supported !== false;
  const protoOn = !!info?.protocol?.registered;

  return (
    <div className="set-panel card ssh-ext-panel">
      <PanelHead
        icon={<CodeOutlined />}
        color="ico-blue"
        title="SSH 与堡垒机"
        desc="把日迹设为 USM / 齐治 / JumpServer 等堡垒机的本地 SSH 客户端，并在单连接复用模式下尽量保留完整功能"
      />

      <div className="ssh-ext-modes" role="note">
        <div>
          <span className="m-tag is-l1">L1 双连接</span>
          <span>直连 / 标准 ProxyJump · 终端与 SFTP 独立高速连接</span>
        </div>
        <div>
          <span className="m-tag is-l2">L2 复用</span>
          <span>多数堡垒机 · 同一连接复用 SFTP / 信息 / 服务</span>
        </div>
        <div>
          <span className="m-tag is-l3">L3 仅终端</span>
          <span>极严审计策略 · 自动降级不踢断终端</span>
        </div>
      </div>

      <SettingsSection
        title="堡垒机通道与兼容策略"
        description="保存后对新发起的外部/临时会话立即生效；普通直连与标准 ProxyJump 仍默认走高速双连接"
      >
        <SettingTile
          className="ssh-ext-switch-tile"
          label="默认单连接多 Channel 复用（L2 推荐）"
          description="不另开二次 TCP 拨号（避免消耗一次性令牌），在同一连接上复用 SFTP、系统信息与服务面板"
        >
          <Switch
            checked={sshCfg.external_mux_default !== false}
            onChange={(v) => setSsh({ external_mux_default: v })}
          />
        </SettingTile>
        <SettingTile
          className="ssh-ext-switch-tile"
          label="临时会话跳过指纹不一致拦截"
          description="避免堡垒机本地代理端口（127.0.0.1:<随机端口>）或更换目标机时触发 TOFU 拒绝连接"
        >
          <Switch
            checked={sshCfg.external_skip_tofu !== false}
            onChange={(v) => setSsh({ external_skip_tofu: v })}
          />
        </SettingTile>
        <SettingTile
          className="ssh-ext-switch-tile"
          label="兼容老式 SSH 算法"
          description="仅当老版本堡垒机报错协商失败时开启（放开 ssh-rsa / diffie-hellman-group14-sha1）"
        >
          <Switch
            checked={!!sshCfg.external_legacy_algos}
            onChange={(v) => setSsh({ external_legacy_algos: v })}
          />
        </SettingTile>
        <SettingTile
          className="ssh-ext-switch-tile"
          label="收到外部连接时自动置顶主窗口"
          description="在堡垒机点击「连接」后，自动唤醒并切换到 SSH 终端页"
        >
          <Switch
            checked={sshCfg.external_focus_window !== false}
            onChange={(v) => setSsh({ external_focus_window: v })}
          />
        </SettingTile>
      </SettingsSection>

      <SettingsSection
        title="外部客户端接入"
        description="在堡垒机客户端的「本地 SSH 软件」中选择 PuTTY（推荐）或 Xshell / OpenSSH / MobaXterm 模板并指向日迹"
      >
        <SettingTile
          wide
          label="启动程序命令"
          description={info?.launch?.is_frozen ? '打包版可直接填此 exe 路径' : '当前为源码运行模式，打包发布后将自动显示独立 exe 路径'}
        >
          <div className="ssh-ext-path-row">
            <Input className="ssh-ext-mono" readOnly value={launchPath || '正在获取…'} />
            <Button
              icon={<CopyOutlined />}
              disabled={!launchPath}
              onClick={() => copyText(launchPath, '启动路径')}
            >
              复制
            </Button>
          </div>
        </SettingTile>
        <SettingTile
          className="ssh-ext-switch-tile"
          label="Windows ssh:// 协议关联"
          description={protoSupported ? '写入当前用户 HKCU 注册表（免管理员权限），点击 ssh:// 链接即可直接唤起日迹' : '当前系统暂不支持自动注册'}
        >
          <div className="ssh-ext-proto-acts">
            {protoOn && (
              <Tag color="success" style={{ marginInlineEnd: 0 }}>
                <CheckCircleFilled style={{ marginInlineEnd: 4 }} />已注册
              </Tag>
            )}
            <Button
              icon={<LinkOutlined />}
              loading={protoBusy}
              disabled={!protoSupported}
              onClick={toggleProtocol}
            >
              {protoOn ? '卸载关联' : '一键注册 ssh://'}
            </Button>
          </div>
        </SettingTile>
      </SettingsSection>

      <SettingsSection
        title="常见软件模板与解析测试"
        description="把堡垒机实际传入的参数粘贴到下方即可脱敏预览解析结果"
      >
        {templates.length > 0 && (
          <div className="ssh-ext-tpls">
            {templates.map((tpl) => (
              <div key={tpl.id} className="ssh-ext-tpl">
                <div className="ssh-ext-tpl-head">
                  <b>{tpl.name}</b>
                  <Button
                    size="small"
                    type="text"
                    icon={<CopyOutlined />}
                    onClick={() => copyText(tpl.example, `${tpl.id} 示例`)}
                  >
                    复制
                  </Button>
                </div>
                <code>{tpl.example}</code>
                <span>{tpl.note}</span>
              </div>
            ))}
          </div>
        )}
        <SettingTile
          wide
          label="参数解析测试"
          description="仅在本地解析预览，自动屏蔽密码与令牌明文"
        >
          <div className="ssh-ext-test-box">
            <div className="ssh-ext-path-row">
              <Input
                className="ssh-ext-mono"
                value={sample}
                placeholder="粘贴 PuTTY / Xshell / OpenSSH / MobaXterm 参数或 ssh:// 链接"
                onChange={(e) => setSample(e.target.value)}
                onPressEnter={testParse}
              />
              <Button icon={<PlayCircleOutlined />} loading={parseBusy} onClick={testParse}>
                解析
              </Button>
            </div>
            {parsed && (
              <div className="ssh-ext-parsed">
                <span>格式：<b>{parsed.source_format}</b></span>
                <span>地址：<b>{parsed.host}:{parsed.port}</b></span>
                <span>用户：<b>{parsed.username}</b></span>
                <span>认证：<b>{parsed.has_password ? '密码/令牌（已脱敏）' : parsed.has_key ? '私钥' : '交互式'}</b></span>
              </div>
            )}
          </div>
        </SettingTile>
      </SettingsSection>
    </div>
  );
}
