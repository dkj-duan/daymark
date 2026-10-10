/* 批量生成 / 批量重写 弹窗：范围选择 + 模式说明 + 选项。
   重写模式会先回滚各章存档侧效应与工具写，再走细纲→正文→评审→润色→存档。 */
import React, { useMemo, useState } from 'react';
import { Modal, InputNumber, Switch, Button, Tag } from 'antd';
import {
  ThunderboltOutlined, ReloadOutlined, CheckOutlined,
} from '@ant-design/icons';

const STEPS = ['细纲', '正文', '评审', '润色', '存档'];

export default function NovelBatchModal({ open, mode = 'generate', chapters = [],
                                          onClose, onOk, running = false }) {
  const [from, setFrom] = useState(1);
  const [to, setTo] = useState(0);
  const [autoReview, setAutoReview] = useState(true);
  const total = chapters.length;
  const f = Math.max(1, Math.min(from || 1, total || 1));
  const t = Math.max(f, Math.min(to || total, total));
  const count = total ? t - f + 1 : 0;
  const isRewrite = mode === 'rewrite';
  const picked = useMemo(
    () => chapters.slice(f - 1, t).map((c, i) => ({
      no: f + i,
      title: c.title || `第${f + i}章`,
      empty: !(c.word_count || 0),   // 列表是轻量行（不带 body），用字数判空
    })),
    [chapters, f, t]);

  return (
    <Modal open={open} width={560} footer={null} onCancel={onClose}
           title={isRewrite ? '批量重写' : '批量生成'}>
      <div className="nbat">
        <div className={`nbat-hero${isRewrite ? ' rewrite' : ''}`}>
          <div className="nbat-hero-ico">
            {isRewrite ? <ReloadOutlined /> : <ThunderboltOutlined />}
          </div>
          <div>
            <div className="nbat-hero-title">
              {isRewrite
                ? '按细纲重写选中章节，并回滚存档与工具写'
                : '逐章自动完成：细纲 → 正文 → 评审 → 润色 → 存档'}
            </div>
            <div className="nbat-hero-sub">
              {isRewrite
                ? '会先回滚本章已写回的设定（人物状态 / 埋点 / 回收），正文重写后重新归档'
                : '批量信任模式：存档自动写回设定集，结束后请复核审查报告'}
            </div>
          </div>
        </div>

        <div className="nbat-row">
          <span className="nbat-label">章节范围</span>
          <div className="nbat-range">
            <InputNumber min={1} max={total} value={f} onChange={(v) => setFrom(v ?? 1)} />
            <span className="nbat-dash">至</span>
            <InputNumber min={1} max={total} value={t} onChange={(v) => setTo(v ?? total)} />
            <span className="nbat-count">共 {count} 章</span>
          </div>
        </div>

        <div className="nbat-chs">
          {picked.map((c) => (
            <div key={c.no} className="nbat-ch">
              <span className="nbat-ch-no">{c.no}</span>
              <span className="nbat-ch-title">{c.title}</span>
              {c.empty
                ? <Tag>空</Tag>
                : (isRewrite ? <Tag color="orange">将重写</Tag> : <Tag color="blue">已有正文</Tag>)}
            </div>
          ))}
          {picked.length === 0 && <div className="nbat-empty">请选择章节</div>}
        </div>

        <div className="nbat-steps">
          {(isRewrite ? ['回滚', ...STEPS] : STEPS).map((s) => (
            <span key={s} className="nbat-step">
              <i><CheckOutlined /></i>{s}
            </span>
          ))}
        </div>

        <div className="nbat-opts">
          <Switch size="small" checked={autoReview} onChange={setAutoReview} />
          <span>记录每章评审结论（含细纲匹配度）</span>
        </div>

        {isRewrite && (
          <div className="nbat-warn">
            重写不可自动撤回：旧正文会被覆盖，旧存档侧效应会先回滚。建议先「导出」备份。
          </div>
        )}

        <div className="nbat-actions">
          <Button onClick={onClose}>取消</Button>
          <Button type="primary" loading={running} disabled={!count}
                  icon={isRewrite ? <ReloadOutlined /> : <ThunderboltOutlined />}
                  onClick={() => onOk({ from: f, to: t, auto_review: autoReview, rewrite: isRewrite })}>
            {isRewrite ? `重写 ${count} 章` : `生成 ${count} 章`}
          </Button>
        </div>
      </div>
    </Modal>
  );
}
