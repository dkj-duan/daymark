import React, { useEffect, useState } from 'react';
import { Alert, Button, Modal, Segmented, Space, Tag, Tooltip, message } from 'antd';
import {
  CheckCircleOutlined, CopyOutlined, DeleteOutlined, DesktopOutlined,
  DownloadOutlined, MobileOutlined, SafetyCertificateOutlined, WarningOutlined,
} from '@ant-design/icons';
import { api } from '../../lib/api.js';

export default function CertGuideModal({ open, onClose, onUpdated }) {
  const [info, setInfo] = useState(null);
  const [loading, setLoading] = useState(false);
  const [acting, setActing] = useState(false);
  const [tab, setTab] = useState('desktop');

  const load = async () => {
    setLoading(true);
    try {
      const res = await api('GET', '/api/proxy/cert');
      setInfo(res);
    } catch (e) {
      message.error(e.message || '读取证书信息失败');
    } finally {
      setLoading(false);
    }
  };

  useEffect(() => {
    if (open) load();
  }, [open]);

  const installCert = async () => {
    setActing(true);
    try {
      const res = await api('POST', '/api/proxy/cert/install');
      message.success(res.message || 'CA 根证书已信任');
      await load();
      onUpdated?.();
    } catch (e) {
      message.error(e.message || '安装失败');
    } finally {
      setActing(false);
    }
  };

  const uninstallCert = async () => {
    setActing(true);
    try {
      const res = await api('POST', '/api/proxy/cert/uninstall');
      message.success(res.message || '已移除 CA 证书');
      await load();
      onUpdated?.();
    } catch (e) {
      message.error(e.message || '卸载失败');
    } finally {
      setActing(false);
    }
  };

  const copyAddr = async (ip, p) => {
    try {
      await navigator.clipboard.writeText(`${ip}:${p}`);
      message.success(`已复制 ${ip}:${p}`);
    } catch {
      message.error('复制失败');
    }
  };

  const cert = info?.cert || {};
  const lanIps = info?.lan_ips || [];
  const port = info?.port || 8888;

  return (
    <Modal
      open={open}
      onCancel={onClose}
      title="HTTPS 证书与手机抓包向导"
      width={660}
      footer={null}
    >
      <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        <Segmented
          block
          value={tab}
          onChange={setTab}
          options={[
            {
              value: 'desktop',
              label: (
                <Space size={6}>
                  <DesktopOutlined />
                  <span>本机 Windows 证书</span>
                  {cert.trusted
                    ? <Tag color="green" style={{ margin: 0 }}>已信任</Tag>
                    : <Tag color="orange" style={{ margin: 0 }}>未配置</Tag>}
                </Space>
              ),
            },
            {
              value: 'mobile',
              label: (
                <Space size={6}>
                  <MobileOutlined />
                  <span>手机 / 平板扫码抓包</span>
                </Space>
              ),
            },
          ]}
        />

        {tab === 'desktop' && (
          <div className="px-cfg-section px-insp-pane" key="desktop">
            <div className="px-cfg-title">
              <Space>
                <SafetyCertificateOutlined />
                <span>私有 CA 根证书状态</span>
                {cert.trusted ? (
                  <Tag color="green" icon={<CheckCircleOutlined />}>已受信任</Tag>
                ) : (
                  <Tag color="orange" icon={<WarningOutlined />}>未信任</Tag>
                )}
              </Space>
              {!cert.trusted ? (
                <Button size="small" type="primary" loading={acting || loading} onClick={installCert}>
                  一键安装并信任
                </Button>
              ) : (
                <Button size="small" danger icon={<DeleteOutlined />} loading={acting} onClick={uninstallCert}>
                  卸载证书
                </Button>
              )}
            </div>

            <div style={{ fontSize: 12, color: 'var(--text2)', lineHeight: 1.7 }}>
              <div>点击「一键安装并信任」后，在 Windows 弹出的安全确认框点「是」，即可把本机唯一生成的私有 CA 写入当前用户信任库（无需管理员权限，私钥仅存本机数据目录）。</div>
              {cert.sha1 && (
                <div style={{ fontFamily: 'monospace', fontSize: 11.5, color: 'var(--text3)', marginTop: 6 }}>
                  SHA-1：{cert.sha1} {cert.not_after ? `· 有效期至 ${cert.not_after}` : ''}
                </div>
              )}
            </div>

            <div style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
              <Button size="small" icon={<DownloadOutlined />} href="/api/proxy/cert/download?fmt=pem">
                导出 .pem
              </Button>
              <Button size="small" icon={<DownloadOutlined />} href="/api/proxy/cert/download?fmt=cer">
                导出 .cer
              </Button>
            </div>
          </div>
        )}

        {tab === 'mobile' && (
          <div className="px-cfg-section px-insp-pane" key="mobile">
            <div style={{ display: 'grid', gridTemplateColumns: info?.qr_data ? '1fr 144px' : '1fr', gap: 14, alignItems: 'center' }}>
              <div style={{ display: 'flex', flexDirection: 'column', gap: 10 }}>
                <div style={{ display: 'flex', gap: 9, alignItems: 'flex-start' }}>
                  <span className="px-guide-num">1</span>
                  <div style={{ fontSize: 12, color: 'var(--text2)', lineHeight: 1.6 }}>
                    <strong style={{ color: 'var(--text)' }}>连接同一 Wi-Fi</strong>：并确保本页代理已启动（配置中的监听地址为 <code>0.0.0.0</code>）。
                  </div>
                </div>

                <div style={{ display: 'flex', gap: 9, alignItems: 'flex-start' }}>
                  <span className="px-guide-num">2</span>
                  <div style={{ fontSize: 12, color: 'var(--text2)', lineHeight: 1.6 }}>
                    <strong style={{ color: 'var(--text)' }}>手机 Wi-Fi 设手动代理</strong>（点击地址可复制）：
                    <div style={{ marginTop: 5, display: 'flex', gap: 6, flexWrap: 'wrap' }}>
                      {lanIps.length ? lanIps.map((ip) => (
                        <Tooltip key={ip} title="点击复制 IP:端口">
                          <Tag
                            color="blue"
                            icon={<CopyOutlined />}
                            style={{ fontFamily: 'monospace', fontSize: 12, cursor: 'pointer', margin: 0 }}
                            onClick={() => copyAddr(ip, port)}
                          >
                            {ip}:{port}
                          </Tag>
                        </Tooltip>
                      )) : (
                        <Tag style={{ margin: 0 }}>未检测到局域网 IP · 端口 {port}</Tag>
                      )}
                    </div>
                  </div>
                </div>

                <div style={{ display: 'flex', gap: 9, alignItems: 'flex-start' }}>
                  <span className="px-guide-num">3</span>
                  <div style={{ fontSize: 12, color: 'var(--text2)', lineHeight: 1.6 }}>
                    <strong style={{ color: 'var(--text)' }}>安装手机证书</strong>：手机浏览器打开 <code>http://daymark.cert</code> 或扫右侧二维码下载描述文件。
                    <div style={{ color: 'var(--text3)', marginTop: 2 }}>
                      iOS 需到「设置 → 通用 → 关于本机 → 证书信任设置」开启完全信任。
                    </div>
                  </div>
                </div>
              </div>

              {info?.qr_data && (
                <div style={{ textAlign: 'center' }}>
                  <img
                    src={info.qr_data}
                    alt="证书下载二维码"
                    style={{ width: 128, height: 128, borderRadius: 10, border: '1px solid var(--border)', background: '#fff', padding: 5 }}
                  />
                  <div style={{ fontSize: 11, color: 'var(--text3)', marginTop: 4 }}>配好代理后扫码</div>
                </div>
              )}
            </div>

            <Alert
              type="info"
              showIcon
              message="如手机连不上代理，请检查 Windows 防火墙是否放行当前监听端口。"
            />
          </div>
        )}
      </div>
    </Modal>
  );
}
