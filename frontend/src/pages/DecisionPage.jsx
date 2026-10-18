/** 工具箱 · 决策器：抛硬币 / 掷骰子 / 转盘，三件「拿不定主意」的老物件。
 *
 *  版面：页头（签切换）→ 满幅台面（物件是唯一主角）→ 底部工作条（参数 + 统计）。
 *  为什么不再用右栏参数坞：坞只有 280px 宽，塞得下控件塞不下内容，屏幕右侧永远
 *  空一大片；底部一行反而让舞台吃满，也符合「调完就抛」的操作顺序（手往下走）。
 *  结果落在台面底部（不弹窗）：物件再大也压不到它——答案与提示共用同一行，
 *  没结果时显示操作提示，出结果就换成大字答案。
 *
 *  定位：纯前端玩具——不读写库、不接 AI、不产生可搜内容，所以只走「页面入口」
 *  那条注册链（启动器 + 命令面板 + 工具箱卡 + 关于页 + README），不接全局搜索。
 *  统计只在内存，切走页面即清零：为玩具建表不值。
 *  依赖方向：pages/DecisionPage.jsx → features/decision/*，不反向。
 */
import React, { useCallback, useEffect, useMemo, useState } from 'react';
import { App as AntApp, Button, Input, InputNumber, Popover, Tooltip } from 'antd';
import {
  AimOutlined, ClearOutlined, MutedOutlined, SoundOutlined, SwapOutlined,
} from '@ant-design/icons';
import PageHead from '../components/PageHead.jsx';
import SegTabs from '../components/SegTabs.jsx';
import CoinStage from '../features/decision/CoinStage.jsx';
import DiceStage from '../features/decision/DiceStage.jsx';
import WheelStage from '../features/decision/WheelStage.jsx';
import { shuffled } from '../features/decision/roll.js';
import useSound from '../features/decision/useSound.js';
import '../styles/decision.css';

const TABS = [
  { value: 'coin', label: '抛硬币' },
  { value: 'dice', label: '掷骰子' },
  { value: 'wheel', label: '转盘' },
];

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

function hintOf(tool, items) {
  if (tool === 'coin') return '点硬币抛出 · 空格也行';
  if (tool === 'dice') return '点骰子扔出 · 空格也行';
  return items.length < 2 ? '在下方填至少两项才能转' : '点中心「转」开始 · 空格也行';
}

const readJson = (key, fallback) => {
  try {
    const v = JSON.parse(localStorage.getItem(key) || 'null');
    return v == null ? fallback : v;
  } catch { return fallback; }
};
const writeJson = (key, value) => {
  try { localStorage.setItem(key, JSON.stringify(value)); } catch { /* 隐私模式下写不进，不影响玩 */ }
};

