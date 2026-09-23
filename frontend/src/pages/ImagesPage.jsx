import React, { useCallback, useRef, useState } from 'react';
import {
  App as AntApp, Button, Checkbox, Input, InputNumber, Select, Slider, Space,
  Switch, Typography,
} from 'antd';
import {
  DeleteOutlined, FolderOpenOutlined, PictureOutlined, CaretRightOutlined,
  DownloadOutlined, ClearOutlined,
} from '@ant-design/icons';
import { api } from '../api.js';

const { Text } = Typography;
const MAX_FILES = 50;
const ACCEPT = '.png,.jpg,.jpeg,.webp,.gif,image/png,image/jpeg,image/webp,image/gif';
const POSITIONS = [
  { value: 'top-left', label: '左上' },
  { value: 'top-center', label: '上中' },
  { value: 'top-right', label: '右上' },
  { value: 'middle-left', label: '左中' },
  { value: 'center', label: '居中' },
  { value: 'middle-right', label: '右中' },
  { value: 'bottom-left', label: '左下' },
  { value: 'bottom-center', label: '下中' },
  { value: 'bottom-right', label: '右下' },
];
const FORMAT_OPTS = [
  { value: 'keep', label: '保持原格式' },
  { value: 'png', label: 'PNG' },
  { value: 'jpeg', label: 'JPEG' },
  { value: 'webp', label: 'WebP' },
];

function sizeText(n) {
  if (!n || n <= 0) return '';
  if (n < 1024) return `${n} B`;
  if (n < 1024 * 1024) return `${(n / 1024).toFixed(1)} KB`;
  return `${(n / 1024 / 1024).toFixed(1)} MB`;
}

function fileToBase64(file) {
  return new Promise((resolve, reject) => {
    const reader = new FileReader();
    reader.onload = () => {
      const v = String(reader.result || '');
      resolve(v.includes(',') ? v.split(',')[1] : v);
    };
    reader.onerror = () => reject(new Error('读取文件失败'));
    reader.readAsDataURL(file);
  });
}

function base64ToBlob(b64, type = 'application/octet-stream') {
  const bin = atob(b64);
  const bytes = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i += 1) bytes[i] = bin.charCodeAt(i);
  return new Blob([bytes], { type });
}

function downloadBlob(blob, filename) {
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = filename;
  document.body.appendChild(a);
  a.click();
  a.remove();
  URL.revokeObjectURL(url);
}

/**
 * 图片处理：本地批量缩放 / 转格式 / 压缩 / 去 EXIF / 水印（后端 Pillow）
 */
