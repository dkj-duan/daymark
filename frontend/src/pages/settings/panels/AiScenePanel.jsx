import React, { useEffect, useRef, useState } from 'react';
import { Button, Input, InputNumber, Select } from 'antd';
import {
  ApiOutlined, FileTextOutlined, GithubOutlined, ReadOutlined, ThunderboltOutlined,
} from '@ant-design/icons';
import { api } from '../../../lib/api.js';
import { FieldSwitch, GroupHead, PanelHead, SettingRow, SettingRows } from '../fields.jsx';

/** 思考模式三级值：auto = 跟随上一层，on/off = 强制开/关。 */
const THINKING_OPTIONS = [
  { value: 'auto', label: '自动（跟随连接）' },
  { value: 'on', label: '强制开启' },
  { value: 'off', label: '强制关闭' },
];

/** 连接下拉：空 = 默认连接；已配 Key 的连接排前面标注。 */
function ConnectionSelect({ value, onChange, connections, placeholder }) {
  return (
    <Select
      allowClear
      value={value || undefined}
      placeholder={placeholder || '留空则用默认连接'}
      options={(connections || []).map((c) => ({
        value: c.id,
        label: `${c.name || c.provider}${c.model ? ` · ${c.model}` : ''}${c.has_key || (c.api_key || '').trim() ? '' : '（未配 Key）'}`,
      }))}
      onChange={(v) => onChange(v || '')}
    />
  );
}

/** 场景通用行：连接 / 模型覆盖 / 思考开关（可选）/ 人设追加 / 温度 / 输出上限。 */
function SceneRows({
  scene, setScene, connections, tempHint, tokensHint, personaHint, personaPlaceholder,
  onThinking, thinkingLabel = '思考开关', thinkingHint, screenKb = false,
}) {
  return (
    <SettingRows>
      <SettingRow label="使用连接" hint="留空 = 用「AI 设置」里的默认连接">
        <ConnectionSelect value={scene.connection_id} connections={connections}
                          onChange={(v) => setScene({ connection_id: v })} />
      </SettingRow>
      <SettingRow label="模型名" hint="留空 = 用连接自带的默认模型">
        <Input allowClear placeholder="留空则跟随连接模型"
               value={scene.model ?? ''}
               onChange={(e) => setScene({ model: e.target.value })} />
      </SettingRow>
      {onThinking && (
        <SettingRow label={thinkingLabel} hint={thinkingHint}>
          <Select
            value={scene.thinking || 'auto'}
            options={THINKING_OPTIONS}
            onChange={(v) => onThinking(v)} />
        </SettingRow>
      )}
      <SettingRow label="人设追加" hint={personaHint}>
        <Input.TextArea
          rows={2}
          className="tpl-textarea w-full"
          maxLength={4000}
          value={scene.system_extra ?? ''}
          onChange={(e) => setScene({ system_extra: e.target.value })}
          placeholder={personaPlaceholder}
        />
      </SettingRow>
      <SettingRow label="温度" hint={tempHint}>
        <InputNumber min={-1} max={1.5} step={0.1}
                     value={scene.temperature ?? -1}
                     onChange={(v) => setScene({ temperature: v ?? -1 })} />
      </SettingRow>
      <SettingRow label="输出上限" hint={tokensHint}>
        <InputNumber min={256} step={256}
                     value={scene.max_tokens ?? 4000}
                     onChange={(v) => setScene({ max_tokens: v ?? 4000 })} />
      </SettingRow>
      {screenKb && (
        <SettingRow label="屏幕上下文"
          hint="「附终端输出」带多少 KB 终端尾部给 AI（4~256）；一轮跑很多命令就调大">
          <InputNumber min={4} max={256} step={4}
                       value={scene.screen_kb ?? 32}
                       onChange={(v) => setScene({ screen_kb: v ?? 32 })} />
        </SettingRow>
      )}
    </SettingRows>
  );
}

