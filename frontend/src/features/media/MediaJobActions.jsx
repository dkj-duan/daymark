import { Button, Space } from 'antd';
import { useState } from 'react';
import { controlMediaTask } from '../../hooks/useMediaTaskPoll.js';

export default function MediaJobActions({ id, cancellable, message }) {
  const [pending, setPending] = useState('');
  const [requested, setRequested] = useState('');
  if (!id) return null;
  const cancel = async () => {
    setPending(id);
    try {
      await controlMediaTask(id, 'cancel');
      setRequested(id);
      message.info('已请求取消，正在处理的文件会在安全位置停止');
    } catch (error) {
      message.error(error.message);
    } finally {
      setPending('');
    }
  };
  return (
    <Space wrap>
      {cancellable && <Button size="small" loading={pending === id} disabled={requested === id} onClick={cancel}>
        {requested === id ? '已请求取消' : '取消任务'}
      </Button>}
      <Button type="link" size="small" href={`#/media-tasks/${id}`}>查看逐文件结果</Button>
    </Space>
  );
}
