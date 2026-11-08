import React, { useEffect, useRef, useState } from 'react';
import { Button, Input, InputNumber, Select, TimePicker } from 'antd';
import dayjs from 'dayjs';
import {
  ApiOutlined, FileTextOutlined, FolderOpenOutlined, GithubOutlined,
  ReadOutlined, ThunderboltOutlined, TranslationOutlined,
} from '@ant-design/icons';
import { api } from '../../../lib/api.js';
import { FieldSwitch, GroupHead, PanelHead, SettingRow, SettingRows } from '../fields.jsx';

/** 思考模式三级值：auto = 跟随上一层，on/off = 强制开/关。 */
const THINKING_OPTIONS = [
  { value: 'auto', label: '自动（跟随连接）' },
  { value: 'on', label: '强制开启' },
  { value: 'off', label: '强制关闭' },
];

/** 翻译目标语种：auto = 中英互译（原文是中文翻英文，否则翻中文）。 */
const TARGET_LANG_OPTIONS = [
  { value: 'auto', label: '自动（中英互译）' },
  { value: 'zh', label: '译成中文' },
  { value: 'en', label: '译成英文' },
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
  targetLang = false, translateThinking = false,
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
      {translateThinking && (
        <>
          <SettingRow label="思考模式" hint="默认关闭，减少翻译等待时间；开启后的效果取决于所选模型">
            <FieldSwitch checked={scene.thinking === 'on'}
                         onChange={(v) => setScene({ thinking: v ? 'on' : 'off' })} />
          </SettingRow>
          <SettingRow label="OCR AI 断句" hint="默认关闭；开启后识字结果发送至此处的 AI 连接，仅调整空格和换行，失败时保留本地结果">
            <FieldSwitch checked={scene.ocr_format === true}
                         onChange={(v) => setScene({ ocr_format: v })} />
          </SettingRow>
        </>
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
      {targetLang && (
        <SettingRow label="目标语种"
          hint="自动 = 中英互译：原文是中文翻英文，否则翻中文">
          <Select
            value={scene.target_lang || 'auto'}
            options={TARGET_LANG_OPTIONS}
            onChange={(v) => setScene({ target_lang: v })} />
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

/** 文件命名 AI：文件管理的「AI 批量起名」（只建议、确认后才改名）。 */
export function FilesAiPanel({ scene, setScene, connections }) {
  return (
    <div className="set-panel card ai-panel">
      <PanelHead
        icon={<FolderOpenOutlined />}
        color="ico-blue"
        title="文件命名 AI"
        desc="文件管理的「AI 批量起名」：按文件名与内容建议新名字，确认后才落盘"
      />
      <SceneRows
        scene={scene} setScene={setScene} connections={connections}
        personaHint="追加在内置命名助手人设之后；留空只用内置"
        personaPlaceholder="例如 按 项目_类型_日期 的格式命名；不要用英文缩写"
        tempHint="-1 = 跟随内置值（0.3）；命名建议稳定优先，不建议调高"
        tokensHint="一次最多 50 个文件的建议清单，2000 够用"
      />
    </div>
  );
}

/** 翻译 AI：截图识字结果的「翻译」按钮（vigil/translate.py 共用）。 */
export function TranslateAiPanel({ scene, setScene, connections }) {
  return (
    <div className="set-panel card ai-panel">
      <PanelHead
        icon={<TranslationOutlined />}
        color="ico-green"
        title="翻译 AI"
        desc="识别文字的 AI 翻译：截图识字结果窗与截图页的「翻译」按钮都走这里"
      />
      <SceneRows
        scene={scene} setScene={setScene} connections={connections}
        personaHint="追加在内置翻译引擎规则之后；留空只用内置"
        personaPlaceholder="例如 保留产品名不译；技术文档用书面语"
        tempHint="-1 = 跟随内置值（0.2）；翻译要稳定，不建议调高"
        tokensHint="跟随全局 Max Tokens；填更高则以更高者为准"
        translateThinking
        targetLang
      />
    </div>
  );
}

/** GitHub 热榜 AI：热门项目榜单的中文解读 + 抓取提额 Token（一键授权 / 手填）
 *  + 每日自动落榜（开关与时刻；增量/排名变化都靠这份连续历史，
 *    见 Scheduler._trending_daily_fetch 与 github.fetch_time）。 */
export function GithubAiPanel({
  scene, setScene, connections, hasToken, token, onTokenChange, onTokenClear,
  onAuthorized, autoFetch, setAutoFetch, fetchTime, setFetchTime,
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
        <SettingRow
          label="每日落榜"
          hint="到点自动抓一次各口径榜单存进本地库——星标增量、排名升降、连续在榜都靠这份连续历史；关掉就只有打开过页面的那天有数据。时刻过了还没抓到（应用没开、抓取失败），当天之后会自动补"
        >
          <FieldSwitch checked={autoFetch !== false}
                       onChange={(v) => setAutoFetch?.(v)} />
          <TimePicker
            className="w-time"
            allowClear={false}
            format="HH:mm"
            value={dayjs(fetchTime || '09:00', 'HH:mm')}
            onChange={(v) => v && setFetchTime?.(v.format('HH:mm'))}
          />
        </SettingRow>
      </SettingRows>
    </div>
  );
}

/** 自动化 AI：一句话编排节点图 + 生成节点的产出参数 + 超时与各道上限。 */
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
      {/* 超时与上限：0 一律表示「用引擎内置值」，默认行为与没有这些设置时完全一致 */}
      <GroupHead title="超时与上限" desc="填 0 = 用引擎内置值；只有填数字才生效" />
      <SettingRows>
        <SettingRow
          label="请求超时"
          hint="单次模型调用的读超时（秒），0 = 跟随全局 AI 设置。对话编排开深度思考一次实测要 2~3 分钟，全局 60 秒会在模型还在想的时候掐断连接"
        >
          <InputNumber min={0} max={600} step={30}
                       value={scene.timeout_sec ?? 0}
                       onChange={(v) => setScene({ timeout_sec: v ?? 0 })} />
        </SettingRow>
        <SettingRow
          label="编排轮次"
          hint="一次对话里「出图 → 试跑 → 修正 → 总结」允许往复几轮（内置 5）；它反复提交不通过或被催办占掉轮次时调大"
        >
          <InputNumber min={0} max={20}
                       value={scene.flow_turns ?? 0}
                       onChange={(v) => setScene({ flow_turns: v ?? 0 })} />
        </SettingRow>
        <SettingRow
          label="查证工具次数"
          hint="生成节点开「AI 查证」时，单节点最多调几次只读工具（内置 8）"
        >
          <InputNumber min={0} max={100}
                       value={scene.tool_calls ?? 0}
                       onChange={(v) => setScene({ tool_calls: v ?? 0 })} />
        </SettingRow>
        <SettingRow
          label="查证轮次"
          hint="「模型 → 工具 → 模型」最多往复几轮（内置 6）；超了就直接报错而不是无限烧额度"
        >
          <InputNumber min={0} max={30}
                       value={scene.tool_turns ?? 0}
                       onChange={(v) => setScene({ tool_turns: v ?? 0 })} />
        </SettingRow>
        <SettingRow
          label="自愈次数"
          hint="一次运行里，失败节点交给 AI 改参数重试的总预算（内置 3），防长链路反复烧钱"
        >
          <InputNumber min={0} max={10}
                       value={scene.max_repairs ?? 0}
                       onChange={(v) => setScene({ max_repairs: v ?? 0 })} />
        </SettingRow>
        <SettingRow
          label="节点上限"
          hint="保存流程 / AI 出图时一张图最多几个节点，留空或 0 = 内置 30，可填到 200；流程越长，编排与执行的提示词也越长"
        >
          <InputNumber min={0} max={200}
                       value={scene.max_nodes ?? 0}
                       onChange={(v) => setScene({ max_nodes: v ?? 0 })}
                       placeholder="30" />
          <span className="sf-unit">个</span>
        </SettingRow>
        <SettingRow
          label="连线上限"
          hint="同一张图最多几条连线，留空或 0 = 内置 60，可填到 400。这两道闸只管新图落库——调小之后已保存的长流程照常执行与改图"
        >
          <InputNumber min={0} max={400}
                       value={scene.max_edges ?? 0}
                       onChange={(v) => setScene({ max_edges: v ?? 0 })}
                       placeholder="60" />
          <span className="sf-unit">条</span>
        </SettingRow>
      </SettingRows>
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
