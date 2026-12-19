import React, { useEffect, useMemo, useRef, useState } from 'react';
import { App as AntApp, Button, Input, Slider } from 'antd';
import {
  AimOutlined, ClearOutlined, HistoryOutlined, MutedOutlined, SoundOutlined, SwapOutlined,
  SettingOutlined, RedoOutlined,
} from '@ant-design/icons';
import PageHead from '../components/PageHead.jsx';
import SegTabs from '../components/SegTabs.jsx';
import CoinStage, { FaceMark } from '../features/decision/CoinStage.jsx';
import DiceStage from '../features/decision/DiceStage.jsx';
import WheelStage from '../features/decision/WheelStage.jsx';
import { shuffled } from '../features/decision/roll.js';
import useSound from '../features/decision/useSound.js';
import '../styles/decision.css';

const modes = {
  coin: { label: '抛硬币', action: '抛一次', busy: '抛掷中', setting: '硬币两面', Stage: CoinStage },
  dice: { label: '掷骰子', action: '掷一次', busy: '投掷中', setting: '骰子数量', Stage: DiceStage },
  wheel: { label: '转盘', action: '转一次', busy: '旋转中', setting: '转盘选项', Stage: WheelStage },
};

function ModeIcon({ value }) {
  return (
    <svg width="17" height="17" viewBox="0 0 20 20" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden>
      {value === 'dice' ? <>
        <rect x="2" y="2" width="16" height="16" rx="4" />
        {[6,10,14].map(x => <circle key={x} cx={x} cy={20-x} r=".6" />)}
      </> : <>
        <circle cx="10" cy="10" r="8" />
        {value === 'coin' ? <circle cx="10" cy="10" r="5" /> :
          <path d="M10 2v16M2 10h16M4.3 4.3l11.4 11.4M15.7 4.3 4.3 15.7" />}
      </>}
    </svg>
  );
}

const TABS = Object.entries(modes).map(([value, { label }]) =>
  ({ value, label, icon: <ModeIcon value={value} /> }));

const COIN_PRESETS = [
  ['正面', '反面'], ['去', '不去'], ['吃面', '吃饭'], ['现在', '明天'],
];
const WHEEL_PRESETS = {
  吃什么: ['火锅', '日料', '麻辣烫', '汉堡', '面', '随便'],
  做不做: ['立刻做', '先放放', '交给别人', '明天再说', '不做了'],
  周末: ['宅着', '爬山', '看展', '逛街', '周边自驾', '约饭'],
};
const WHEEL_MAX = 16;

/** 结果副标题：默认两面文案就叫正/反面时不再重复念一遍 */
function answerSub(r) {
  if (!r) return '';
  if (r.kind === 'coin') {
    const side = r.face === 1 ? '反面' : '正面';
    return r.label === side ? '' : side;
  }
  if (r.kind === 'dice') return r.values.length > 1 ? `${r.values.length} 颗 · ${r.values.join('、')}` : '单颗点数';
  if (r.kind === 'wheel') return `第 ${r.index + 1} 格 · 共 ${r.count} 项`;
  return '';
}

function read(key, fallback) {
  try { return localStorage.getItem('vigil_decision_' + key) ?? fallback; }
  catch { return fallback; }
}

function readList(key, fallback) {
  try {
    const items = JSON.parse(read(key, 'null'));
    if (Array.isArray(items) && items.every(s => typeof s === 'string')) return items;
  } catch { /* 旧版或损坏的缓存 */ }
  return fallback;
}

function useSaved(key, init) {
  const [value, setValue] = useState(init);
  useEffect(() => {
    try {
      localStorage.setItem('vigil_decision_' + key, Array.isArray(value) ? JSON.stringify(value) : String(value));
    } catch { /* 隐私模式下保留本次会话 */ }
  }, [key, value]);
  return [value, setValue];
}

const blank = () => ({ turns: 0, heads: 0, sum: 0, recent: [], hits: new Map() });
const reset = () => ({ coin: blank(), dice: blank(), wheel: blank() });

function addTurn(stats, result) {
  const next = { ...stats, turns: stats.turns + 1, recent: [result, ...stats.recent].slice(0, 6) };
  if (result.kind === 'coin' && !result.face) next.heads++;
  if (result.kind === 'dice') next.sum += Number(result.label);
  if (result.kind === 'wheel') {
    next.hits = new Map(stats.hits);
    next.hits.set(result.label, (next.hits.get(result.label) || 0) + 1);
  }
  return next;
}

