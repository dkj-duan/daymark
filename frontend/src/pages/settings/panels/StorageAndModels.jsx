import React, { useCallback, useEffect, useState } from 'react';
import { App as AntApp, Button, Progress, Space, Tag, Tooltip } from 'antd';
import {
  ClearOutlined, CloudDownloadOutlined, CompressOutlined, DeleteOutlined, ReloadOutlined,
} from '@ant-design/icons';
import { api } from '../../../lib/api.js';
import { SettingTile, SettingsSection } from '../fields.jsx';

function fmtBytes(bytes) {
  const n = Number(bytes) || 0;
  if (n < 1024) return `${n} B`;
  if (n < 1048576) return `${(n / 1024).toFixed(1)} KB`;
  if (n < 1073741824) return `${(n / 1048576).toFixed(1)} MB`;
  return `${(n / 1073741824).toFixed(2)} GB`;
}

export default function StorageAndModels() {
  const { message, modal } = AntApp.useApp();
  const [audit, setAudit] = useState(null);
  const [auditBusy, setAuditBusy] = useState(false);
  const [cleanBusy, setCleanBusy] = useState('');
  const [models, setModels] = useState(null);
  const [modelBusy, setModelBusy] = useState('');

  const loadAudit = useCallback(async () => {
    setAuditBusy(true);
    try {
      const res = await api('GET', '/api/data-dir/audit');
      setAudit(res);
    } catch (e) {
      message.error(e.message || '读取存储统计失败');
    } finally {
      setAuditBusy(false);
    }
  }, [message]);

  const loadModels = useCallback(async () => {
    try {
      const res = await api('GET', '/api/models/overview');
      setModels(res);
    } catch (e) {
      message.error(e.message || '读取本地模型列表失败');
    }
  }, [message]);

  useEffect(() => {
    loadAudit();
    loadModels();
  }, [loadAudit, loadModels]);

  const anyDownloading = Boolean(models?.items?.some((m) => m.download?.status === 'downloading'));
  useEffect(() => {
    if (!anyDownloading) return undefined;
    const t = setInterval(() => {
      if (!document.hidden) loadModels();
    }, 1500);
    return () => clearInterval(t);
  }, [anyDownloading, loadModels]);

  const runCleanup = async (action) => {
    setCleanBusy(action);
    try {
      const res = await api('POST', '/api/data-dir/cleanup', { action });
      if (action === 'vacuum') {
        message.success(
          res.freed_bytes > 0
            ? `数据库压缩完成，释放 ${fmtBytes(res.freed_bytes)}`
            : '数据库已处于紧凑状态',
        );
      } else {
        message.success(
          res.removed_files > 0
            ? `已清理 ${res.removed_files} 个缓存文件，释放 ${fmtBytes(res.freed_bytes)}`
            : '没有可清理的临时缓存',
        );
      }
      loadAudit();
    } catch (e) {
      message.error(e.message || '清理失败');
    } finally {
      setCleanBusy('');
    }
  };

  const downloadModel = async (item) => {
    setModelBusy(item.key);
    try {
      await api('POST', '/api/models/download', { key: item.key });
      message.info(`已开始后台下载「${item.label}」`);
      await loadModels();
    } catch (e) {
      message.error(e.message || '启动下载失败');
    } finally {
      setModelBusy('');
    }
  };

  const deleteModel = (item) => {
    modal.confirm({
      title: `删除本地模型「${item.label}」？`,
      content: `将移入系统回收站（约释放 ${fmtBytes(item.actual_bytes || item.size)}），后续需要时可随时重新下载。`,
      okText: '移入回收站',
      okButtonProps: { danger: true },
      onOk: async () => {
        setModelBusy(item.key);
        try {
          const res = await api('POST', '/api/models/delete', { key: item.key });
          message.success(`已移入回收站，释放 ${fmtBytes(res.freed_bytes)}`);
          loadModels();
          loadAudit();
        } catch (e) {
          message.error(e.message || '删除模型失败');
        } finally {
          setModelBusy('');
        }
      },
    });
  };

  const cats = (audit?.categories || []).filter((c) => c.bytes > 0 || c.cleanable);
  const tmpCat = (audit?.categories || []).find((c) => c.key === 'tmp');

  return (
    <>
      <SettingsSection
        title="空间占用全景"
        description="实时盘点本机数据目录各模块体积，支持安全清缓存与数据库压缩"
      >
        <div className="st-audit-card">
          <div className="st-audit-top">
            <div className="st-audit-total">
              <span>数据目录总占用</span>
              <b>{audit ? fmtBytes(audit.total_bytes) : '统计中…'}</b>
            </div>
            <Space size={6} wrap>
              <Button
                size="small"
                icon={<ReloadOutlined />}
                loading={auditBusy}
                onClick={loadAudit}
              >
                重新扫描
              </Button>
              <Button
                size="small"
                icon={<ClearOutlined />}
                loading={cleanBusy === 'tmp'}
                disabled={!tmpCat?.bytes}
                onClick={() => runCleanup('tmp')}
              >
                清理临时缓存{tmpCat?.bytes ? ` (${fmtBytes(tmpCat.bytes)})` : ''}
              </Button>
              <Button
                size="small"
                icon={<CompressOutlined />}
                loading={cleanBusy === 'vacuum'}
                onClick={() => runCleanup('vacuum')}
              >
                压缩数据库
              </Button>
            </Space>
          </div>

          {audit && audit.total_bytes > 0 && (
            <div className="st-audit-bar" aria-label="存储占用比例条">
              {cats.filter((c) => c.bytes > 0).map((c) => (
                <Tooltip key={c.key} title={`${c.label}：${fmtBytes(c.bytes)}（${c.pct}%）`}>
                  <span
                    className="st-audit-seg"
                    style={{ width: `${Math.max(2, c.pct)}%`, background: c.color }}
                  />
                </Tooltip>
              ))}
            </div>
          )}

          <div className="st-audit-grid">
            {cats.map((c) => (
              <div className="st-audit-item" key={c.key}>
                <div className="st-audit-item-head">
                  <span className="st-audit-dot" style={{ background: c.color }} />
                  <span className="st-audit-name">{c.label}</span>
                  <strong className="st-audit-val">{fmtBytes(c.bytes)}</strong>
                </div>
                <div className="st-audit-item-sub">
                  <span>{c.desc}</span>
                  <em>{c.files} 个文件</em>
                </div>
              </div>
            ))}
          </div>
        </div>
      </SettingsSection>

      <SettingsSection
        title="本地 AI 模型中心"
        description={models
          ? `集中管理图像与音频 ONNX 本地模型（已装 ${models.installed_count}/${models.total_count} · 占用 ${fmtBytes(models.installed_bytes)}）`
          : '集中管理图像与音频 ONNX 本地模型'}
      >
        <SettingTile label="模型清单" description="精简包可在此统一按需下载，也可删除不再使用的权重释放磁盘">
          <div className="st-model-list">
            {(models?.items || []).map((item) => {
              const dl = item.download || {};
              const downloading = dl.status === 'downloading';
              const failed = dl.status === 'error';
              return (
                <div className="st-model-row" key={item.key}>
                  <div className="st-model-main">
                    <div className="st-model-title">
                      <strong>{item.label}</strong>
                      <Tag bordered={false}>{item.group_label}</Tag>
                      {item.installed ? (
                        <Tag color="success" bordered={false}>
                          已安装 · {fmtBytes(item.actual_bytes || item.size)}
                        </Tag>
                      ) : (
                        <Tag bordered={false}>未下载 · 约 {item.size_mb} MB</Tag>
                      )}
                    </div>
                    <div className="st-model-desc">{item.usage}</div>
                    {downloading && (
                      <div className="st-model-prog">
                        <Progress percent={dl.percent || 0} size="small" status="active" />
                        <span>{dl.message || '下载中…'}</span>
                      </div>
                    )}
                    {failed && dl.error && (
                      <div className="st-model-err">{dl.error}</div>
                    )}
                  </div>
                  <div className="st-model-acts">
                    {!item.installed && (
                      <Button
                        size="small"
                        type="primary"
                        ghost
                        icon={<CloudDownloadOutlined />}
                        loading={downloading || modelBusy === item.key}
                        onClick={() => downloadModel(item)}
                      >
                        {failed ? '重试下载' : '下载'}
                      </Button>
                    )}
                    {item.installed && item.can_delete && (
                      <Button
                        size="small"
                        danger
                        type="text"
                        icon={<DeleteOutlined />}
                        loading={modelBusy === item.key}
                        onClick={() => deleteModel(item)}
                      >
                        删除
                      </Button>
                    )}
                    {item.installed && !item.can_delete && (
                      <span className="st-model-bundled">随包内置</span>
                    )}
                  </div>
                </div>
              );
            })}
          </div>
        </SettingTile>
      </SettingsSection>
    </>
  );
}
