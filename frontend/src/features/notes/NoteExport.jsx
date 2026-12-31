/** 批量导出的任务进度、取消和下载。 */
import React, { forwardRef, useEffect, useImperativeHandle, useState } from 'react';
import { Alert, Button, Modal, Progress, Radio, Select } from 'antd';
import { DownloadOutlined, FolderOpenOutlined } from '@ant-design/icons';
import { api } from '../../lib/api.js';

const NoteExport = forwardRef(function NoteExport({ beforeStart, noteUid, hideTrigger = false }, ref) {
  const [open, setOpen] = useState(false);
  const [job, setJob] = useState(null);
  const [jobId, setJobId] = useState('');
  const [error, setError] = useState('');
  const [starting, setStarting] = useState(false);
  const [retry, setRetry] = useState(0);
  const [scope, setScope] = useState('all');
  const [options, setOptions] = useState([]);
  const [selected, setSelected] = useState([]);

  useEffect(() => {
    if (!open || !jobId || error || (job && job.status !== 'running')) return undefined;
    let active = true;
    let timer;
    const poll = async () => {
      try {
        const result = await api('GET', `/api/notes/export/${jobId}`);
        if (!active) return;
        setJob(result);
        if (result.status === 'running') timer = setTimeout(poll, 800);
      } catch (e) { if (active) setError(`无法查询导出进度：${e.message}`); }
    };
    poll();
    return () => { active = false; clearTimeout(timer); };
  }, [open, jobId, error, retry]);

  const show = async () => {
    setOpen(true); setJob(null); setJobId(''); setError('');
    setSelected([]); setScope('all');
    if (noteUid) return;
    setStarting(true);
    try {
      let page = 1; let items = []; let result;
      do {
        result = await api('GET', `/api/notes?page=${page++}&page_size=200`);
        items = items.concat(result.items || []);
      } while (items.length < result.total && result.items?.length);
      setOptions(items.map((item) => ({ value: item.uid, label: item.title || '无标题' })));
    } catch (e) { setError(`加载笔记失败：${e.message}`); }
    finally { setStarting(false); }
  };
  const start = async () => {
    setError(''); setStarting(true);
    try {
      if (!await beforeStart()) throw new Error('当前笔记未保存，请先处理保存失败');
      const ids = noteUid ? [noteUid] : scope === 'selected' ? selected : null;
      if (ids && !ids.length) throw new Error('请选择要导出的笔记');
      const request = ids ? { note_uids: ids, ...(noteUid ? { format: 'markdown' } : {}) } : {};
      if (window.pywebview?.api?.pick_folder) {
        const dir = await window.pywebview.api.pick_folder();
        if (!dir) return;
        request.target_dir = dir;
      }
      const result = await api('POST', '/api/notes/export', request);
      setJobId(result.job_id);
    } catch (e) { setError(e.message); }
    finally { setStarting(false); }
  };
  const cancel = async () => {
    try { await api('POST', `/api/notes/export/${jobId}/cancel`); setError(''); setRetry((n) => n + 1); }
    catch (e) { setError(`取消失败：${e.message}`); }
  };
  useImperativeHandle(ref, () => ({ open: show }));

  const running = starting || (jobId && !error && (!job || job.status === 'running'));
  const hasPicker = Boolean(window.pywebview?.api?.pick_folder);
  const footer = [
    !running && <Button key="close" onClick={() => setOpen(false)}>{jobId ? '关闭' : '取消'}</Button>,
    running && jobId && <Button key="cancel" onClick={cancel}>取消导出</Button>,
    error && jobId && <Button key="retry" type="primary" onClick={() => { setError(''); setRetry((n) => n + 1); }}>重试查询</Button>,
    !jobId && !starting && <Button key="start" type="primary"
      icon={hasPicker ? <FolderOpenOutlined /> : <DownloadOutlined />} onClick={start}>
      {hasPicker ? '选择文件夹并导出' : '开始导出'}
    </Button>,
    job?.status === 'done' && !job.result?.path && <Button key="download" type="primary"
      icon={<DownloadOutlined />} href={`/api/notes/export/${jobId}/download`}>
      {noteUid ? '下载 Markdown' : '下载压缩包'}
    </Button>,
  ].filter(Boolean);
  return (
    <>
      {!hideTrigger && (
        <Button size={noteUid ? "small" : undefined} type={noteUid ? "text" : "default"} icon={<DownloadOutlined />} onClick={show} aria-label={noteUid ? "导出这篇笔记" : "批量导出"}>{!noteUid && "批量导出"}</Button>
      )}
      <Modal title={noteUid ? "导出笔记" : "批量导出笔记"} open={open} onCancel={() => setOpen(false)}
        footer={footer} closable={!running} maskClosable={!running} keyboard={!running}>
        <p>{noteUid ? '导出为 Markdown 文件；附件保留应用内链接，不会随文件导出。' : '导出 Markdown、附件及清单；回收站内容不包含在内。'}</p>
        {!noteUid && !jobId && <>
          <Radio.Group value={scope} onChange={(e) => setScope(e.target.value)}
            options={[{ label: '全部笔记', value: 'all' }, { label: '选择笔记', value: 'selected' }]} />
          {scope === 'selected' && <Select mode="multiple" showSearch optionFilterProp="label"
            style={{ width: '100%', marginTop: 12 }} placeholder="选择要导出的笔记"
            value={selected} onChange={setSelected} options={options} />}
        </>}
        {running && <Progress percent={job?.percent || 0} status="active" />}
        {error && <Alert type="error" showIcon message={error} />}
        {job?.status === 'error' && <Alert type="error" showIcon message={job.error || '导出失败'} />}
        {job?.status === 'cancelled' && <Alert type="info" showIcon message="已取消导出" />}
        {job?.status === 'done' && (
          <Alert type={job.result?.missing ? 'warning' : 'success'} showIcon
            message={noteUid ? 'Markdown 文件已生成' : `已导出 ${job.result?.notes || 0} 篇笔记，${job.result?.attachments || 0} 个附件`}
            description={noteUid ? '附件不会随 Markdown 文件导出。' : job.result?.missing ? `${job.result.missing} 个附件未在本机找到，详情见压缩包内 manifest.json。` : '附件与 Markdown 可一同解压使用。'} />
        )}
        {job?.result?.path && <Alert type="success" showIcon message={`已保存到 ${job.result.path}`} />}

      </Modal>
    </>
  );
});

export default NoteExport;