function History({ stats, tool, onClear, busy }) {
  const { turns, heads, sum, recent, hits } = stats;
  const favorite = [...hits].sort((a,b) => b[1]-a[1])[0]?.[0];
  return (
    <section className="dc-history">
      <div className="dc-section-title">
        <HistoryOutlined /> 本轮记录 <span className="dc-counter">{turns}</span>
        <Button size="small" type="text" disabled={!turns || busy} icon={<ClearOutlined />} onClick={onClear}>清零</Button>
      </div>
      {tool === 'coin' ? <>
        <div className="dc-split"><span>正面 <b>{heads}</b></span><span>反面 <b>{turns-heads}</b></span></div>
        <div className="dc-distribution"><i style={{ width: turns ? `${100*heads/turns}%` : '0%' }} /></div>
      </> : <div className="dc-split">
        {tool === 'dice' ? <>
          <span>累计 <b>{sum}</b> 点</span><span>平均 <b>{turns ? (sum/turns).toFixed(1) : '—'}</b> 点</span>
        </> : <><span>最常选中</span><b title={favorite}>{favorite || '—'}</b></>}
      </div>}
      <div className="dc-trail">
        {recent.length ? recent.map((r,i) => (
          <span key={turns-i} title={[r.label, answerSub(r)].filter(Boolean).join(' · ')}>
            {tool === 'coin' && <FaceMark back={!!r.face} />}{r.label}
          </span>
        )) : <small>还没有记录，试一次吧</small>}
      </div>
    </section>
  );
}

