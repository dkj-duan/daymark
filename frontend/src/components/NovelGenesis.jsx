/* 生成向导（空书）：一段简述 + 篇幅/风格 → AI 生成整本书框架。
   生成中为分步时间轴动画 + 悬浮对话泡（AI 思考与输出实时滚出）。 */
import React, { useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Input } from 'antd';
import { ArrowLeftOutlined, CheckOutlined, FormOutlined } from '@ant-design/icons';
import { api } from '../api.js';
import AiChatBubble from './AiChatBubble.jsx';
import { STYLE_PRESETS, LENGTH_PRESETS } from '../novelPresets.js';
const STEPS = ['生成总纲', '生成人物与世界观', '规划长线伏笔',
  '生成分卷大纲与第一卷细纲', '章节落位'];

export default function NovelGenesis({ uid, title, genre, style: styleProp,
                                      lengthType: lengthProp, onTitleSave,
                                      onDone, onSkip,
                                      backLabel = '跳过，手动搭建' }) {
  const { message } = AntApp.useApp();
  const [premise, setPremise] = useState('');
  // 创建阶段选好的风格/篇幅直接继承，不再让用户点一遍
  const [lengthType, setLengthType] = useState(lengthProp || 'medium');
  const [style, setStyle] = useState(styleProp || 'fanqie');
  const [gen, setGen] = useState(null);       // gen-status 全量（含 live/messages）
  const [chatOpen, setChatOpen] = useState(false);
  const [showPickers, setShowPickers] = useState(false);
  const pollRef = useRef(null);
  useEffect(() => () => clearInterval(pollRef.current), []);
  const styleLabel = (STYLE_PRESETS.find((x) => x.value === style) || {}).label;
  const lengthLabel = (LENGTH_PRESETS.find((x) => x.value === lengthType) || {}).label;

  const phase = !gen ? 'form' : gen.running ? 'running'
    : gen.error ? 'error' : 'done';
  const idx = gen?.step_idx ?? -1;

  const startGen = async () => {
    if (!premise.trim()) { message.warning('先写下你的创意'); return; }
    setChatOpen(true);
    try {
      await api('POST', `/api/novels/${uid}/generate-all`,
        { premise: premise.trim(), style, length_type: lengthType });
      setGen({ step_idx: 0, running: true, done: false, error: null,
               steps: STEPS });
      pollRef.current = setInterval(async () => {
        try {
          const st = await api('GET', `/api/novels/${uid}/gen-status`);
          setGen(st);
          if (st.done) {
            clearInterval(pollRef.current);
            if (!st.error) setTimeout(onDone, 1400);   // 完成动画停留一下
          }
        } catch { clearInterval(pollRef.current); }
      }, 1000);
    } catch (e) { message.error(e.message); }
  };

  const stopGen = async () => {
    try { await api('POST', `/api/novels/${uid}/batch-stop`); } catch { /* ignore */ }
  };

  return (
    <div className="nwg">
      <div className={`nwg-head nwg-rise${phase !== 'form' ? ' nwg-head-run' : ''}`}>
        <div className={`nwg-halo${phase === 'running' ? ' run' : ''}`}>
          <FormOutlined />
        </div>
        <div>
          <div className="nwg-title">
            {phase === 'form' && '从一段简述开始'}
            {phase === 'running' && 'AI 正在搭建这本书的世界…'}
            {phase === 'error' && '生成失败了'}
            {phase === 'done' && '框架搭建完成'}
          </div>
          <div className="nwg-sub">
            {phase === 'form'
              ? '描述你的创意：题材、主角、核心冲突、金手指…越具体，AI 搭得越准。'
              : phase === 'running'
                ? `《${title || '未命名'}》· ${styleLabel} · ${lengthLabel}${genre ? ` · ${genre}` : ''}`
                : phase === 'done'
                  ? '设定、大纲与章节已就位，正在进入工作台…'
                  : '可以重试，或跳过后手动搭建。'}
          </div>
        </div>
      </div>

      {phase === 'form' ? (
        <>
          <div className="nwg-row nwg-rise" style={{ animationDelay: '90ms' }}>
            <span className="nwg-label">创建设定</span>
            <div className="nwg-preset">
              {genre && <span className="nwg-chip">题材 {genre}</span>}
              <span className="nwg-chip">风格 {styleLabel}</span>
              <span className="nwg-chip">篇幅 {lengthLabel}</span>
              {(styleProp || lengthProp) && (
                <button type="button" className="nwg-link"
                        onClick={() => setShowPickers((v) => !v)}>
                  {showPickers ? '收起' : '修改'}
                </button>
              )}
            </div>
          </div>
          {showPickers && (
            <>
              <div className="nwg-row nwg-rise" style={{ animationDelay: '50ms' }}>
                <span className="nwg-label">篇幅</span>
                <div className="nwg-opts">
                  {LENGTH_PRESETS.map((l) => (
                    <button key={l.value}
                            className={`nwg-opt${lengthType === l.value ? ' on' : ''}`}
                            onClick={() => setLengthType(l.value)}>
                      <span className="nwg-opt-label">{l.label}</span>
                      <span className="nwg-opt-desc">{l.desc}</span>
                      {lengthType === l.value && (
                        <CheckOutlined className="nwg-opt-check" />)}
                    </button>
                  ))}
                </div>
              </div>
              <div className="nwg-row nwg-rise" style={{ animationDelay: '120ms' }}>
                <span className="nwg-label">风格</span>
                <div className="nwg-opts">
                  {STYLE_PRESETS.map((st) => (
                    <button key={st.value}
                            className={`nwg-opt${style === st.value ? ' on' : ''}`}
                            onClick={() => setStyle(st.value)}>
                      <span className="nwg-opt-label">{st.label}</span>
                      <span className="nwg-opt-desc">{st.desc}</span>
                      {style === st.value && (
                        <CheckOutlined className="nwg-opt-check" />)}
                    </button>
                  ))}
                </div>
              </div>
            </>
          )}
          <Input.TextArea
            className="nwg-area nwg-rise" style={{ animationDelay: '170ms' }}
            rows={7} maxLength={2000} value={premise}
            placeholder={'例：灵气复苏第三年，S市大二学生林默在地铁塌陷现场被一枚饕餮纹印章寄生，获得吞噬万物的能力——却不知体内寄宿着等待夺舍的凶兽残魂，而隐世古族已把他列为猎杀目标。'}
            onChange={(e) => setPremise(e.target.value)} />
          <div className="nwg-actions nwg-rise" style={{ animationDelay: '250ms' }}>
            <Button type="primary" size="large" icon={<FormOutlined />}
                    disabled={!premise.trim()} onClick={startGen}
                    className="nwg-go">
              AI 生成整本书框架
            </Button>
            <Button size="small" type="text" onClick={onSkip}>{backLabel}</Button>
            <span className="nwg-count">{premise.length} / 2000</span>
          </div>
          <div className="nwg-flow nwg-rise" style={{ animationDelay: '320ms' }}>
            <span className="nwg-flow-label">将依次生成</span>
            {STEPS.map((s, i) => (
              <React.Fragment key={s}>
                <span className="nwg-flow-chip">{s}</span>
                {i < STEPS.length - 1 && <i className="nwg-flow-sep">›</i>}
              </React.Fragment>
            ))}
          </div>
          <p className="nwg-hint nwg-rise" style={{ animationDelay: '380ms' }}>
            生成后可逐项修改，再逐章「写整章」。
          </p>
        </>
      ) : (
        <div className="nwg-run">
          <div className="nwg-timeline">
            {STEPS.map((st, i) => {
              const state = phase === 'done' || i < idx ? 'done'
                : i === idx ? 'doing' : 'wait';
              return (
                <div key={st}
                     className={`nwg-tstep ${state}`}
                     style={{ animationDelay: `${i * 90}ms` }}>
                  <span className="nwg-tico">
                    {state === 'done' ? <CheckOutlined /> : i + 1}
                  </span>
                  <span className="nwg-tlabel">
                    {st}
                    {state === 'doing' && <span className="nwg-dots"><i /><i /><i /></span>}
                  </span>
                </div>
              );
            })}
          </div>
          {phase === 'running' && (
            <div className="nwg-progress">
              <span style={{ width: `${Math.round(((idx + 1) / STEPS.length) * 88)}%` }} />
            </div>
          )}
          {phase === 'error' && (
            <>
              <p className="nwg-error">{gen.error}（可重试）</p>
              <Button onClick={() => setGen(null)}>返回重填</Button>
            </>
          )}
          {phase === 'done' && (
            <div className="nwg-done-row">
              <Button type="primary" onClick={onDone}>进入工作台</Button>
            </div>
          )}
        </div>
      )}

      {(phase === 'running' || phase === 'done') && (
        <>
          <AiChatBubble
            open={chatOpen} onToggle={() => setChatOpen((o) => !o)}
            live={gen?.live} messages={gen?.messages || []}
            label="AI 的思考与输出" />
        </>
      )}
    </div>
  );
}
