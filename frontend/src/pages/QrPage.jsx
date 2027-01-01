import React, { useEffect, useRef, useState } from 'react';
import { usePagePending } from '../components/PagePreparation.jsx';
import { App as AntApp, Button, Checkbox, Input, InputNumber, Radio, Select, Space, Tag, Tooltip } from 'antd';
import {
  CopyOutlined, FileImageOutlined, ClearOutlined,
  QrcodeOutlined, ScanOutlined, DeleteOutlined, SaveOutlined, FolderOpenOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';
import { stripInParam } from '../features/files/fmShared.jsx';
import PageHead from '../components/PageHead.jsx';
import SegTabs from '../components/SegTabs.jsx';
import { base64ToBlob } from './images/utils/fileUtils.js';
import '../styles/qr.css';

/** 工具箱 · 二维码：文本生成 PNG / SVG、图片识别内容。
 *  布局铁律：固定视口工作台，无全局滚动条——左右两卡各自内滚。
 *  保存与音频/PDF 页统一：生成先预览，点「保存」写入 保存位置/daymark-qr-日期/。 */
export default function QrPage({ initialIn, initialText }) {
  const { message } = AntApp.useApp();
  const [tab, setTab] = useState('gen');
  const [preferencesReady, setPreferencesReady] = useState(false);
  const [status, setStatus] = useState(null);       // {generate, decode, hints}
  usePagePending(!status || !preferencesReady);
  const [installing, setInstalling] = useState(false);

  // 生成
  const [text, setText] = useState('');
  const [genMode, setGenMode] = useState('text');   // text | wifi
  const [ssid, setSsid] = useState('');
  const [wifiPwd, setWifiPwd] = useState('');
  const [auth, setAuth] = useState('WPA');
  const [hidden, setHidden] = useState(false);
  const [fmt, setFmt] = useState('png');            // png | svg
  const [transparent, setTransparent] = useState(false);
  const [scale, setScale] = useState(8);
  const [border, setBorder] = useState(2);
  const [ecc, setEcc] = useState('m');
  const [genBusy, setGenBusy] = useState(false);
  const [genPng, setGenPng] = useState(null);       // {data, name, size, fmt}
  const [savedPath, setSavedPath] = useState('');   // 本次产物保存后的落盘路径
  const [saving, setSaving] = useState(false);

  // 识别
  const [decBusy, setDecBusy] = useState(false);
  const [decImg, setDecImg] = useState('');         // data URL 预览
  const [decTexts, setDecTexts] = useState(null);   // string[] | null
  const fileRef = useRef(null);

  // 保存位置（与音频/PDF 统一）：localStorage 记忆 + 设置域持久化 + 默认数据目录
  const [targetDir, setTargetDir] = useState('');
  const [dataDir, setDataDir] = useState('');

  useEffect(() => {
    api('GET', '/api/qr/status').then(setStatus).catch(() => setStatus({}));
  }, []);

  useEffect(() => {
    const remembered = (() => {
      try { return localStorage.getItem('vigil_qr_outdir') || ''; } catch { return ''; }
    })();
    if (remembered) setTargetDir(remembered);
    api('GET', '/api/settings')
      .then((d) => {
        const saved = d?.qr?.output_dir;
        if (saved && !remembered) setTargetDir(saved);
        return api('GET', '/api/data-dir');
      })
      .then((dd) => {
        const base = dd?.data_dir || '';
        if (base) {
          setDataDir(base);
          setTargetDir((prev) => prev || `${base}/qr`);
        }
      })
      .catch(() => { /* 稍后手动填 */ })
      .finally(() => setPreferencesReady(true));
  }, []);

  useEffect(() => {
    const dir = (targetDir || '').trim();
    if (!dir) return undefined;
    try { localStorage.setItem('vigil_qr_outdir', dir); } catch { /* ignore */ }
    const t = setTimeout(() => {
      api('POST', '/api/settings', { qr: { output_dir: dir } }).catch(() => { /* ignore */ });
    }, 400);
    return () => clearTimeout(t);
  }, [targetDir]);

  const pickOutDir = async () => {
    const apiObj = window.pywebview?.api;
    if (apiObj?.pick_folder) {
      const dir = await apiObj.pick_folder(targetDir || '');
      if (dir) setTargetDir(dir);
      return;
    }
    message.info('浏览器模式请粘贴输出目录绝对路径');
  };

  const openOutDir = async () => {
    const apiObj = window.pywebview?.api;
    const dir = (targetDir || '').trim();
    if (apiObj?.open_path && dir) await apiObj.open_path(dir);
    else if (dir) message.info(`保存位置：${dir}`);
  };

  const openSaved = async () => {
    const apiObj = window.pywebview?.api;
    if (apiObj?.open_path && savedPath) await apiObj.open_path(savedPath);
    else if (savedPath) message.info(`已保存：${savedPath}`);
  };

  /* 保存：生成结果写进 保存位置/daymark-qr-日期/（与音频/PDF 页同契约） */
  const saveQr = async () => {
    if (!genPng || saving) return;
    setSaving(true);
    try {
      const d = await api('POST', '/api/qr/save', {
        items: [{ data: genPng.data, name: genPng.name }],
        target_dir: (targetDir || '').trim(),
      });
      setSavedPath(d.saved?.[0]?.path || '');
      message.success(`已保存 → ${d.path}`);
    } catch (e) {
      message.error(e.message || '保存失败');
    } finally {
      setSaving(false);
    }
  };

  /* 识别页签下直接 Ctrl+V 粘贴截图识别 */
  useEffect(() => {
    if (tab !== 'dec') return undefined;
    const onPaste = (e) => {
      const item = [...(e.clipboardData?.items || [])]
        .find((it) => it.type.startsWith('image/'));
      if (!item) return;
      const f = item.getAsFile();
      if (f) decodeBlob(f);
    };
    window.addEventListener('paste', onPaste);
    return () => window.removeEventListener('paste', onPaste);
  }, [tab]);  // eslint-disable-line react-hooks/exhaustive-deps

  const install = async () => {
    setInstalling(true);
    try {
      const r = await api('POST', '/api/qr/install', {});
      if (r.ok) {
        message.success(r.message || '安装成功');
        setStatus(await api('GET', '/api/qr/status'));
      } else {
        message.error(r.message || '安装失败');
      }
    } catch (e) {
      message.error(e.message);
    } finally {
      setInstalling(false);
    }
  };

  const generate = async () => {
    setGenBusy(true);
    try {
      const payload = genMode === 'wifi'
        ? { mode: 'wifi', ssid, password: wifiPwd, auth, hidden, fmt, transparent, scale, border }
        : { mode: 'text', text, ecc, fmt, transparent, scale, border };
      const r = await api('POST', '/api/qr/generate', payload);
      setGenPng(r);
      setSavedPath('');
      message.success('已生成，保存到 保存位置/daymark-qr-日期/');
    } catch (e) {
      message.error(e.message);
    } finally {
      setGenBusy(false);
    }
  };

  const mimeOf = (f) => (f === 'svg' ? 'image/svg+xml' : 'image/png');
  const canGenerate = genMode === 'wifi'
    ? ssid.trim() && (auth === 'nopass' || wifiPwd)
    : text.trim();

  const decodeBlob = async (f) => {
    if (!f) return;
    setDecBusy(true);
    try {
      const bytes = new Uint8Array(await f.arrayBuffer());
      // 大图分段转 binary，避免 fromCharCode 展开爆栈
      let bin = '';
      for (let i = 0; i < bytes.length; i += 8192) {
        bin += String.fromCharCode(...bytes.subarray(i, i + 8192));
      }
      const b64 = btoa(bin);
      setDecImg(`data:${f.type || 'image/png'};base64,${b64}`);
      const r = await api('POST', '/api/qr/decode', { image: b64 });
      setDecTexts(r.texts || []);
      if (r.count) message.success(`识别到 ${r.count} 个二维码`);
      else message.warning('没有识别到二维码，试试更清晰的图片');
    } catch (e) {
      setDecTexts(null);
      message.error(e.message);
    } finally {
      setDecBusy(false);
    }
  };

  /* 启动器「生成二维码」交棒：?text=<文本> → 预填生成框 */
  useEffect(() => {
    if (!initialText) return;
    setTab('gen');
    setText(initialText);
    const h = location.hash;
    const qi = h.indexOf('?');
    if (qi >= 0) {
      const sp = new URLSearchParams(h.slice(qi + 1));
      sp.delete('text');
      const rest = sp.toString();
      history.replaceState(null, '', h.slice(0, qi) + (rest ? `?${rest}` : ''));
    }
  }, [initialText]);

  /* 文件管理「发去二维码识别」交棒：?in=<路径> → 载入图片直接识别 */
  useEffect(() => {
    if (!initialIn) return undefined;
    let alive = true;
    (async () => {
      try {
        const res = await fetch(`/api/files/raw?path=${encodeURIComponent(initialIn)}`);
        if (!res.ok) {
          const d = await res.json().catch(() => ({}));
          throw new Error(d.error || '读取文件失败');
        }
        const blob = await res.blob();
        const name = String(initialIn).split(/[\\/]/).pop() || 'image';
        setTab('dec');
        if (alive) decodeBlob(new File([blob], name, { type: blob.type || 'image/png' }));
      } catch (e) {
        message.error(e.message);
      } finally {
        if (alive) stripInParam();
      }
    })();
    return () => { alive = false; };
  }, [initialIn]);  // eslint-disable-line react-hooks/exhaustive-deps

  const copyOne = async (t) => {
    try {
      await navigator.clipboard.writeText(t);
      message.success('已复制');
    } catch {
      message.warning('复制失败，请手动选中');
    }
  };

  const probed = status !== null;
  const canGen = !!status?.generate;
  const canDec = !!status?.decode;

  return (
    <div className="page qr-screen">
      {/* 页头：模式切换进第二行 tools；「生成二维码」留在参数行末尾（紧挨它要生成的输入），
          只有识别模式的「选择图片识别」是页面级入口，放 acts */}
      <PageHead
        icon={<QrcodeOutlined />}
        title="二维码"
        sub="文本 / 链接 / Wi-Fi 生成二维码图片 · 图片、拖放或截图粘贴识别内容"
        stats={probed ? (
          <>
            <Tag color={canGen ? 'blue' : 'red'}>{canGen ? '生成可用' : '生成未装'}</Tag>
            <Tag color={canDec ? 'blue' : 'red'}>{canDec ? '识别可用' : '识别未装'}</Tag>
          </>
        ) : <Tag color="default">检测中…</Tag>}
        tools={(
          <SegTabs
            items={[
              { value: 'gen', label: '生成', icon: <QrcodeOutlined /> },
              { value: 'dec', label: '识别', icon: <ScanOutlined /> },
            ]}
            value={tab}
            onChange={setTab}
            ariaLabel="二维码模式"
          />
        )}
        acts={tab === 'dec' ? (
          <Button type="primary" icon={<FileImageOutlined />} loading={decBusy}
            onClick={() => fileRef.current?.click()}>选择图片识别</Button>
        ) : null}
      />

      {probed && (!canGen || !canDec) && (
        <div className="qr-install">
          <span>
            {!canGen && '二维码生成需要 segno 组件（纯 Python，约 200KB）'}
            {!canGen && !canDec && '；'}
            {!canDec && '识别需要 OpenCV 组件（与图片 AI 工具共用）'}
          </span>
          <Button size="small" type="primary" ghost loading={installing} onClick={install}>
            {installing ? '安装中…' : '一键安装'}
          </Button>
        </div>
      )}

      {tab === 'gen' ? (
        <>
          <div className="qr-work">
            <div className="card qr-input">
              <div className="qr-card-head">
                <span><QrcodeOutlined /> 二维码内容</span>
                <Button size="small" type="text" danger icon={<ClearOutlined />}
                  onClick={() => {
                    setText(''); setSsid(''); setWifiPwd('');
                    setGenPng(null); setSavedPath('');
                  }} title="清空" />
              </div>
              <Radio.Group value={genMode} onChange={(e) => setGenMode(e.target.value)}
                optionType="button" buttonStyle="solid"
                options={[{ value: 'text', label: '文本 / 链接' }, { value: 'wifi', label: 'Wi-Fi' }]} />
              {genMode === 'text' ? (
                <Input.TextArea
                  value={text}
                  onChange={(e) => setText(e.target.value)}
                  placeholder="输入链接或文字，最长 2000 字符…"
                  variant="borderless"
                  className="qr-textarea"
                  rows={8}
                  maxLength={2000}
                />
              ) : (
                <div className="qr-wifi-form">
                  <div className="qr-wifi-row">
                    <span className="qr-param-label">Wi-Fi 名称</span>
                    <Input value={ssid} onChange={(e) => setSsid(e.target.value)}
                      placeholder="SSID" maxLength={32} allowClear />
                  </div>
                  <div className="qr-wifi-row">
                    <span className="qr-param-label">密码</span>
                    <Input.Password value={wifiPwd} onChange={(e) => setWifiPwd(e.target.value)}
                      placeholder={auth === 'nopass' ? '开放网络无需密码' : 'Wi-Fi 密码'}
                      disabled={auth === 'nopass'} maxLength={64} />
                  </div>
                  <div className="qr-wifi-row">
                    <span className="qr-param-label">加密方式</span>
                    <Select value={auth} onChange={setAuth} style={{ width: 170 }}
                      options={[
                        { value: 'WPA', label: 'WPA / WPA2 / WPA3' },
                        { value: 'WEP', label: 'WEP' },
                        { value: 'nopass', label: '开放（无密码）' },
                      ]} />
                    <Checkbox checked={hidden} onChange={(e) => setHidden(e.target.checked)}>
                      隐藏网络
                    </Checkbox>
                  </div>
                  <span className="qr-hint">手机相机扫码即可直接加入 Wi-Fi，无需告知密码原文</span>
                </div>
              )}
              <div className="qr-params">
                {genMode === 'text' && (
                  <>
                    <span className="qr-param-label">大小</span>
                    <InputNumber min={1} max={16} value={scale} onChange={(v) => setScale(v || 8)} />
                    <span className="qr-param-label">留白</span>
                    <InputNumber min={0} max={10} value={border} onChange={(v) => setBorder(v || 0)} />
                    <Tooltip title="容错等级：越高越耐污损，容量越低">
                      <Select value={ecc} onChange={setEcc} style={{ width: 88 }}
                        options={[
                          { value: 'l', label: 'L 低' }, { value: 'm', label: 'M 中' },
                          { value: 'q', label: 'Q 较高' }, { value: 'h', label: 'H 高' },
                        ]} />
                    </Tooltip>
                  </>
                )}
                <span className="qr-param-label">格式</span>
                <Tooltip title="SVG 为矢量图，印刷/放大不糊">
                  <Select value={fmt} onChange={setFmt} style={{ width: 88 }}
                    options={[{ value: 'png', label: 'PNG' }, { value: 'svg', label: 'SVG' }]} />
                </Tooltip>
                <Checkbox checked={transparent} onChange={(e) => setTransparent(e.target.checked)}>
                  透明背景
                </Checkbox>
                <div className="spacer" />
                {genMode === 'text' && <span className="qr-char-count">{text.length}/2000</span>}
                <Button type="primary" loading={genBusy} disabled={!canGenerate}
                  onClick={generate}>生成二维码</Button>
              </div>
            </div>

            <div className="card qr-preview">
              <div className="qr-card-head">
                <span><FileImageOutlined /> 预览</span>
                <Space size={4}>
                  {genPng && (
                    savedPath ? (
                      <Tooltip title={savedPath}>
                        <Button size="small" type="text" icon={<FolderOpenOutlined />}
                          onClick={openSaved}>已保存</Button>
                      </Tooltip>
                    ) : (
                      <Button size="small" icon={<SaveOutlined />} loading={saving}
                        onClick={saveQr}
                        title={(targetDir || '').trim() ? `保存到 ${targetDir}` : '保存到数据目录/qr'}>
                        保存
                      </Button>
                    )
                  )}
                  {genPng?.fmt === 'png' && (
                    <Button size="small" type="text"
                      onClick={async () => {
                        try {
                          const blob = base64ToBlob(genPng.data, 'image/png');
                          await navigator.clipboard.write([
                            new ClipboardItem({ 'image/png': blob }),
                          ]);
                          message.success('已复制图片');
                        } catch {
                          message.warning('复制失败（浏览器不支持图片剪贴板）');
                        }
                      }}>复制图片</Button>
                  )}
                </Space>
              </div>
              {genPng ? (
                <div className="qr-img-wrap">
                  <img className="qr-img"
                    src={`data:${mimeOf(genPng.fmt)};base64,${genPng.data}`} alt="二维码" />
                </div>
              ) : (
                <div className="qr-empty"><QrcodeOutlined /><p>生成结果会显示在这里</p></div>
              )}
            </div>
          </div>

          {/* 底部动作坞：保存位置（与音频/PDF 页统一） */}
          <div className="qr-dock">
            <span className="qr-param-label">保存位置</span>
            <Input
              size="small"
              className="qr-dock-dir"
              placeholder={dataDir ? `${dataDir}/qr` : '默认数据目录/qr'}
              value={targetDir}
              onChange={(e) => setTargetDir(e.target.value)}
              title={dataDir ? `数据目录：${dataDir}` : '默认保存到软件数据目录'}
            />
            <Button size="small" icon={<FolderOpenOutlined />} onClick={pickOutDir}
              title="选择文件夹（留空则存数据目录）" />
            <span className="qr-hint">写入 保存位置/daymark-qr-日期/ 子文件夹</span>
            <div className="spacer" />
            <Button size="small" icon={<FolderOpenOutlined />} onClick={openOutDir}
              title={(targetDir || '').trim() || '默认数据目录/qr'}>
              打开保存位置
            </Button>
          </div>
        </>
      ) : (
        <div className="qr-work">
          <div className="card qr-input">
            <div className="qr-card-head">
              <span><ScanOutlined /> 识别图片</span>
              <Button size="small" type="text" danger icon={<DeleteOutlined />}
                onClick={() => { setDecImg(''); setDecTexts(null); }}
                disabled={!decImg && decTexts === null} title="清空" />
            </div>
            <div
              className={`qr-dec-zone${decImg ? ' has' : ''}`}
              onClick={() => !decImg && fileRef.current?.click()}
              onDragOver={(e) => e.preventDefault()}
              onDrop={(e) => {
                e.preventDefault();
                const f = e.dataTransfer.files?.[0];
                if (f) decodeBlob(f);
              }}
            >
              {decImg ? (
                <img src={decImg} alt="待识别图片" />
              ) : (
                <div className="qr-empty">
                  <ScanOutlined />
                  <p>点击选择 / 拖入图片 / 直接 Ctrl+V 粘贴截图</p>
                </div>
              )}
              {decBusy && <div className="qr-loading">识别中…</div>}
            </div>
            <input ref={fileRef} type="file" accept="image/*" hidden
              onChange={(e) => {
                const f = e.target.files?.[0];
                e.target.value = '';
                decodeBlob(f);
              }} />
          </div>

          <div className="card qr-preview">
            <div className="qr-card-head">
              <span><CopyOutlined /> 识别结果</span>
              {decTexts?.length > 1 && (
                <Button size="small" type="text" icon={<CopyOutlined />}
                  onClick={() => copyOne(decTexts.join('\n'))}>复制全部</Button>
              )}
            </div>
            {decTexts?.length ? (
              <div className="qr-results qr-scroll">
                {decTexts.map((t, i) => (
                  <div key={i} className="qr-result-row">
                    <span className="txt" title={t}>{t}</span>
                    <Button size="small" type="text" icon={<CopyOutlined />}
                      onClick={() => copyOne(t)} title="复制" />
                  </div>
                ))}
              </div>
            ) : (
              <div className="qr-empty">
                <CopyOutlined />
                <p>{decTexts ? '没有识别到二维码' : '识别结果会显示在这里'}</p>
              </div>
            )}
          </div>
        </div>
      )}
    </div>
  );
}
