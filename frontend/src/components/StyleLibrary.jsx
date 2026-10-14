/* 参考风格库：上传/粘贴范文 → AI 总结风格说明书（可手改）→ 书引用后全程生效。
   入口：书架「新建小说」弹窗的「参考风格」、工作台书籍卡「风格」气泡。 */
import React, { useCallback, useEffect, useRef, useState } from 'react';
import {
  App as AntApp, Button, Modal, Input, Tag, Select, Spin, Tooltip,
} from 'antd';
import {
  PlusOutlined, DeleteOutlined, RobotOutlined, UploadOutlined, SaveOutlined,
  FileTextOutlined,
} from '@ant-design/icons';
import { api } from '../lib/api.js';

const blank = () => ({ uid: '', name: '', card: '', note: '', samples: [] });

/* 范文正文净重：剔零宽字符（网页复制常带，看着空白但 length>0）再去空白 */
const MIN_CHARS = 30;
const cleanText = (t) => String(t || '')
  .replace(/[\u200b\u200c\u200d\u2060\ufeff]/g, '').trim();
const chars = (s) => cleanText(s && s.text).length;
const sampleName = (s, i) => (s && s.title) || `范文${i + 1}`;

/* 这次总结用哪条连接 / 要不要思考：记住上次选择，没选过就跟随小说 AI 设置 */
const LS_CONN = 'vigil.styleDigest.conn';
const LS_THINK = 'vigil.styleDigest.think';
const lsGet = (k) => { try { return localStorage.getItem(k) || ''; } catch (e) { return ''; } };
const lsSet = (k, v) => { try { localStorage.setItem(k, v); } catch (e) { /* 忽略 */ } };

const THINK_OPTS = [
  { value: 'auto', label: '思考·自动' },
  { value: 'on', label: '思考·开' },
  { value: 'off', label: '思考·关' },
];

