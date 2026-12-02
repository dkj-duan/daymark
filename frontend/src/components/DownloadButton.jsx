import React, { useRef, useState } from 'react';
import { App, Button } from 'antd';
import { DownloadOutlined } from '@ant-design/icons';
import { api } from '../lib/api.js';
import { revealSavedPath } from '../lib/downloads.js';

export default function DownloadButton({ href, saveUrl, name }) {
  const { message } = App.useApp();
  const busy = useRef(false);
  const [saving, setSaving] = useState(false);
  const download = async (event) => {
    // 普通浏览器让自己的下载管理器接流。桌面 WebView 通过本地服务写入工具的输出目录。
    if (!window.pywebview?.api) return;
    event.preventDefault();
    if (busy.current) return;
    busy.current = true;
    setSaving(true);
    try {
      const result = await api('POST', saveUrl, {});
      message.success(`已保存到 ${result.path}`);
      await revealSavedPath(result.path, message);
    } catch (error) { message.error(error.message); }
    finally { busy.current = false; setSaving(false); }
  };
  return <Button size="small" icon={<DownloadOutlined />} href={href} download={name}
    onClick={download} loading={saving}>下载</Button>;
}
