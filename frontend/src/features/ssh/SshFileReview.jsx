import React, { useEffect, useState } from 'react';
import { Button, Input, Modal, Spin } from 'antd';
import { api } from '../../lib/api.js';
import { prepareExcerpt, reviewQuestion, reviewQuestions } from './fileReview.js';

export default function SshFileReview({ sessionId, sessionLabel, path, busy, onCancel, onSend }) {
  const [excerpt, setExcerpt] = useState('');
  const [question, setQuestion] = useState(() => reviewQuestion(path));
  const [error, setError] = useState('');
  const [loading, setLoading] = useState(true);
  useEffect(() => {
    const controller = new AbortController();
    const { signal } = controller;
    api('POST', '/api/ssh/ai/file-preview', { session_id: sessionId, path }, { signal })
      .then(result => {
        if (signal.aborted) return;
        const text = prepareExcerpt(result.text);
        if (!text.trim()) throw new Error('文件开头没有可解读的文字');
        setExcerpt(text);
      })
      .catch(e => { if (!signal.aborted) setError(e.message || '无法读取文件'); })
      .finally(() => { if (!signal.aborted) setLoading(false); });
    return () => controller.abort();
  }, [sessionId, path]);

  const ready = !loading && !error && !busy && !!question.trim() && !!excerpt.trim();
  return <Modal open title="AI 解读文件" width={660} onCancel={onCancel} cancelText="取消"
    okText="发送到新对话" okButtonProps={{ disabled: !ready }}
    onOk={() => { if (ready) onSend(question.trim(), excerpt); }}>
    <div className="sf-review">
      <span className="sf-file-path">{sessionLabel} · {path}</span>
      {loading ? <Spin /> : error ? <div role="alert">{error}</div> : <>
        <label htmlFor="sf-excerpt">文件开头最多 8 KB，可直接编辑</label>
        <Input.TextArea id="sf-excerpt" value={excerpt} rows={9} maxLength={8192} spellCheck={false}
          onChange={e => setExcerpt(e.target.value)} />
        <small>已尝试隐藏常见凭据。请核对并删除剩余敏感信息。发送时使用此处的文本，不附带终端输出。</small>
        <div className="sf-presets">
          {reviewQuestions.map(q => <Button key={q.label} size="small"
            type={question === q.prompt ? 'primary' : 'default'} onClick={() => setQuestion(q.prompt)}>{q.label}</Button>)}
        </div>
        <Input.TextArea aria-label="解读要求" value={question} rows={2} onChange={e => setQuestion(e.target.value)} />
        {busy && <small>当前回答完成后即可发送</small>}
      </>}
    </div>
  </Modal>;
}