/** SSH AI：SSH 终端里的运维问答。 */
export function SshAiPanel({ scene, setScene, connections }) {
  return (
    <div className="set-panel card ai-panel">
      <PanelHead
        icon={<ApiOutlined />}
        color="ico-blue"
        title="SSH AI 助手"
        desc="SSH 终端里的运维问答 · 人设追加与调用参数（模型连接在「AI 设置」）"
      />
      <SceneRows
        scene={scene} setScene={setScene} connections={connections}
        personaHint="追加在内置运维专家人设之后；留空只用内置"
        personaPlaceholder="例如 生产环境全是 Ubuntu 22.04；不得建议直接改 /etc/hosts"
        tempHint="-1 = 跟随内置值（0.4）；0 更稳定，越高越发散"
        tokensHint="跟随全局 Max Tokens；填更高则以更高者为准"
        screenKb
      />
    </div>
  );
}

/** 笔记 AI：笔记编辑器里的写作助手。 */
export function NotesAiPanel({ scene, setScene, connections }) {
  return (
    <div className="set-panel card ai-panel">
      <PanelHead
        icon={<ReadOutlined />}
        color="ico-green"
        title="笔记 AI 助手"
        desc="笔记编辑器里的写作助手：续写 / 总结 / 改写等"
      />
      <SceneRows
        scene={scene} setScene={setScene} connections={connections}
        personaHint="追加在内置写作助手人设之后；留空只用内置"
        personaPlaceholder="例如 语气轻松些，多用列表；技术名词保留英文"
        tempHint="-1 = 跟随各动作内置值（续写 0.6、翻译 0.2 等）"
        tokensHint="跟随全局 Max Tokens；填更高则以更高者为准"
      />
    </div>
  );
}

/** GitHub 热榜 AI：热门项目榜单的中文总结 + 抓取提额 Token（一键授权 / 手填）。 */
export function GithubAiPanel({
  scene, setScene, connections, hasToken, token, onTokenChange, onTokenClear,
  onAuthorized,
}) {
  // 设备授权会话只活在本组件：{user_code, verification_uri, device_code, interval, deadline}
  const [auth, setAuth] = useState(null);
  const [authMsg, setAuthMsg] = useState('');
  const [authBusy, setAuthBusy] = useState(false);
  const timerRef = useRef(0);
  useEffect(() => () => clearTimeout(timerRef.current), []);

  const stopAuth = (msg) => {
    clearTimeout(timerRef.current);
    setAuth(null);
    setAuthBusy(false);
    if (msg) setAuthMsg(msg);
  };

  const pollAuth = async (s) => {
    if (Date.now() > s.deadline) { stopAuth('授权码已过期，请重新申请'); return; }
    try {
      const d = await api('POST', '/api/trending/github/device-token',
                          { device_code: s.device_code });
      if (d.status === 'ok') {
        stopAuth(d.rate_limit
          ? `授权成功，Token 已保存（配额 ${d.rate_limit} 次/时）`
          : '授权成功，Token 已保存');
        onAuthorized?.();
        return;
      }
      if (d.status === 'error') { stopAuth(d.detail || '授权失败，请重试'); return; }
    } catch { /* 网络抖动不打断轮询，过期会自然收束 */ }
    timerRef.current = setTimeout(() => pollAuth(s), (s.interval + 1) * 1000);
  };

  const startAuth = async () => {
    clearTimeout(timerRef.current);
    setAuthBusy(true);
    setAuthMsg('正在向 GitHub 申请授权码…');
    try {
      const d = await api('POST', '/api/trending/github/device-code', {});
      const s = {
        ...d,
        interval: d.interval || 5,
        deadline: Date.now() + (d.expires_in || 900) * 1000,
      };
      setAuth(s);
      setAuthMsg('在浏览器打开授权页并输入上面的码，确认后会自动保存…');
      timerRef.current = setTimeout(() => pollAuth(s), s.interval * 1000);
    } catch (e) {
      setAuthBusy(false);
      setAuthMsg(e.message || '申请授权码失败');
    }
  };

  return (
    <div className="set-panel card ai-panel">
      <PanelHead
        icon={<GithubOutlined />}
        color="ico-blue"
        title="GitHub 热榜 AI"
        desc="热门项目榜单的中文总结（模型连接在「AI 设置」；未配置时只显示榜单）"
      />
      <SceneRows
        scene={scene} setScene={setScene} connections={connections}
        personaHint="追加在内置技术编辑人设之后；留空只用内置"
        personaPlaceholder="例如 偏关注 AI Agent 与本地推理方向；面向中文开发者，术语保留英文"
        tempHint="-1 = 跟随内置值（0.6）；越低越收敛"
        tokensHint="跟随全局 Max Tokens；填更高则以更高者为准"
      />
      <SettingRows>
        <SettingRow
          label="一键授权"
          hint="走 GitHub 官方设备授权，只申请公开读权限；成功后自动保存，无需手动建 Token"
        >
          <div className="llm-inline">
            <Button
              type={auth ? 'default' : 'primary'}
              danger={!!auth}
              loading={authBusy && !auth}
              onClick={() => (auth ? stopAuth('已取消授权') : startAuth())}
            >
              {auth ? '取消' : '开始授权'}
            </Button>
            {auth && (
              <span>
                码 <b>{auth.user_code}</b>
                {' · '}
                <a href={auth.verification_uri} target="_blank" rel="noreferrer">
                  打开授权页
                </a>
              </span>
            )}
          </div>
          {authMsg && <div className="sf-note">{authMsg}</div>}
        </SettingRow>
        <SettingRow
          label="抓取提额"
          hint={hasToken
            ? '已保存，留空不修改；「清除」删除已存 Token'
            : '也可以手动粘贴 Token（github.com/settings/tokens 生成，无需勾选权限）'}
        >
          <div className="llm-inline">
            <Input.Password
              className="llm-inline-main"
              placeholder={hasToken ? '留空则保持已存 Token' : 'ghp_…（可选，一键授权成功后无需填写）'}
              value={token ?? ''}
              onChange={(e) => onTokenChange?.(e.target.value)}
            />
            {hasToken && (
              <Button size="small" danger onClick={() => onTokenClear?.()}>
                清除
              </Button>
            )}
          </div>
        </SettingRow>
      </SettingRows>
    </div>
  );
}

