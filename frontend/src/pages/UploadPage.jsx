import React, { useEffect, useRef, useState } from 'react';
import {
  App as AntApp, Button, Empty, Input, Modal, Progress, Result, Segmented,
  Select, Tooltip, Descriptions, Tag,
} from 'antd';
import {
  CloudUploadOutlined, CloudServerOutlined, FileTextOutlined,
  FileImageOutlined, FileZipOutlined, FileOutlined, VideoCameraOutlined,
  LinkOutlined, DeleteOutlined, EditOutlined, FolderOpenOutlined,
} from '@ant-design/icons';
import { api } from '../api.js';
import { fmtTime } from '../util.js';
import '../styles/upload.css';

/* 文件库（工具箱）· 软件商店式布局：
   精选横幅（最新文件）+ 分类筛选 + 卡片网格；卡片磁贴渐变按类型着色。
   上传前先弹「上传信息」设置名称/类型/描述（落库并进对象键），之后可再改。
   全部状态与元数据来自 /api/uploads（落库持久化）。
   上传两阶段：XHR 本机接收 → 轮询列表里本行 progress（真实 OSS 进度）。 */

const TYPE_LABEL = { doc: '文档', img: '图片', video: '视频', zip: '压缩包', other: '其他' };

const TYPE_OPTIONS = Object.entries(TYPE_LABEL).map(([value, label]) => ({ value, label }));

const TYPE_GLYPH = {
  doc: <FileTextOutlined />, img: <FileImageOutlined />,
  video: <VideoCameraOutlined />, zip: <FileZipOutlined />, other: <FileOutlined />,
};

const STATE_TAG = {
  done: { color: 'success', label: '完成' },
  uploading: { color: 'processing', label: '上传中' },
  error: { color: 'error', label: '失败' },
  cancelled: { color: 'default', label: '已取消' },
};

function typeOf(name) {
  const ext = String(name || '').split('.').pop().toLowerCase();
  if (['pdf', 'doc', 'docx', 'xls', 'xlsx', 'ppt', 'pptx', 'txt', 'md',
    'csv', 'json', 'xml', 'log', 'yml', 'yaml'].includes(ext)) return 'doc';
  if (['png', 'jpg', 'jpeg', 'gif', 'webp', 'svg', 'bmp', 'ico', 'tif', 'tiff'].includes(ext)) return 'img';
  if (['mp4', 'mov', 'mkv', 'avi', 'webm', 'wmv', 'flv', 'm4v', 'mp3', 'wav'].includes(ext)) return 'video';
  if (['zip', 'rar', '7z', 'tar', 'gz', 'xz', 'bz2'].includes(ext)) return 'zip';
  return 'other';
}

/* 记录的实际类型：优先存的 type（上传时/详情里设置），空或非法则按扩展名推断 */
function rowType(row) {
  return TYPE_LABEL[row.type] ? row.type : typeOf(row.name);
}

function fmtBytes(n) {
  if (!n && n !== 0) return '—';
  const units = ['B', 'KB', 'MB', 'GB'];
  let v = Number(n) || 0;
  let i = 0;
  while (v >= 1024 && i < units.length - 1) { v /= 1024; i += 1; }
  return `${v >= 10 || i === 0 ? Math.round(v) : v.toFixed(1)} ${units[i]}`;
}

