/* 批量重命名弹窗：模板 / 查找替换 / AI 建议 三种规则 → 旧名→新名预览 → 应用。

   预览与应用同口径：服务端 plan_renames 做了与应用端一致的去重模拟
   （磁盘已存在与批内重名都会「 (2)」），所以预览所见即应用所得。 */
import React, { useEffect, useMemo, useState } from 'react';
import { App as AntApp, Button, Checkbox, Input, InputNumber, Modal, Radio } from 'antd';
import { RobotOutlined } from '@ant-design/icons';
import { api } from '../../lib/api.js';

const DEFAULT_RULE = {
  mode: 'template', template: '{name}_{n}', find: '', replace: '',
  use_regex: false, start: 1, step: 1, pad: 2,
};

export default function FmRenameModal({ open, entries, onClose, onDone }) {
  const { message, modal } = AntApp.useApp();
  const [rule, setRule] = useState(DEFAULT_RULE);
  const [rows, setRows] = useState([]);
  const [previewing, setPreviewing] = useState(false);
  const [aiNames, setAiNames] = useState(null);
  const [aiBusy, setAiBusy] = useState(false);
  const [applying, setApplying] = useState(false);

  const paths = useMemo(() => (entries || []).map((e) => e.path), [entries]);

  useEffect(() => {
    if (open) {
      setRule(DEFAULT_RULE);
      setRows([]);
      setAiNames(null);
    }
  }, [open]);

  /* 规则变化去抖 250ms 拉预览；AI 建议模式下没建议就不请求 */
  useEffect(() => {
    if (!open || !paths.length) return undefined;
    if (rule.mode === 'ai' && !aiNames) {
      setRows([]);
      return undefined;
    }
    const t = setTimeout(async () => {
      setPreviewing(true);
      try {
        const payload = aiNames && rule.mode === 'ai'
          ? { mode: 'ai', names: aiNames }
          : {
            mode: rule.mode, template: rule.template, find: rule.find,
            replace: rule.replace, use_regex: rule.use_regex,
            start: rule.start, step: rule.step, pad: rule.pad,
          };
        const d = await api('POST', '/api/files/rename-plan', { paths, rule: payload });
        setRows(d.rows || []);
      } catch (e) {
        message.error(e.message || '预览失败');
      } finally {
        setPreviewing(false);
      }
    }, 250);
    return () => clearTimeout(t);
  }, [open, paths, rule, aiNames, message]);

  const runAi = async () => {
    setAiBusy(true);
    try {
      const d = await api('POST', '/api/files/rename-ai', { paths });
      const names = d.names || {};
      setAiNames(names);
      setRule((r) => ({ ...r, mode: 'ai' }));
      message.success(`AI 已建议 ${Object.keys(names).length} 个名称——确认预览后再应用`);
    } catch (e) {
      message.error(e.message || 'AI 起名失败');
    } finally {
      setAiBusy(false);
    }
  };

  const apply = async () => {
    const items = rows.filter((r) => r.new && !r.error && !r.unchanged)
      .map((r) => ({ path: r.path, name: r.new }));
    if (!items.length) {
      message.warning('没有可应用的重命名');
      return;
    }
    setApplying(true);
    try {
      const d = await api('POST', '/api/files/rename-apply', { items });
      const okCount = (d.results || []).filter((r) => r.ok).length;
      message.success(`已重命名 ${okCount} 项`);
      if (d.failed?.length) {
        modal.warning({
          title: `有 ${d.failed.length} 项未完成`,
          content: d.failed.slice(0, 6).map((f) => f.error).join('；'),
        });
      }
      onDone?.();
      onClose?.();
    } catch (e) {
      message.error(e.message || '应用失败');
    } finally {
      setApplying(false);
    }
  };

  const changedCount = rows.filter((r) => r.new && !r.error && !r.unchanged).length;

  return (
    <Modal
      title={`批量重命名（${paths.length} 项）`}
      open={open}
      width={720}
      className="fm-batch-modal"
      onCancel={onClose}
      footer={[
        <Button key="cancel" onClick={onClose}>取消</Button>,
        <Button key="ai" icon={<RobotOutlined />} loading={aiBusy}
          disabled={!paths.length} onClick={runAi}>AI 起名</Button>,
        <Button key="apply" type="primary" loading={applying} disabled={!changedCount}
          onClick={apply}>应用重命名（{changedCount}）</Button>,
      ]}
    >
      <div className="fm-batch">
        <Radio.Group
          value={rule.mode}
          optionType="button"
          buttonStyle="solid"
          options={[
            { value: 'template', label: '模板' },
            { value: 'replace', label: '查找替换' },
            { value: 'ai', label: 'AI 建议' },
          ]}
          onChange={(e) => setRule((r) => ({ ...r, mode: e.target.value }))}
        />

        {rule.mode === 'template' ? (
          <>
            <div className="fm-batch-line">
              <span className="fm-idx-label">模板</span>
              <Input value={rule.template} placeholder="{name}_{n}"
                onChange={(e) => setRule((r) => ({ ...r, template: e.target.value }))} />
            </div>
            <div className="fm-batch-line">
              <span className="fm-muted">
                可用 {'{name} {n} {date} {parent} {ext}'}；不写 {'{ext}'} 时自动保留原扩展名
              </span>
            </div>
            <div className="fm-batch-line">
              <span className="fm-idx-label">编号</span>
              <span className="fm-muted">起始</span>
              <InputNumber size="small" min={0} value={rule.start}
                onChange={(v) => setRule((r) => ({ ...r, start: v ?? 1 }))} />
              <span className="fm-muted">步长</span>
              <InputNumber size="small" min={1} value={rule.step}
                onChange={(v) => setRule((r) => ({ ...r, step: v ?? 1 }))} />
              <span className="fm-muted">补零</span>
              <InputNumber size="small" min={0} max={8} value={rule.pad}
                onChange={(v) => setRule((r) => ({ ...r, pad: v ?? 0 }))} />
            </div>
          </>
        ) : null}

        {rule.mode === 'replace' ? (
          <div className="fm-batch-line">
            <Input value={rule.find} placeholder="查找内容"
              onChange={(e) => setRule((r) => ({ ...r, find: e.target.value }))} />
            <Input value={rule.replace} placeholder="替换为"
              onChange={(e) => setRule((r) => ({ ...r, replace: e.target.value }))} />
            <Checkbox checked={rule.use_regex}
              onChange={(e) => setRule((r) => ({ ...r, use_regex: e.target.checked }))}>
              正则
            </Checkbox>
          </div>
        ) : null}

        {rule.mode === 'ai' && !aiNames ? (
          <div className="fm-muted">
            点左下「AI 起名」生成建议（模型按文件名与文本内容摘要起名，只建议、不改盘）
          </div>
        ) : null}

        <div className="fm-batch-preview fm-scroll">
          {rows.map((r) => (
            <div className={`fm-batch-row${r.error ? ' err' : ''}`} key={r.path}>
              <span className="fm-batch-old" title={r.old}>{r.old}</span>
              <span className="fm-batch-arrow">→</span>
              <span className={`fm-batch-new${r.unchanged ? ' same' : ''}`}
                title={r.error || r.new}>
                {r.error || r.new}
                {!r.error && r.unchanged ? '（未变化）' : ''}
                {!r.error && !r.unchanged && r.adjusted ? '（已去重）' : ''}
              </span>
            </div>
          ))}
          {!rows.length ? (
            <div className="fm-empty">
              {previewing ? '预览计算中…' : '输入规则后这里显示 旧名 → 新名 对照'}
            </div>
          ) : null}
        </div>
      </div>
    </Modal>
  );
}