/** 自动化 AI：一句话编排节点图 + 生成节点的产出参数。 */
export function AutoAiPanel({ scene, setScene, connections }) {
  return (
    <div className="set-panel card ai-panel">
      <PanelHead
        icon={<ThunderboltOutlined />}
        color="ico-purple"
        title="自动化 AI"
        desc="自动化任务：AI 编排节点图与生成节点产出（模型连接在「AI 设置」）"
      />
      <SceneRows
        scene={scene} setScene={setScene} connections={connections}
        personaHint="追加在内置编排器/生成节点人设之后；留空只用内置"
        personaPlaceholder="例如 汇总只看 vigil 项目的提交；周报语气正式、分三节"
        tempHint="-1 = 跟随内置值（编排 0.2、生成 0.4）；越低越稳定"
        tokensHint="跟随全局 Max Tokens；填更高则以更高者为准（节点自身输出上限仍生效）"
      />
    </div>
  );
}

/** 小说 AI：写手/评审分连接分模型 + 智能体开关。 */
export function NovelAiPanel({ scene, setScene, connections }) {
  return (
    <div className="set-panel card ai-panel">
      <PanelHead
        icon={<FileTextOutlined />}
        color="ico-purple"
        title="小说 AI 助手"
        desc="长篇小说工作台：整章生成 / 存档 / 一致性审查"
      />
      <SceneRows
        scene={scene} setScene={setScene} connections={connections}
        personaHint="追加在内置小说家人设之后；留空只用内置"
        personaPlaceholder="例如 文风偏严肃文学，少用网文套路；每章 4000 字左右"
        tempHint="-1 = 跟随各动作内置值（正文 0.65、审查 0.2 等）"
        tokensHint="跟随全局 Max Tokens；整章生成建议 ≥8000，填更高以更高者为准"
        onThinking={(v) => setScene({ thinking: v })}
        thinkingLabel="写手思考"
        thinkingHint="写正文/规划用；自动＝跟随所选连接的思考模式。「强制关闭」发 thinking.type=disabled 提速省额度"
      />

      <GroupHead title="评审（自检）" desc="写手→评审→定向修稿；评审走异源连接可避免自评盲区" />
      <SettingRows>
        <SettingRow label="评审连接" hint="留空 = 同写手连接">
          <ConnectionSelect value={scene.review_connection_id} connections={connections}
                            placeholder="留空则用写手连接"
                            onChange={(v) => setScene({ review_connection_id: v })} />
        </SettingRow>
        <SettingRow label="评审模型" hint="留空 = 用评审连接的默认模型；填异源模型可避免自评盲区">
          <Input allowClear placeholder="留空则跟随评审连接模型"
                 value={scene.review_model ?? ''}
                 onChange={(e) => setScene({ review_model: e.target.value })} />
        </SettingRow>
        <SettingRow
          label="评审思考"
          hint="自检/评审用；自动＝跟随评审连接的思考模式。写手与评审可各要各的（如写稿开思考求质量、评审关思考提速）"
        >
          <Select
            value={scene.review_thinking || 'auto'}
            options={THINKING_OPTIONS}
            onChange={(v) => setScene({ review_thinking: v })} />
        </SettingRow>
        <SettingRow label="评审轮次" hint="写手→评审→定向修稿的上限（含首轮评审），用尽放行">
          <InputNumber min={1} max={10}
                       value={scene.loop_rounds ?? 3}
                       onChange={(v) => setScene({ loop_rounds: v ?? 3 })} />
        </SettingRow>
        <SettingRow label="评审附加要求" hint="追加在评审提示之后；不改代码即可调评审严格度">
          <Input.TextArea
            rows={2}
            className="tpl-textarea w-full"
            maxLength={4000}
            value={scene.review_extra ?? ''}
            onChange={(e) => setScene({ review_extra: e.target.value })}
            placeholder="例如 字数不足 80% 一律报缺口；对话比例低于 30% 报节奏问题"
          />
        </SettingRow>
        <SettingRow label="过检自动润色" hint="评审通过后整章去 AI 味润色（每章约 +1 次调用）">
          <FieldSwitch checked={scene.auto_polish !== false}
                       onChange={(v) => setScene({ auto_polish: v })} />
        </SettingRow>
        <SettingRow label="工具调用" hint="写作/评审时按需查人物卡·伏笔账本·全文检索（推荐开启）">
          <FieldSwitch checked={scene.tools_enabled !== false}
                       onChange={(v) => setScene({ tools_enabled: v })} />
        </SettingRow>
        {/* 智能体调用上限：0 一律表示「用内置值」，默认行为与没有这些设置时一致 */}
        <SettingRow label="工具调用次数"
                    hint="一回合最多调几次工具（查卡/改正文都算）；0 = 用内置（规划 6 / 写手 8 / 评审 12 / 会话 12）">
          <InputNumber min={0} max={60}
                       value={scene.tool_calls ?? 0}
                       onChange={(v) => setScene({ tool_calls: v ?? 0 })} />
        </SettingRow>
        <SettingRow label="工具轮次上限"
                    hint="模型→工具→模型 最多往复几轮；0 = 用内置（写整章 6、聊天会话 10）">
          <InputNumber min={0} max={40}
                       value={scene.tool_turns ?? 0}
                       onChange={(v) => setScene({ tool_turns: v ?? 0 })} />
        </SettingRow>
        <SettingRow label="生成类动作"
                    hint="一回合最多起几个大活（写章 / 生成总纲 / 规划伏笔…）；0 = 用内置 6">
          <InputNumber min={0} max={40}
                       value={scene.max_actions ?? 0}
                       onChange={(v) => setScene({ max_actions: v ?? 0 })} />
        </SettingRow>
        <SettingRow label="小改动动作"
                    hint="一回合最多改几处正文（本地字符串操作，不额外花钱）；0 = 用内置 20">
          <InputNumber min={0} max={200}
                       value={scene.max_cheap_actions ?? 0}
                       onChange={(v) => setScene({ max_cheap_actions: v ?? 0 })} />
        </SettingRow>
        <SettingRow label="每回合阶段数"
                    hint="搭骨架（总纲→设定→伏笔→卷纲细纲）一回合最多推进几个阶段；0 = 内置 1（做完一个停下来给你过目），填 4 = 一次搭完">
          <InputNumber min={0} max={8}
                       value={scene.stage_per_turn ?? 0}
                       onChange={(v) => setScene({ stage_per_turn: v ?? 0 })} />
        </SettingRow>
      </SettingRows>
    </div>
  );
}
