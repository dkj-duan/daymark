/**
 * 开发者离线工具台（#/devtools）：零网络依赖、纯本机即时运行。
 * 涵盖：编解码、JWT 离线解析、正则实验室、Cron 表达式解析器、哈希与生成器。
 */
import React, { useEffect, useState } from 'react';
import {
  ClockCircleOutlined, CodeOutlined, FieldStringOutlined,
  KeyOutlined, SafetyCertificateOutlined, SwapOutlined,
} from '@ant-design/icons';
import PageHead from '../components/PageHead.jsx';
import SegTabs from '../components/SegTabs.jsx';
import CodecPanel from '../features/devtools/CodecPanel.jsx';
import JwtPanel from '../features/devtools/JwtPanel.jsx';
import RegexPanel from '../features/devtools/RegexPanel.jsx';
import CronPanel from '../features/devtools/CronPanel.jsx';
import HashGenPanel from '../features/devtools/HashGenPanel.jsx';
import '../styles/devtools.css';

const TOOL_TABS = [
  { value: 'codec', label: '编解码', icon: <SwapOutlined /> },
  { value: 'jwt', label: 'JWT 解析', icon: <SafetyCertificateOutlined /> },
  { value: 'regex', label: '正则实验室', icon: <FieldStringOutlined /> },
  { value: 'cron', label: 'Cron 表达式', icon: <ClockCircleOutlined /> },
  { value: 'hash', label: '哈希与生成', icon: <KeyOutlined /> },
];

const VALID_KEYS = new Set(TOOL_TABS.map((t) => t.value));

export default function DevToolsPage({ initialTool = null, go }) {
  const [tool, setTool] = useState(() => (VALID_KEYS.has(initialTool) ? initialTool : 'codec'));

  useEffect(() => {
    if (initialTool && VALID_KEYS.has(initialTool)) {
      setTool(initialTool);
    }
  }, [initialTool]);

  const handleTabChange = (next) => {
    if (!VALID_KEYS.has(next)) return;
    setTool(next);
    try {
      const qi = location.hash.indexOf('?');
      const sp = new URLSearchParams(qi >= 0 ? location.hash.slice(qi + 1) : '');
      sp.set('tool', next);
      history.replaceState(null, '', `#/devtools?${sp.toString()}`);
    } catch {
      /* ignore */
    }
  };

  return (
    <div className="page page-tool devtools-page">
      <PageHead
        icon={<CodeOutlined />}
        title="开发者离线工具台"
        sub="编解码、JWT 解析、正则高亮、Cron 翻译、哈希与密钥 / 色值转换 — 全程纯本地运行，零联网泄密风险"
        tools={
          <SegTabs
            value={tool}
            onChange={handleTabChange}
            items={TOOL_TABS}
          />
        }
      />

      <div className="dt-stage" key={tool}>
        {tool === 'codec' && <CodecPanel />}
        {tool === 'jwt' && <JwtPanel />}
        {tool === 'regex' && <RegexPanel />}
        {tool === 'cron' && <CronPanel go={go} />}
        {tool === 'hash' && <HashGenPanel />}
      </div>
    </div>
  );
}