export default function DecisionPage({ initialTool }) {
  const { message } = AntApp.useApp();
  const [tool, changeTool] = useSaved('tab', () => {
    const key = Object.hasOwn(modes, initialTool) ? initialTool : read('tab');
    return Object.hasOwn(modes, key) ? key : 'coin';
  });
  const [sound, setSound] = useSaved('sound', () => Number(read('sound', 0)) === 1 ? 1 : 0);
  const [volume, setVolume] = useSaved('volume', () => Math.min(100, Math.max(1, +read('volume') || 46)));
  const play = useSound(sound ? volume/100 : 0);
  const [faces, setFaces] = useSaved('coin', () => {
    const saved = readList('coin', []);
    return saved.length === 2 ? saved : COIN_PRESETS[0];
  });
  const [count, setCount] = useSaved('dice', () => Math.min(6, Math.max(1, Math.round(+read('dice') || 1))));
  const [draft, setDraft] = useSaved('wheel', () => readList('wheel', WHEEL_PRESETS.吃什么));
  const items = useMemo(() => draft.map(s => s.trim()).filter(Boolean), [draft]);
  const [sessions, setSessions] = useState(reset);
  const [busy, setBusy] = useState(false);
  const [result, setResult] = useState(null);
  const trigger = useRef(null);
  useEffect(() => {
    if (Object.hasOwn(modes, initialTool)) {
      changeTool(initialTool);
      setBusy(false);
      setResult(null);
    }
  }, [initialTool, changeTool]);

  const { action, busy: pending, setting, Stage } = modes[tool];
  const valid = tool !== 'wheel' || (items.length >= 2 && items.length <= WHEEL_MAX);
  const model = useRef(null);
  const tilt = (e) => {
    if (busy || tool === 'wheel' || e.pointerType !== 'mouse') return;
    const rect = e.currentTarget.getBoundingClientRect();
    const x = (e.clientX - rect.left) / rect.width - .5;
    const y = (e.clientY - rect.top) / rect.height - .5;
    model.current.style.setProperty('--pitch', `${-y*13}deg`);
    model.current.style.setProperty('--yaw', `${x*17}deg`);
  };
  const neutral = () => {
    model.current.style.removeProperty('--pitch');
    model.current.style.removeProperty('--yaw');
  };
  const start = () => { neutral(); setBusy(true); setResult(null); };
  const finish = (r) => {
    setResult(r);
    setBusy(false);
    setSessions(all => ({ ...all, [tool]: addTurn(all[tool], r) }));
  };
  const clear = () => {
    setSessions(all => ({ ...all, [tool]: blank() }));
    setResult(null);
    message.success('本轮记录已清零');
  };
  const edit = (setter, value) => { setResult(null); setter(value); };

  useEffect(() => {
    const press = (event) => {
      if (event.code !== 'Space' || event.altKey || event.ctrlKey || event.metaKey
        || event.defaultPrevented || event.target.closest?.('input, textarea, [contenteditable="true"], [role="slider"]')) return;
      if (event.target.closest?.('button:not(.dc-go):not(.dc-object)') && event.target.matches(':focus-visible')) return;
      event.preventDefault();
      if (valid && !busy && !event.repeat) trigger.current?.();
    };
    window.addEventListener('keydown', press);
    return () => window.removeEventListener('keydown', press);
  }, [valid, busy]);

  const faceLabels = faces.map((v,i) => v.trim() || COIN_PRESETS[0][i]);
  const hint = tool === 'coin' ? '点击硬币或按空格键抛出'
    : tool === 'dice' ? '点击骰子或按空格键掷出'
      : !valid ? '请填写 2 至 16 个选项' : '点击转盘或按空格键旋转';

  return (
    <div className="page decision-screen">
      <PageHead icon={<AimOutlined />} title="决策器" acts={
        <div className="dc-audio">
          <Button type="text" aria-pressed={!!sound} icon={sound ? <SoundOutlined /> : <MutedOutlined />}
            onClick={() => {
              setSound(sound ? 0 : 1);
              if (!sound) play('chime', .7, 1, 0, true);
            }}>{sound ? '音效开' : '音效关'}</Button>
          {!!sound && <Slider min={1} max={100} value={volume} onChange={setVolume}
            ariaLabelForHandle="音效音量" onChangeComplete={() => play('chime', .65)} />}
        </div>
      } />
      <div className="dc-layout" onMouseDown={e => {
        // 鼠标选好参数后，空格直接运行。键盘 Tab 导航仍然可以操作每个按钮。
        if (e.target.closest('.dc-presets button, .seg-tab')) {
          e.preventDefault();
          if (document.activeElement?.matches('input, textarea')) document.activeElement.blur();
        }
      }}>
        <section className="dc-stage" aria-label={modes[tool].label}>
          <SegTabs items={TABS.map(t => ({ ...t, disabled: busy }))} ariaLabel="决策方式"
            value={tool} onChange={v => { if (tool !== v) edit(changeTool, v); }} />
          <button type="button" className={`dc-object dc-object-${tool}`} disabled={busy || !valid}
            onPointerMove={tilt} onPointerLeave={neutral} aria-label={modes[tool].label} onClick={() => trigger.current?.()}>
            <div className="dc-orbit" aria-hidden><i /><i /><i /><i /></div>
            <div ref={model} key={tool} className="dc-model">
              <Stage key={tool === 'wheel' ? JSON.stringify(items.slice(0, WHEEL_MAX)) : tool} trigger={trigger}
                onStart={start} onResult={finish} play={play} faces={faceLabels} count={count} items={valid ? items : []} winner={result?.index} />
            </div>
          </button>
          <div className="dc-answer" aria-live="polite" aria-atomic="true">
            {result ? <div className="dc-reveal">
              <b title={result.label}>{result.label}</b>
              {answerSub(result) && <span>{answerSub(result)}</span>}
            </div> : <span>{busy ? pending + '…' : hint}</span>}
          </div>
          <button type="button" className="dc-go" aria-keyshortcuts="Space" disabled={busy || !valid} onClick={() => trigger.current?.()}>
            {result ? <RedoOutlined /> : <ModeIcon value={tool} />}
            {busy ? pending : result ? '再' + action : action}
            <kbd>Space</kbd>
          </button>
        </section>
        <aside className="dc-settings">
          <section>
            <div className="dc-section-title"><SettingOutlined />{setting}</div>
            {tool === 'coin' && <>
              {faces.map((face, i) => (
                <label className="dc-option" key={i}>
                  <span><FaceMark back={!!i} /></span>{COIN_PRESETS[0][i]}
                  <Input value={face} readOnly={busy} maxLength={8} placeholder={COIN_PRESETS[0][i]}
                    onChange={e => edit(setFaces, faces.map((v,j) => i===j ? e.target.value : v))} />
                </label>
              ))}
              <div className="dc-caption">快捷选择</div>
              <div className="dc-presets">
                {COIN_PRESETS.map(pair => <button key={pair.join()} type="button" disabled={busy}
                  aria-pressed={pair.every((s,i) => s===faces[i])} onClick={() => edit(setFaces, pair)}>
                  {pair.join(' / ')}
                </button>)}
              </div>
            </>}
            {tool === 'dice' && <>
              <div className="dc-presets dc-count">
                {[1,2,3,4,5,6].map(n => <button type="button" key={n} aria-pressed={count===n}
                  disabled={busy} onClick={() => edit(setCount, n)}>{n} 颗</button>)}
              </div>
              <div className="dc-caption">每颗骰子取顶面点数，多颗自动求和。</div>
            </>}
            {tool === 'wheel' && <>
              <div className="dc-presets dc-count">
                {Object.entries(WHEEL_PRESETS).map(([name,list]) => <button key={name} type="button" disabled={busy}
                  aria-pressed={draft.join('\n') === list.join('\n')} onClick={() => edit(setDraft, list)}>
                  {name}
                </button>)}
              </div>
              <Input.TextArea value={draft.join('\n')} rows={6} aria-label="转盘选项" readOnly={busy}
                onChange={e => edit(setDraft, e.target.value.split('\n'))} placeholder="每行输入一个选项" />
              <div className="dc-editor-foot">
                <span>每行一项 · {items.length} / {WHEEL_MAX}</span>
                <Button type="text" size="small" icon={<SwapOutlined />} disabled={busy || !valid}
                  onClick={() => edit(setDraft, shuffled(items))}>打乱</Button>
              </div>
            </>}
          </section>
          <History stats={sessions[tool]} tool={tool} busy={busy} onClear={clear} />
        </aside>
      </div>
    </div>
  );
}