export default function StyleLibrary({ open, onClose, onSaved }) {
  const { message, modal } = AntApp.useApp();
  const [items, setItems] = useState(null);
  const [form, setForm] = useState(blank());
  const [paste, setPaste] = useState('');
  const [busy, setBusy] = useState(false);
  const [saving, setSaving] = useState(false);
  const [conns, setConns] = useState([]);
  const [connId, setConnId] = useState(() => lsGet(LS_CONN));
  const [think, setThink] = useState(() => lsGet(LS_THINK) || 'auto');
  const fileRef = useRef(null);

  const load = useCallback(async (keepUid) => {
    try {
      const d = await api('GET', '/api/novel-styles');
      const list = d.items || [];
      setItems(list);
      onSaved?.(list);
      if (keepUid) {
        const hit = list.find((s) => s.uid === keepUid);
        setForm(hit ? { ...hit } : blank());
      }
    } catch (e) { message.error(e.message); }
  }, [message, onSaved]);

  useEffect(() => { if (open) load(); }, [open, load]);

  /* 可选的调用参数：连接列表 + 小说场景默认（没手动选过就跟随它） */
  useEffect(() => {
    if (!open) return;
    api('GET', '/api/settings').then((d) => {
      setConns(d.llm?.connections || []);
      const scene = d.ai?.novel || {};
      if (!lsGet(LS_CONN)) setConnId(scene.connection_id || '');
      if (!lsGet(LS_THINK)) setThink(scene.thinking || 'auto');
    }).catch(() => { /* 读不到就跟随默认，不挡总结 */ });
  }, [open]);

  const pick = (row) => setForm(row ? { ...row } : blank());

  const addPaste = () => {
    const text = cleanText(paste);
    if (text.length < MIN_CHARS) {
      message.warning(text
        ? `这段只有 ${text.length} 字：至少 ${MIN_CHARS} 字才提炼得出风格`
        : '这段里没有正文（可能只复制到了空白）——换个来源重新复制，或改用「上传文件」');
      return;
    }
    setForm((f) => ({
      ...f,
      samples: [...(f.samples || []),
                { title: `粘贴片段 ${(f.samples || []).length + 1}`, text }],
    }));
    setPaste('');
  };

  const addFiles = async (files) => {
    const picked = Array.from(files || []).slice(0, 8);
    const added = [];
    for (const file of picked) {
      try {
        const text = await file.text();
        added.push({ title: file.name.replace(/\.[^.]+$/, ''), text });
      } catch (e) { message.error(`读取 ${file.name} 失败`); }
    }
    if (added.length) {
      setForm((f) => ({ ...f, samples: [...(f.samples || []), ...added] }));
      message.success(`已加入 ${added.length} 篇范文`);
    }
  };

  const digest = async () => {
    const all = form.samples || [];
    const usable = all.filter((s) => chars(s) >= MIN_CHARS);
    const bad = all.filter((s) => chars(s) < MIN_CHARS);
    if (!usable.length) {
      message.warning(all.length
        ? `这 ${all.length} 篇范文都没有正文字数（可能粘贴失败或只复制到空白）——重新粘贴或改用「上传文件」`
        : '先上传或粘贴至少一篇参考文章');
      return;
    }
    if (bad.length) {
      message.warning(`有 ${bad.length} 篇范文没有正文，本次已跳过：`
        + bad.map((s, i) => sampleName(s, i)).join('、'));
    }
    setBusy(true);
    try {
      const d = await api('POST', '/api/novel-styles/digest', {
        samples: usable, note: form.note || '',
        connection_id: connId || '', thinking: think || '',
      });
      if ((d.skipped || []).length) {
        message.warning(`服务端跳过了 ${d.skipped.length} 篇没有正文的范文：`
          + d.skipped.slice(0, 4).join('、'));
      }
      setForm((f) => ({ ...f, card: d.card || '' }));
      message.success('风格说明书已生成——可直接用，也可再改');
    } catch (e) { message.error(e.message); }
    finally { setBusy(false); }
  };

  const save = async () => {
    if (!form.name.trim()) { message.warning('先给这份风格起个名字'); return; }
    setSaving(true);
    try {
      const body = {
        name: form.name, card: form.card || '', note: form.note || '',
        samples: form.samples || [],
      };
      const d = form.uid
        ? await api('PUT', `/api/novel-styles/${form.uid}`, body)
        : await api('POST', '/api/novel-styles', body);
      await load(d.style && d.style.uid);
      message.success('已保存');
    } catch (e) { message.error(e.message); }
    finally { setSaving(false); }
  };

  const remove = () => {
    if (!form.uid) return;
    modal.confirm({
      title: `删除风格《${form.name || '未命名'}》？`,
      content: '引用它的作品会自动解绑，后续生成不再带这套风格。',
      okText: '删除', okButtonProps: { danger: true },
      onOk: async () => {
        try {
          await api('DELETE', `/api/novel-styles/${form.uid}`);
          setForm(blank());
          await load();
        } catch (e) { message.error(e.message); }
      },
    });
  };

  return (
    <Modal open={open} title="参考风格库" width={900} onCancel={onClose} footer={null}
           destroyOnClose>
      <div className="sl-wrap">
        <div className="sl-side">
          <Button size="small" type="primary" icon={<PlusOutlined />}
                  onClick={() => pick(null)} block>
            新建风格
          </Button>
          {items === null ? (
            <div className="sl-loading"><Spin size="small" /></div>
          ) : items.length === 0 ? (
            <div className="sl-empty">还没有风格：上传几篇你喜欢的文章，让 AI 提炼</div>
          ) : (
            <div className="sl-list">
              {items.map((s) => (
                <button key={s.uid} type="button"
                        className={`sl-item${form.uid === s.uid ? ' on' : ''}`}
                        onClick={() => pick(s)}>
                  <b>{s.name || '未命名'}</b>
                  <i>{(s.samples || []).length} 篇范文 ·{' '}
                    {(s.source_words || 0).toLocaleString()} 字</i>
                </button>
              ))}
            </div>
          )}
        </div>

        <div className="sl-main">
          <div className="sl-field">
            <label>风格名</label>
            <Input value={form.name} maxLength={80} placeholder="如：冷峻短句 / 番茄爽文·女频"
                   onChange={(e) => setForm((f) => ({ ...f, name: e.target.value }))} />
          </div>

          <div className="sl-field">
            <label>
              参考文章（{(form.samples || []).length} 篇）
              <span className="sl-hint">
                txt / md，建议单篇 1000 字以上；少于 {MIN_CHARS} 字或只有空白的不算数
              </span>
            </label>
            {(form.samples || []).length > 0 && (
              <div className="sl-samples">
                {(form.samples || []).map((s, i) => {
                  const n = chars(s);
                  return (
                    <Tag key={`${s.title}-${i}`} icon={<FileTextOutlined />}
                         color={n >= MIN_CHARS ? undefined : 'red'}
                         closable
                         onClose={() => setForm((f) => ({
                           ...f, samples: (f.samples || []).filter((_, j) => j !== i),
                         }))}>
                      {sampleName(s, i)}（{n} 字{n >= MIN_CHARS ? '' : ' · 没正文'}）
                    </Tag>
                  );
                })}
              </div>
            )}
            <div className="sl-add">
              <Input.TextArea rows={3} value={paste} placeholder="也可以直接粘贴一段范文正文…"
                              onChange={(e) => setPaste(e.target.value)} />
              <div className="sl-add-btns">
                <Button size="small" onClick={addPaste}>加入粘贴内容</Button>
                <Button size="small" icon={<UploadOutlined />}
                        onClick={() => fileRef.current?.click()}>上传文件</Button>
                <input ref={fileRef} type="file" multiple hidden
                       accept=".txt,.md,.markdown,.text" 
                       onChange={(e) => {
                         addFiles(e.target.files);
                         e.target.value = '';
                       }} />
              </div>
            </div>
          </div>

          <div className="sl-field">
            <label>
              风格说明书
              <span className="sl-hint">AI 总结后可手改；生成时整段进 system，必须具体到能照着写</span>
            </label>
            <Input.TextArea rows={9} value={form.card}
                            placeholder="点下方「AI 总结风格」自动生成，或自己写：句式节奏 / 视角 / 意象 / 对话与标点 / 情绪结构 / 禁忌"
                            onChange={(e) => setForm((f) => ({ ...f, card: e.target.value }))} />
          </div>

          <div className="sl-field">
            <label>作者补充要求（可空）</label>
            <Input value={form.note} maxLength={2000}
                   placeholder="比说明书更硬的约束，如：不许出现现代网络词"
                   onChange={(e) => setForm((f) => ({ ...f, note: e.target.value }))} />
          </div>

          <div className="sl-call">
            <span className="sl-call-label">这次总结用</span>
            <Select size="small" style={{ width: 188 }} popupMatchSelectWidth={false}
                    allowClear placeholder="跟随小说 AI 设置"
                    value={connId || undefined}
                    options={conns.map((c) => ({
                      value: c.id,
                      label: `${c.name || c.provider}${c.model ? ` · ${c.model}` : ''}`,
                    }))}
                    onChange={(v) => {
                      const next = v || '';
                      setConnId(next);
                      lsSet(LS_CONN, next);
                    }} />
            <Select size="small" style={{ width: 106 }} value={think}
                    options={THINK_OPTS}
                    onChange={(v) => { setThink(v); lsSet(LS_THINK, v); }} />
            <span className="sl-hint">只影响这次总结；正文生成仍按「设置 → 小说 AI」</span>
          </div>

          <div className="sl-foot">
            <Tooltip title="按范文提炼风格说明书（会覆盖当前说明书，可先备份）">
              <Button icon={<RobotOutlined />} loading={busy} onClick={digest}>
                AI 总结风格
              </Button>
            </Tooltip>
            <span className="sl-flex" />
            {form.uid && (
              <Button danger type="text" icon={<DeleteOutlined />} onClick={remove}>
                删除
              </Button>
            )}
            <Button type="primary" icon={<SaveOutlined />} loading={saving} onClick={save}>
              保存
            </Button>
          </div>
        </div>
      </div>
    </Modal>
  );
}