export default function DecisionPage({ initialTool }) {
  const { message } = AntApp.useApp();
  const [tool, setTool] = useState(() => {
    const saved = localStorage.getItem('vigil_decision_tab');
    if (TABS.some((t) => t.value === initialTool)) return initialTool;   // ?tool= 优先（深链）
    return TABS.some((t) => t.value === saved) ? saved : 'coin';
  });
  const [sound, setSound] = useState(() => localStorage.getItem('vigil_decision_sound') === '1');
  const play = useSound(sound);

  const [faces, setFaces] = useState(() => {
    const saved = readJson('vigil_decision_coin', null);
    return Array.isArray(saved) && saved.length === 2 ? saved : COIN_PRESETS[0];
  });
  const [diceCount, setDiceCount] = useState(() => {
    const n = Number(localStorage.getItem('vigil_decision_dice') || 1);
    return Number.isFinite(n) ? Math.max(1, Math.min(6, Math.round(n))) : 1;
  });
  const [wheelDraft, setWheelDraft] = useState(() => {
    const saved = readJson('vigil_decision_wheel', null);
    return Array.isArray(saved) && saved.length ? saved.join('\n') : WHEEL_PRESETS.吃什么.join('\n');
  });
  const [itemOpen, setItemOpen] = useState(false);

  // 转盘条目从草稿文本派生（草稿能容忍空行，边打字边转不误）
  const wheelItems = useMemo(
    () => wheelDraft.split('\n').map((s) => s.trim()).filter(Boolean).slice(0, WHEEL_MAX),
    [wheelDraft],
  );

  // 统计（内存）：硬币按面、骰子按次、转盘按文案
  const [coinStats, setCoinStats] = useState([0, 0]);
  const [diceStats, setDiceStats] = useState({ rolls: 0, pips: 0, recent: [] });
  const [wheelStats, setWheelStats] = useState({});
  const [result, setResult] = useState(null);

  useEffect(() => { localStorage.setItem('vigil_decision_tab', tool); setResult(null); }, [tool]);
  useEffect(() => { localStorage.setItem('vigil_decision_sound', sound ? '1' : '0'); }, [sound]);
  useEffect(() => { writeJson('vigil_decision_coin', faces); }, [faces]);
  useEffect(() => { localStorage.setItem('vigil_decision_dice', String(diceCount)); }, [diceCount]);
  useEffect(() => { writeJson('vigil_decision_wheel', wheelItems); }, [wheelItems]);

  const onResult = useCallback((r) => {
    setResult(r);
    if (r.kind === 'coin') {
      setCoinStats((s) => { const n = s.slice(); n[r.face] += 1; return n; });
    } else if (r.kind === 'dice') {
      const sum = r.values.reduce((a, b) => a + b, 0);
      setDiceStats((s) => ({
        rolls: s.rolls + 1,
        pips: s.pips + sum,
        recent: [sum, ...s.recent].slice(0, 6),
      }));
    } else if (r.kind === 'wheel') {
      setWheelStats((s) => ({ ...s, [r.label]: (s[r.label] || 0) + 1 }));
    }
  }, []);

  const total = coinStats[0] + coinStats[1] + diceStats.rolls
    + Object.values(wheelStats).reduce((a, b) => a + b, 0);
  const wheelTotal = Object.values(wheelStats).reduce((a, b) => a + b, 0);

  const clearStats = () => {
    setCoinStats([0, 0]);
    setDiceStats({ rolls: 0, pips: 0, recent: [] });
    setWheelStats({});
    message.success('统计已清零');
  };

  let bar;
  if (tool === 'coin') {
    bar = (
      <>
        <div className="dc-field">
          <span>正面</span>
          {/* 允许清空（真实反馈）：默认值只在展示/抛掷时回落，别在输入时顶回去 */}
          <Input maxLength={8} value={faces[0]} className="dc-w-sm"
            onChange={(e) => setFaces([e.target.value, faces[1]])} />
        </div>
        <div className="dc-field">
          <span>反面</span>
          <Input maxLength={8} value={faces[1]} className="dc-w-sm"
            onChange={(e) => setFaces([faces[0], e.target.value])} />
        </div>
        <div className="dc-chips">
          {COIN_PRESETS.map((p) => (
            <Button key={p.join()} size="small"
              className={p[0] === faces[0] && p[1] === faces[1] ? 'on' : ''}
              onClick={() => setFaces(p)}>
              {p[0]} / {p[1]}
            </Button>
          ))}
        </div>
      </>
    );
  } else if (tool === 'dice') {
    bar = (
      <>
        <div className="dc-field">
          <span>颗数</span>
          <InputNumber min={1} max={6} value={diceCount}
            onChange={(v) => setDiceCount(v || 1)} className="dc-w-num" />
        </div>
        <span className="dc-bar-note">六面骰 · 多颗自动求和</span>
      </>
    );
  } else {
    bar = (
      <>
        <div className="dc-chips">
          {Object.entries(WHEEL_PRESETS).map(([name, list]) => (
            <Button key={name} size="small" onClick={() => setWheelDraft(list.join('\n'))}>{name}</Button>
          ))}
        </div>
        <Popover open={itemOpen} onOpenChange={setItemOpen} trigger="click" placement="topLeft"
          content={(
            <div className="dc-pop">
              <Input.TextArea value={wheelDraft} rows={8}
                onChange={(e) => setWheelDraft(e.target.value)}
                placeholder={'每行一项，例如：\n火锅\n日料\n麻辣烫'} />
              <div className="dc-pop-foot">
                <span>每行一项 · 最多 {WHEEL_MAX} 项</span>
                <Button size="small" onClick={() => { setWheelDraft(WHEEL_PRESETS.吃什么.join('\n')); setItemOpen(false); }}>
                  恢复默认
                </Button>
              </div>
            </div>
          )}>
          <Button size="small">编辑选项（{wheelItems.length}）</Button>
        </Popover>
        <Button size="small" icon={<SwapOutlined />} disabled={wheelItems.length < 2}
          onClick={() => setWheelDraft(shuffled(wheelItems).join('\n'))}>
          打乱
        </Button>
      </>
    );
  }

  const stats = tool === 'coin' ? (
    <>正面 <b>{coinStats[0]}</b> · 反面 <b>{coinStats[1]}</b></>
  ) : tool === 'dice' ? (
    <>已扔 <b>{diceStats.rolls}</b> 次 · 累计 <b>{diceStats.pips}</b> 点
      {diceStats.recent.length ? <> · 最近 {diceStats.recent.join('、')}</> : null}</>
  ) : (
    <>已转 <b>{wheelTotal}</b> 次{wheelTotal ? <> · 最常中 <b>{
      Object.entries(wheelStats).sort((a, b) => b[1] - a[1])[0][0]}</b></> : null}</>
  );

  return (
    <div className="page decision-screen">
      <PageHead
        icon={<AimOutlined />}
        title="决策器"
        sub="抛硬币 · 掷骰子 · 转盘 —— 拿不定主意就交给手感"
        acts={(
          <Tooltip title={sound ? '音效：开（现场合成，无音频文件）' : '音效：关'}>
            <Button type="text" className={sound ? 'on' : ''}
              icon={sound ? <SoundOutlined /> : <MutedOutlined />}
              onClick={() => { setSound((v) => !v); if (!sound) play('win'); }} />
          </Tooltip>
        )}
        stats={<span>这一轮已经替你决定了 <b>{total}</b> 件事</span>}
        tools={<SegTabs items={TABS} value={tool} onChange={setTool} ariaLabel="决策方式" />}
      />

      <div className="dc-stage">
        {tool === 'coin' && (
          <CoinStage
            faces={[(faces[0] || '').trim() || '正面', (faces[1] || '').trim() || '反面']}
            onResult={onResult}
            play={play}
          />
        )}
        {tool === 'dice' && <DiceStage count={diceCount} onResult={onResult} play={play} />}
        {tool === 'wheel' && <WheelStage items={wheelItems} onResult={onResult} play={play} />}
        {/* 结果就放在台面底部：物件再大也压不到它（6 颗骰子那版压过） */}
        <div className={`dc-answer${result ? ' show' : ''}`} aria-live="polite">
          {result ? (
            <>
              <b className="dc-answer-main">{result.label}</b>
              {answerSub(result) ? <span className="dc-answer-sub">{answerSub(result)}</span> : null}
            </>
          ) : <span className="dc-hint">{hintOf(tool, wheelItems)}</span>}
        </div>
      </div>

      <div className="dc-bar">
        <div className="dc-bar-main">{bar}</div>
        <div className="dc-bar-side">
          <span className="dc-bar-stats">{stats}</span>
          <Button size="small" type="text" danger icon={<ClearOutlined />}
            disabled={!total} onClick={clearStats}>清零</Button>
        </div>
      </div>

    </div>
  );
}