export default function UploadPage({ go }) {
  const { message, modal } = AntApp.useApp();
  const [cfg, setCfg] = useState(null);
  const [files, setFiles] = useState([]);
  const [phase, setPhase] = useState('idle');   // idle | send | put
  const [stage, setStage] = useState('send');   // send | put
  const [pct, setPct] = useState(0);
  const [file, setFile] = useState(null);
  const [query, setQuery] = useState('');
  const [cat, setCat] = useState('all');
  const [info, setInfo] = useState(null);       // 上传前元数据 {file, name, type, desc}
  const [infoOpen, setInfoOpen] = useState(false);
  const [editing, setEditing] = useState(null); // 详情弹窗中的记录
  const [eName, setEName] = useState('');
  const [eDesc, setEDesc] = useState('');
  const [eType, setEType] = useState('other');
  const [saving, setSaving] = useState(false);
  const [copiedId, setCopiedId] = useState(null);
  const [freshId, setFreshId] = useState(null);
  const xhrRef = useRef(null);
  const pollRef = useRef(null);
  const jobRef = useRef(null);
  const inputRef = useRef(null);

  const loadList = async () => {
    try {
      const d = await api('GET', '/api/uploads');
      setFiles(d.files || []);
      return d.files || [];
    } catch {
      return [];
    }
  };

  useEffect(() => {
    api('GET', '/api/upload/config')
      .then(async (c) => {
        setCfg(c);
        if (!c.configured) return;
        const rows = await loadList();
        if (rows.some((r) => r.state === 'uploading')) startWatch();
      })
      .catch((e) => setCfg({ configured: false, reason: e.message, bucket: '' }));
    return () => {
      if (pollRef.current) clearInterval(pollRef.current);
      xhrRef.current?.abort();
    };
  }, []);

  const stopWatch = () => {
    if (pollRef.current) {
      clearInterval(pollRef.current);
      pollRef.current = null;
    }
  };

  /* 轮询文件库：进行中的行 progress 即真实 OSS 进度；本页发起的任务
     完成时给反馈并高亮新卡。 */
  const startWatch = () => {
    stopWatch();
    pollRef.current = setInterval(async () => {
      const rows = await loadList();
      const mine = jobRef.current ? rows.find((r) => r.id === jobRef.current) : null;
      if (mine) setPct(mine.progress || 0);
      if (mine && mine.state !== 'uploading') {
        stopWatch();
        setPhase('idle');
        setFile(null);
        jobRef.current = null;
        if (mine.state === 'done') {
          setFreshId(mine.id);
          message.success('上传完成');
          setTimeout(() => setFreshId(null), 2500);
        } else if (mine.state === 'error') {
          message.error(`上传失败：${mine.error || '未知错误'}`);
        }
      } else if (!rows.some((r) => r.state === 'uploading')) {
        stopWatch();
      }
    }, 500);
  };

  /* 选中文件 → 先弹「上传信息」设置名称/类型/描述，确认才真正上传 */
  const beginPick = (f) => {
    if (!f || phase !== 'idle') return;
    setInfo({ file: f, name: f.name, type: typeOf(f.name), desc: '' });
    setInfoOpen(true);
  };

  const startUpload = () => {
    if (!info) return;
    const name = info.name.trim();
    if (!name) {
      message.warning('请填写文件名');
      return;
    }
    const f = info.file;
    const desc = info.desc.trim();
    const type = info.type;
    setInfoOpen(false);
    setFile(f);
    setPct(0);
    setStage('send');
    setPhase('send');
    const xhr = new XMLHttpRequest();
    xhrRef.current = xhr;
    xhr.open('POST', `/api/upload/file?name=${encodeURIComponent(name)}`
      + `&type=${encodeURIComponent(type)}&desc=${encodeURIComponent(desc)}`);
    xhr.upload.onprogress = (e) => {
      if (e.lengthComputable) setPct(Math.round((e.loaded * 100) / e.total));
    };
    xhr.onload = () => {
      xhrRef.current = null;
      let d = {};
      try { d = JSON.parse(xhr.responseText); } catch { /* 非 JSON 当失败 */ }
      if (xhr.status >= 200 && xhr.status < 300 && d.job_id) {
        jobRef.current = d.job_id;
        setStage('put');
        startWatch();
      } else {
        setPhase('idle');
        message.error(d.error || `接收失败（HTTP ${xhr.status}）`);
      }
    };
    xhr.onerror = () => {
      xhrRef.current = null;
      setPhase('idle');
      message.error('接收失败：本机服务连接中断');
    };
    xhr.onabort = () => {
      xhrRef.current = null;
      setPhase('idle');
    };
    xhr.send(f);
  };

  const cancelUpload = () => {
    if (phase === 'send') {
      xhrRef.current?.abort();
      setPhase('idle');
    } else if (phase === 'put' && jobRef.current) {
      const id = jobRef.current;
      stopWatch();
      api('POST', '/api/upload/cancel', { job_id: id }).catch(() => {});
      jobRef.current = null;
      setPhase('idle');
      setFile(null);
      loadList();
    }
  };

  const copyLink = async (row) => {
    try {
      await navigator.clipboard.writeText(row.url || '');
      setCopiedId(row.id);
      setTimeout(() => setCopiedId(null), 1600);
    } catch {
      message.warning('复制失败，请手动选中链接复制');
    }
  };

  const removeFile = (row) => {
    modal.confirm({
      title: row.state === 'done' ? '删除文件？' : '移除记录？',
      content: row.state === 'done'
        ? `将同时从云端桶删除「${row.name}」，不可恢复。`
        : `从文件库移除「${row.name}」的记录。`,
      okText: '删除',
      okButtonProps: { danger: true },
      cancelText: '取消',
      onOk: async () => {
        try {
          await api('DELETE', `/api/uploads/${row.id}`);
          message.success('已删除');
          if (editing?.id === row.id) setEditing(null);
          loadList();
        } catch (e) {
          message.error(e.message || '删除失败');
          throw e;
        }
      },
    });
  };

  const openDetail = (row) => {
    setEditing(row);
    setEName(row.name || '');
    setEDesc(row.desc || '');
    setEType(rowType(row));
  };

  const saveDetail = async () => {
    if (!editing) return;
    const name = eName.trim();
    if (!name) {
      message.warning('文件名不能为空');
      return;
    }
    setSaving(true);
    try {
      const d = await api('PUT', `/api/uploads/${editing.id}`,
        { name, desc: eDesc.trim(), type: eType });
      setFiles((prev) => prev.map((f) => (f.id === editing.id ? d.file : f)));
      setEditing(null);
      message.success('已保存');
    } catch (e) {
      message.error(e.message || '保存失败');
    } finally {
      setSaving(false);
    }
  };

  /* ---------- 过滤与分组 ---------- */

  const withType = files.map((f) => ({ ...f, type: rowType(f) }));
  const kw = query.trim().toLowerCase();
  const filtered = withType.filter((f) => {
    if (cat !== 'all' && f.type !== cat) return false;
    if (kw && !(`${f.name}\n${f.desc || ''}`.toLowerCase().includes(kw))) return false;
    return true;
  });
  const counts = withType.reduce((acc, f) => ({ ...acc, [f.type]: (acc[f.type] || 0) + 1 }), {});
  const catOptions = [
    { label: `全部 ${withType.length}`, value: 'all' },
    ...Object.keys(TYPE_LABEL).map((k) => ({
      label: `${TYPE_LABEL[k]}${counts[k] ? ` ${counts[k]}` : ''}`, value: k,
    })),
  ];
  const totalBytes = withType.reduce((s, f) => s + (f.size || 0), 0);
  const hero = withType[0]; // 列表按 created_at 倒序

  const busy = phase !== 'idle';
  const mine = jobRef.current ? files.find((r) => r.id === jobRef.current) : null;
  const heroPct = stage === 'put' ? (mine?.progress ?? pct) : pct;

  /* ---------- 配置门禁 ---------- */

  if (cfg === null) {
    return <div className="page-store st-loading">加载中…</div>;
  }
  if (!cfg.configured) {
    return (
      <div className="page-store">
        <Result
          status="info"
          icon={<CloudServerOutlined />}
          title="还不能上传"
          subTitle={cfg.reason}
          extra={(
            <Button type="primary" onClick={() => go('#/settings?section=sync')}>
              去配置云同步
            </Button>
          )}
        />
        <p className="st-gate-note">上传与笔记同步共用同一套 OSS 配置，密钥只存在你本机。</p>
      </div>
    );
  }

  /* ---------- 主界面 ---------- */

  return (
    <div
      className="page-store"
      onDragOver={(e) => e.preventDefault()}
      onDrop={(e) => {
        e.preventDefault();
        beginPick(e.dataTransfer.files?.[0]);
      }}
    >
      <header className="st-head">
        <div className="st-title">
          <h3>文件库</h3>
          <span>直传 {cfg.bucket} 桶 · 大文件自动分片 · 链接 24 小时有效</span>
        </div>
        <Input.Search
          className="st-search"
          placeholder="搜索文件名、描述…"
          allowClear
          value={query}
          onChange={(e) => setQuery(e.target.value)}
        />
        <Button
          type="primary"
          icon={<CloudUploadOutlined />}
          disabled={busy}
          onClick={() => inputRef.current?.click()}
        >
          上传文件
        </Button>
        <input
          ref={inputRef}
          type="file"
          hidden
          onChange={(e) => {
            beginPick(e.target.files?.[0]);
            e.target.value = '';
          }}
        />
      </header>

      {/* 上传进度（两阶段） */}
      {busy && (
        <div className="st-progress-card">
          <div className="st-progress-info">
            <span className="st-progress-name" title={file?.name}>{file?.name}</span>
            <span className="st-progress-meta">
              {stage === 'send' ? '本机接收中' : '上传到 OSS 中'} · {heroPct}%
            </span>
          </div>
          <Progress percent={heroPct} size="small" status="active" />
          <Button size="small" className="st-progress-cancel" onClick={cancelUpload}>
            取消
          </Button>
        </div>
      )}

      {/* 精选横幅 */}
      {hero && (
        <section className={`st-hero type-${hero.type}${freshId === hero.id ? ' fresh' : ''}`}>
          <div className="st-hero-tile" aria-hidden>{TYPE_GLYPH[hero.type]}</div>
          <div className="st-hero-main">
            <div className="st-hero-tags">
              <Tag icon={TYPE_GLYPH[hero.type]}>{TYPE_LABEL[hero.type]}</Tag>
              <Tag color={STATE_TAG[hero.state]?.color}>{STATE_TAG[hero.state]?.label}</Tag>
              <span className="st-hero-time">最新上传 · {fmtTime(hero.created_at)}</span>
            </div>
            <h2 className="st-hero-name" title={hero.name}>{hero.name}</h2>
            <p className="st-hero-desc">
              {hero.desc || '还没有描述——打开详情给它写一句吧，方便以后找。'}
            </p>
            <div className="st-hero-foot">
              <span className="st-hero-meta">{fmtBytes(hero.size)}</span>
              <div className="st-hero-actions">
                {hero.state === 'done' && hero.url && (
                  <>
                    <Button size="small" icon={<LinkOutlined />} onClick={() => copyLink(hero)}>
                      {copiedId === hero.id ? '已复制' : '复制链接'}
                    </Button>
                    <Button size="small" href={hero.url} target="_blank">打开</Button>
                  </>
                )}
                <Button size="small" icon={<EditOutlined />} onClick={() => openDetail(hero)}>
                  详情
                </Button>
              </div>
            </div>
          </div>
        </section>
      )}

      {/* 分类筛选 */}
      <div className="st-toolbar">
        <Segmented value={cat} onChange={setCat} options={catOptions} />
        <span className="st-stats">
          共 {withType.length} 个文件 · {fmtBytes(totalBytes)}
          {filtered.length !== withType.length && ` · 匹配 ${filtered.length}`}
        </span>
      </div>

      {/* 卡片网格 */}
      {withType.length === 0 ? (
        <div className="st-empty-wrap">
          <Empty
            image={Empty.PRESENTED_IMAGE_SIMPLE}
            description="文件库还是空的，上传第一个文件吧"
          >
            <Button type="primary" icon={<CloudUploadOutlined />}
              onClick={() => inputRef.current?.click()}>
              上传文件
            </Button>
          </Empty>
        </div>
      ) : filtered.length === 0 ? (
        <div className="st-empty-wrap">
          <Empty image={Empty.PRESENTED_IMAGE_SIMPLE} description="没有匹配的文件" />
          <Button onClick={() => { setQuery(''); setCat('all'); }}>清除筛选</Button>
        </div>
      ) : (
        <div className="st-grid">
          {filtered.map((row) => (
            <article
              key={row.id}
              className={`st-card type-${row.type}${freshId === row.id ? ' fresh' : ''}`}
            >
              <button
                type="button"
                className="st-tile"
                onClick={() => openDetail(row)}
                aria-label={`打开 ${row.name} 详情`}
              >
                <span className="st-tile-glyph">{TYPE_GLYPH[row.type]}</span>
                <Tag className="st-tile-state" color={STATE_TAG[row.state]?.color}>
                  {STATE_TAG[row.state]?.label}
                </Tag>
                {row.state === 'uploading' && (
                  <span className="st-tile-progress">{row.progress || 0}%</span>
                )}
              </button>
              <div className="st-card-body">
                <h4 className="st-card-name" title={row.name}>{row.name}</h4>
                <p className="st-card-desc" title={row.desc}>
                  {row.desc || <span className="st-no-desc">未填写描述</span>}
                </p>
                {row.state === 'error' && row.error && (
                  <p className="st-card-err">{row.error}</p>
                )}
                <div className="st-card-meta">
                  <span>{fmtBytes(row.size)}</span>
                  <span>{fmtTime(row.created_at)}</span>
                </div>
                <div className="st-card-actions">
                  {row.state === 'done' && row.url ? (
                    <>
                      <Tooltip title={copiedId === row.id ? '已复制' : '复制链接'}>
                        <Button
                          size="small"
                          type="text"
                          icon={<LinkOutlined />}
                          onClick={() => copyLink(row)}
                        />
                      </Tooltip>
                      <Tooltip title="打开链接">
                        <Button
                          size="small"
                          type="text"
                          icon={<FolderOpenOutlined />}
                          href={row.url}
                          target="_blank"
                        />
                      </Tooltip>
                    </>
                  ) : (
                    <span className="st-card-spacer" />
                  )}
                  <Tooltip title="详情 / 编辑">
                    <Button
                      size="small"
                      type="text"
                      icon={<EditOutlined />}
                      onClick={() => openDetail(row)}
                    />
                  </Tooltip>
                  {row.state !== 'uploading' && (
                    <Tooltip title="删除">
                      <Button
                        size="small"
                        type="text"
                        danger
                        icon={<DeleteOutlined />}
                        onClick={() => removeFile(row)}
                      />
                    </Tooltip>
                  )}
                </div>
              </div>
            </article>
          ))}
        </div>
      )}

      {/* 上传信息：选完文件先设置名称/类型/描述 */}
      <Modal
        open={infoOpen}
        title="上传信息"
        width={460}
        okText="开始上传"
        cancelText="取消"
        onOk={startUpload}
        onCancel={() => setInfoOpen(false)}
      >
        {info && (
          <div className="st-modal-body">
            <p className="st-modal-note">
              {fmtBytes(info.file.size)} · 名称会用作对象名；类型与描述随时可在详情里修改
            </p>
            <label className="st-field">
              <span className="st-field-label">文件名</span>
              <Input
                value={info.name}
                maxLength={200}
                showCount
                onChange={(e) => setInfo({ ...info, name: e.target.value })}
              />
            </label>
            <label className="st-field">
              <span className="st-field-label">文件类型</span>
              <Select
                value={info.type}
                style={{ width: '100%' }}
                options={TYPE_OPTIONS}
                onChange={(v) => setInfo({ ...info, type: v })}
              />
            </label>
            <label className="st-field">
              <span className="st-field-label">文件描述（可选）</span>
              <Input.TextArea
                value={info.desc}
                maxLength={300}
                rows={3}
                placeholder="给文件写一句说明，方便以后找"
                onChange={(e) => setInfo({ ...info, desc: e.target.value })}
                showCount
              />
            </label>
          </div>
        )}
      </Modal>

      {/* 详情 / 编辑弹窗 */}
      <Modal
        open={!!editing}
        title="文件详情"
        width={520}
        onCancel={() => setEditing(null)}
        footer={(
          <div className="st-modal-foot">
            {editing && editing.state !== 'uploading' && (
              <Button danger type="text" icon={<DeleteOutlined />}
                onClick={() => removeFile(editing)}>
                删除
              </Button>
            )}
            <div className="st-modal-foot-right">
              {editing?.state === 'done' && editing?.url && (
                <>
                  <Button icon={<LinkOutlined />} onClick={() => copyLink(editing)}>
                    {copiedId === editing.id ? '已复制' : '复制链接'}
                  </Button>
                  <Button href={editing.url} target="_blank">打开</Button>
                </>
              )}
              <Button type="primary" loading={saving} onClick={saveDetail}>
                保存修改
              </Button>
            </div>
          </div>
        )}
      >
        {editing && (
          <div className="st-modal-body">
            <div className={`st-modal-tile type-${editing.type}`}>
              {TYPE_GLYPH[editing.type]}
            </div>
            <label className="st-field">
              <span className="st-field-label">文件名</span>
              <Input
                value={eName}
                maxLength={200}
                onChange={(e) => setEName(e.target.value)}
                showCount
              />
            </label>
            <label className="st-field">
              <span className="st-field-label">文件类型</span>
              <Select
                value={eType}
                style={{ width: '100%' }}
                options={TYPE_OPTIONS}
                onChange={setEType}
              />
            </label>
            <label className="st-field">
              <span className="st-field-label">文件描述</span>
              <Input.TextArea
                value={eDesc}
                maxLength={300}
                rows={3}
                placeholder="给文件写一句说明，方便以后找（可选）"
                onChange={(e) => setEDesc(e.target.value)}
                showCount
              />
            </label>
            <Descriptions column={1} size="small" className="st-modal-meta">
              <Descriptions.Item label="大小">{fmtBytes(editing.size)}</Descriptions.Item>
              <Descriptions.Item label="上传时间">
                {fmtTime(editing.created_at)}
              </Descriptions.Item>
              <Descriptions.Item label="状态">
                <Tag color={STATE_TAG[editing.state]?.color}>
                  {STATE_TAG[editing.state]?.label}
                </Tag>
              </Descriptions.Item>
              <Descriptions.Item label="对象键">
                <span className="st-key" title={editing.key}>{editing.key || '—'}</span>
              </Descriptions.Item>
            </Descriptions>
            <p className="st-modal-note">改名只影响库内显示名；对象键保持上传时的原样。</p>
          </div>
        )}
      </Modal>
    </div>
  );
}
