/** 批量导出的任务进度、取消和下载。 */
import React, { useEffect, useState } from 'react';
import { Alert, Button, Modal, Progress, Space } from 'antd';
import { DownloadOutlined } from '@ant-design/icons';
import { api } from '../../lib/api.js';

export default function NoteExport({ beforeStart }) {
  const [open, setOpen] = useState(false);
  const [job, setJob] = useState(null);
  const [jobId, setJobId] = useState('');
  const [error, setError] = useState('');
  const [starting, setStarting] = useState(false);
  const [retry, setRetry] = useState(0);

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

  const start = async () => {
    setOpen(true); setJob(null); setJobId(''); setError(''); setStarting(true);
    try {
      if (!await beforeStart()) throw new Error('当前笔记未保存，请先处理保存失败');
      const result = await api('POST', '/api/notes/export');
      setJobId(result.job_id);
    } catch (e) { setError(e.message); }
    finally { setStarting(false); }
  };
  const cancel = async () => {
    try { await api('POST', `/api/notes/export/${jobId}/cancel`); setError(''); setRetry((n) => n + 1); }
    catch (e) { setError(`取消失败：${e.message}`); }
  };
  const running = starting || (jobId && (!job || job.status === 'running'));
  return (
    <>
      <Button icon={<DownloadOutlined />} onClick={start}>批量导出</Button>
      <Modal title="导出全部笔记" open={open} onCancel={() => setOpen(false)}
        footer={null} closable={!running} maskClosable={!running} keyboard={!running}>
        <p>导出 Markdown、附件及清单；回收站内容不包含在内。</p>
        {running && <Progress percent={job?.percent || 0} status="active" />}
        {error && <Alert type="error" showIcon message={error} />}
        {job?.status === 'error' && <Alert type="error" showIcon message={job.error || '导出失败'} />}
        {job?.status === 'cancelled' && <Alert type="info" showIcon message="已取消导出" />}
        {job?.status === 'done' && (
          <Alert type={job.result?.missing ? 'warning' : 'success'} showIcon
            message={`已导出 ${job.result?.notes || 0} 篇笔记，${job.result?.attachments || 0} 个附件`}
            description={job.result?.missing ? `${job.result.missing} 个附件未在本机找到，详情见压缩包内 manifest.json。` : '附件与 Markdown 可一同解压使用。'} />
        )}
        <Space style={{ marginTop: 16 }}>
          {running && jobId && <Button onClick={cancel}>取消导出</Button>}
          {error && jobId && <Button onClick={() => { setError(''); setRetry((n) => n + 1); }}>重试查询</Button>}
          {job?.status === 'done' && <Button type="primary" href={`/api/notes/export/${jobId}/download`}>下载压缩包</Button>}
          {!running && <Button onClick={() => setOpen(false)}>关闭</Button>}
        </Space>
      </Modal>
    </>
  );
}
