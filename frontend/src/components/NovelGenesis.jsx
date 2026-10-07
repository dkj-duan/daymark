/* 生成向导（空书）：一段简述 + 篇幅/风格 → AI 生成整本书框架。
   生成中为分步时间轴动画 + 悬浮对话泡（AI 思考与输出实时滚出）。 */
import React, { useEffect, useRef, useState } from 'react';
import { App as AntApp, Button, Input } from 'antd';
import { ArrowLeftOutlined, CheckOutlined, FormOutlined } from '@ant-design/icons';
import { api } from '../api.js';
import AiChatBubble from './AiChatBubble.jsx';

const LENGTH_PRESETS = [
  { value: 'short', label: '短篇', desc: '1 卷 · 6-10 章 · 约 2-3 万字' },
  { value: 'medium', label: '中篇', desc: '2-3 卷 · 约 10-30 万字' },
  { value: 'long', label: '长篇', desc: '3-4 卷 · 50 万字以上' },
];
const STYLE_PRESETS = [
  { value: 'fanqie', label: '番茄爽文',
    desc: '强冲突开场 · 满足点密集 · 悬念钩子 · 网文节奏' },
  { value: 'zhihu', label: '知乎短篇',
    desc: '第一人称 · 「」对话 · 冷峻短句 · 强情绪反转' },
  { value: 'literary', label: '通用文学',
    desc: '语言准确 · 人物真实 · 张弛有度' },
];
const STEPS = ['生成总纲', '生成人物与世界观', '规划长线伏笔',
  '生成分卷大纲与第一卷细纲', '章节落位'];

export default function NovelGenesis({ uid, title, onTitleSave, onDone, onSkip,
                                      backLabel = '跳过，手动搭建' }) {
  const { message } = AntApp.useApp();
  const [premise, setPremise] = useState('');
  const [lengthType, setLengthType] = useState('medium');
  const [style, setStyle] = useState('fanqie');
  const [gen, setGen] = useState(null);       // gen-status 全量（含 live/messages）
  const [chatOpen, setChatOpen] = useState(false);
  const pollRef = useRef(null);
  useEffect(() => () => clearInterval(pollRef.current), []);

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
      <div className={`nwg-head${phase !== 'form' ? ' nwg-head-run' : ''}`}>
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
                ? `《${title || '未命名'}》· ${STYLE_PRESETS.find((x) => x.value === style)?.label} · ${LENGTH_PRESETS.find((x) => x.value === lengthType)?.label}`
                : phase === 'done'
                  ? '设定、大纲与章节已就位，正在进入工作台…'
                  : '可以重试，或跳过后手动搭建。'}
          </div>
        </div>
      </div>

      {phase === 'form' ? (
        <>
          <div className="nwg-row">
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
          <div className="nwg-row">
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
          <Input.TextArea
            rows={7} maxLength={2000} value={premise}
            placeholder={'例：灵气复苏第三年，S市大二学生林默在地铁塌陷现场被一枚饕餮纹印章寄生，获得吞噬万物的能力——却不知体内寄宿着等待夺舍的凶兽残魂，而隐世古族已把他列为猎杀目标。'}
            onChange={(e) => setPremise(e.target.value)} />
          <div className="nwg-actions">
            <Button type="primary" size="large" icon={<FormOutlined />}
                    disabled={!premise.trim()} onClick={startGen}
                    className="nwg-go">
              AI 生成整本书框架
            </Button>
            <Button size="small" type="text" onClick={onSkip}>{backLabel}</Button>
          </div>
          <p className="nwg-hint">
            将依次完成：{STEPS.join(' → ')}。生成后可逐项修改，再逐章「写整章」。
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