export default function ImagesPage() {
  const { message } = AntApp.useApp();
  const inputRef = useRef(null);
  const [items, setItems] = useState([]);
  const [busy, setBusy] = useState(false);
  const [dragOver, setDragOver] = useState(false);
  const [targetDir, setTargetDir] = useState('');
  const hasPicker = typeof window !== 'undefined' && !!window.pywebview?.api?.pick_folder;

  // 处理参数
  const [resizeOn, setResizeOn] = useState(true);
  const [resizeMode, setResizeMode] = useState('longest');
  const [resizeValue, setResizeValue] = useState(1920);
  const [noUpscale, setNoUpscale] = useState(true);
  const [format, setFormat] = useState('keep');
  const [quality, setQuality] = useState(85);
  const [stripExif, setStripExif] = useState(true);
  const [wmEnabled, setWmEnabled] = useState(false);
  const [wmText, setWmText] = useState('');
  const [wmPos, setWmPos] = useState('bottom-right');
  const [wmOpacity, setWmOpacity] = useState(45);
  const [wmFontSize, setWmFontSize] = useState(32);
  const [wmImage, setWmImage] = useState(null); // { name, data }
  const [wmScale, setWmScale] = useState(20);
  const wmFileRef = useRef(null);

  const addFiles = useCallback(async (fileList) => {
    const next = [];
    for (const file of Array.from(fileList || [])) {
      if (items.length + next.length >= MAX_FILES) {
        message.warning(`单次最多 ${MAX_FILES} 张`);
        break;
      }
      if (!file.type && !/\.(png|jpe?g|webp|gif)$/i.test(file.name)) continue;
      if (file.size > 20 * 1024 * 1024) {
        message.warning(`${file.name} 超过 20MB，已跳过`);
        continue;
      }
      try {
        const data = await fileToBase64(file);
        next.push({
          key: `${file.name}-${file.size}-${file.lastModified}-${Math.random().toString(36).slice(2)}`,
          name: file.name,
          size: file.size,
          data,
          url: URL.createObjectURL(file),
          status: 'pending',
          error: '',
        });
      } catch {
        /* skip unreadable */
      }
    }
    if (next.length) setItems((prev) => [...prev, ...next].slice(0, MAX_FILES));
  }, [items.length, message]);

  const removeItem = (key) => {
    setItems((prev) => {
      const hit = prev.find((x) => x.key === key);
      if (hit?.url) URL.revokeObjectURL(hit.url);
      return prev.filter((x) => x.key !== key);
    });
  };

  const clearAll = () => {
    items.forEach((x) => x.url && URL.revokeObjectURL(x.url));
    setItems([]);
  };

  const buildOptions = () => {
    const options = {
      format,
      quality,
      strip_exif: stripExif,
    };
    if (resizeOn && resizeValue > 0) {
      options.resize = {
        mode: resizeMode,
        value: Number(resizeValue),
        no_upscale: noUpscale,
      };
    }
    if (wmEnabled && (wmText.trim() || wmImage)) {
      options.watermark = {
        enabled: true,
        text: wmText.trim()
          ? {
            content: wmText.trim(),
            position: wmPos,
            opacity: wmOpacity / 100,
            font_size: Number(wmFontSize) || 32,
          }
          : {},
        image: wmImage
          ? {
            data: wmImage.data,
            scale: wmScale / 100,
            position: wmPos,
            opacity: 0.85,
          }
          : {},
      };
    }
    return options;
  };

  const markResults = useCallback((failedList) => {
    const failByName = new Map();
    (failedList || []).forEach((f) => {
      if (!failByName.has(f.name)) failByName.set(f.name, f.error || '处理失败');
    });
    setItems((prev) => prev.map((it) => (failByName.has(it.name)
      ? { ...it, status: 'fail', error: failByName.get(it.name) }
      : { ...it, status: 'ok', error: '' })));
  }, []);

  const processZip = async () => {
    if (!items.length) {
      message.warning('请先添加图片');
      return;
    }
    setBusy(true);
    setItems((prev) => prev.map((it) => ({ ...it, status: 'pending', error: '' })));
    try {
      const files = items.map((it) => ({ name: it.name, data: it.data }));
      const d = await api('POST', '/api/images/process', {
        files,
        options: buildOptions(),
        delivery: 'zip',
      });
      markResults(d.failed);
      if (d.failed?.length) {
        message.warning(`${d.count} 张成功，${d.failed.length} 张失败：${d.failed[0].error}`);
      } else {
        message.success(`已处理 ${d.count} 张`);
      }
      if (d.zip && d.filename) {
        downloadBlob(base64ToBlob(d.zip, 'application/zip'), d.filename);
      }
    } catch (e) {
      message.error(e.message);
      setItems((prev) => prev.map((it) => ({ ...it, status: 'fail', error: e.message })));
    } finally {
      setBusy(false);
    }
  };

  const pickFolder = async () => {
    if (hasPicker) {
      const dir = await window.pywebview.api.pick_folder();
      if (dir) setTargetDir(dir);
      return;
    }
    // browser: focus path input
    message.info('浏览器模式请粘贴目标文件夹完整路径');
  };

  const processFolder = async () => {
    if (!items.length) {
      message.warning('请先添加图片');
      return;
    }
    const dir = (targetDir || '').trim();
    if (!dir) {
      message.warning(hasPicker ? '请先选择输出文件夹' : '请填写输出文件夹路径');
      return;
    }
    setBusy(true);
    setItems((prev) => prev.map((it) => ({ ...it, status: 'pending', error: '' })));
    try {
      const files = items.map((it) => ({ name: it.name, data: it.data }));
      const d = await api('POST', '/api/images/process', {
        files,
        options: buildOptions(),
        delivery: 'folder',
        target_dir: dir,
      });
      markResults(d.failed);
      if (d.failed?.length) {
        message.warning(`${d.count} 张成功 → ${d.path}，${d.failed.length} 张失败：${d.failed[0].error}`);
      } else {
        message.success(`已保存到 ${d.path}`);
      }
    } catch (e) {
      message.error(e.message);
      setItems((prev) => prev.map((it) => ({ ...it, status: 'fail', error: e.message })));
    } finally {
      setBusy(false);
    }
  };

  const onWmFile = async (file) => {
    try {
      const data = await fileToBase64(file);
      setWmImage({ name: file.name, data });
    } catch (e) {
      message.error(e.message);
    }
    return false;
  };

  return (
    <div className="images-page" style={{ display: 'flex', gap: 16, alignItems: 'flex-start', flexWrap: 'wrap' }}>
      <section
        className="card"
        style={{ flex: '1 1 320px', minWidth: 280, padding: 16 }}
        onDragOver={(e) => { e.preventDefault(); setDragOver(true); }}
        onDragLeave={() => setDragOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragOver(false);
          addFiles(e.dataTransfer.files);
        }}
      >
        <div style={{ display: 'flex', justifyContent: 'space-between', alignItems: 'center', marginBottom: 12 }}>
          <Space>
            <PictureOutlined style={{ color: 'var(--primary)' }} />
            <Text strong>图片列表</Text>
            <Text type="secondary" style={{ fontSize: 12 }}>{items.length}/{MAX_FILES}</Text>
          </Space>
          <Space>
            <Button size="small" icon={<ClearOutlined />} disabled={!items.length} onClick={clearAll}>
              清空
            </Button>
            <Button
              size="small"
              type="primary"
              icon={<CaretRightOutlined />}
              loading={busy}
              disabled={!items.length}
              onClick={processZip}
            >
              处理并下载 ZIP
            </Button>
          </Space>
        </div>

        <div
          style={{
            border: `1px dashed ${dragOver ? 'var(--primary)' : 'var(--border, #d9d9d9)'}`,
            borderRadius: 8,
            padding: dragOver ? 20 : 12,
            textAlign: 'center',
            marginBottom: 12,
            background: dragOver ? 'rgba(22,119,255,0.06)' : 'transparent',
            cursor: 'pointer',
          }}
          onClick={() => inputRef.current?.click()}
        >
          <input
            ref={inputRef}
            type="file"
            accept={ACCEPT}
            multiple
            style={{ display: 'none' }}
            onChange={(e) => {
              addFiles(e.target.files);
              e.target.value = '';
            }}
          />
          <Text type="secondary">点击选择或拖拽图片到此处</Text>
          <div style={{ fontSize: 12, color: 'var(--text-2, #888)', marginTop: 4 }}>
            PNG / JPEG / WebP / GIF · 单张 ≤20MB · 最多 {MAX_FILES} 张
          </div>
        </div>

        {items.length === 0 ? (
          <Text type="secondary" style={{ display: 'block', textAlign: 'center', padding: '24px 0' }}>
            还没有图片
          </Text>
        ) : (
          <div style={{ display: 'flex', flexDirection: 'column', gap: 8, maxHeight: 420, overflow: 'auto' }}>
            {items.map((it) => (
              <div
                key={it.key}
                style={{
                  display: 'flex', alignItems: 'center', gap: 10,
                  padding: '6px 8px', borderRadius: 6,
                  border: '1px solid var(--border, #f0f0f0)',
                }}
              >
                <img
                  src={it.url}
                  alt=""
                  style={{ width: 48, height: 48, objectFit: 'cover', borderRadius: 4, background: '#f5f5f5' }}
                />
                <div style={{ flex: 1, minWidth: 0 }}>
                  <div style={{ overflow: 'hidden', textOverflow: 'ellipsis', whiteSpace: 'nowrap' }}>{it.name}</div>
                  <Text type="secondary" style={{ fontSize: 12 }}>
                    {sizeText(it.size)}
                    {it.status === 'ok' && <span style={{ color: 'var(--green, #52c41a)' }}> · 成功</span>}
                    {it.status === 'fail' && (
                      <span style={{ color: 'var(--red, #ff4d4f)' }}> · 失败{it.error ? `：${it.error}` : ''}</span>
                    )}
                    {it.status === 'pending' && busy && <span> · 处理中…</span>}
                  </Text>
                </div>
                <Button
                  type="text"
                  size="small"
                  icon={<DeleteOutlined />}
                  danger
                  onClick={() => removeItem(it.key)}
                />
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="card" style={{ flex: '0 1 340px', minWidth: 280, padding: 16 }}>
        <Text strong style={{ display: 'block', marginBottom: 12 }}>处理参数</Text>

        <div style={{ marginBottom: 14 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 6 }}>
            <span>缩放</span>
            <Switch size="small" checked={resizeOn} onChange={setResizeOn} />
          </div>
          {resizeOn && (
            <Space wrap>
              <Select
                size="small"
                value={resizeMode}
                onChange={setResizeMode}
                style={{ width: 110 }}
                options={[
                  { value: 'longest', label: '最长边' },
                  { value: 'percent', label: '百分比' },
                ]}
              />
              <InputNumber
                size="small"
                min={1}
                max={resizeMode === 'percent' ? 200 : 10000}
                value={resizeValue}
                onChange={(v) => setResizeValue(v ?? 0)}
                style={{ width: 100 }}
                addonAfter={resizeMode === 'percent' ? '%' : 'px'}
              />
              <Checkbox checked={noUpscale} onChange={(e) => setNoUpscale(e.target.checked)}>
                不放大
              </Checkbox>
            </Space>
          )}
        </div>

        <div style={{ marginBottom: 14 }}>
          <div style={{ marginBottom: 6 }}>输出格式</div>
          <Select size="small" value={format} onChange={setFormat} options={FORMAT_OPTS} style={{ width: '100%' }} />
        </div>

        <div style={{ marginBottom: 14 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between' }}>
            <span>质量</span>
            <Text type="secondary" style={{ fontSize: 12 }}>{quality}</Text>
          </div>
          <Slider min={1} max={100} value={quality} onChange={setQuality} />
        </div>

        <div style={{ marginBottom: 14 }}>
          <Checkbox checked={stripExif} onChange={(e) => setStripExif(e.target.checked)}>
            去除 EXIF 元数据（默认开启）
          </Checkbox>
        </div>

        <div style={{ borderTop: '1px solid var(--border, #f0f0f0)', paddingTop: 12 }}>
          <div style={{ display: 'flex', justifyContent: 'space-between', marginBottom: 8 }}>
            <span>水印</span>
            <Switch size="small" checked={wmEnabled} onChange={setWmEnabled} />
          </div>
          {wmEnabled && (
            <Space direction="vertical" style={{ width: '100%' }} size={8}>
              <Input
                size="small"
                placeholder="文字水印内容"
                value={wmText}
                onChange={(e) => setWmText(e.target.value)}
                maxLength={80}
              />
              <div style={{ display: 'flex', gap: 8, alignItems: 'center' }}>
                <Button size="small" onClick={() => wmFileRef.current?.click()}>
                  {wmImage ? '更换图片水印' : '图片水印'}
                </Button>
                <input
                  ref={wmFileRef}
                  type="file"
                  accept="image/png,image/webp,image/jpeg"
                  style={{ display: 'none' }}
                  onChange={(e) => {
                    const f = e.target.files?.[0];
                    if (f) onWmFile(f);
                    e.target.value = '';
                  }}
                />
                {wmImage && (
                  <Button size="small" type="text" danger onClick={() => setWmImage(null)}>
                    移除图片
                  </Button>
                )}
              </div>
              {wmImage && (
                <div style={{ fontSize: 12, color: 'var(--text-2, #888)' }}>
                  {wmImage.name} · 缩放
                  <Slider min={5} max={80} value={wmScale} onChange={setWmScale} style={{ width: 140, display: 'inline-block', margin: '0 8px' }} />
                  {wmScale}%
                </div>
              )}
              <Space wrap size={8}>
                <Select
                  size="small"
                  value={wmPos}
                  onChange={setWmPos}
                  options={POSITIONS}
                  style={{ width: 100 }}
                />
                <span style={{ fontSize: 12 }}>透明度</span>
                <Slider
                  min={5}
                  max={100}
                  value={wmOpacity}
                  onChange={setWmOpacity}
                  style={{ width: 100 }}
                />
                <span style={{ fontSize: 12 }}>字号</span>
                <InputNumber
                  size="small"
                  min={8}
                  max={200}
                  value={wmFontSize}
                  onChange={(v) => setWmFontSize(v ?? 32)}
                  style={{ width: 72 }}
                />
              </Space>
            </Space>
          )}
        </div>

        <div style={{ borderTop: '1px solid var(--border, #f0f0f0)', paddingTop: 12, marginTop: 8 }}>
          <Text strong style={{ display: 'block', marginBottom: 8 }}>另存到文件夹</Text>
          <Space.Compact style={{ width: '100%' }}>
            <Input
              size="small"
              placeholder={hasPicker ? '点击选择文件夹' : '输出文件夹绝对路径'}
              value={targetDir}
              onChange={(e) => setTargetDir(e.target.value)}
            />
            <Button size="small" icon={<FolderOpenOutlined />} onClick={pickFolder}>
              选择
            </Button>
            <Button size="small" type="primary" loading={busy} disabled={!items.length} onClick={processFolder}>
              <DownloadOutlined />
              保存
            </Button>
          </Space.Compact>
          <div style={{ fontSize: 12, color: 'var(--text-2, #888)', marginTop: 6 }}>
            服务端写入 daymark-images-日期 子目录
          </div>
        </div>
      </section>
    </div>
  );
}
