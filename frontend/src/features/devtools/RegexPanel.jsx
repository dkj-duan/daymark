import React, { useMemo, useState } from 'react';
import { App as AntApp, Button, Input, Tooltip } from 'antd';
import {
  ClearOutlined, CopyOutlined, SwapOutlined,
} from '@ant-design/icons';
import { REGEX_PRESETS, runRegexLab } from './devUtils.js';

const FLAG_META = [
  { key: 'g', name: 'g', tip: '全局匹配（查找所有命中）' },
  { key: 'i', name: 'i', tip: '忽略大小写' },
  { key: 'm', name: 'm', tip: '多行模式（^ / $ 匹配每行首尾）' },
  { key: 's', name: 's', tip: '点号匹配换行符 (dotAll)' },
  { key: 'u', name: 'u', tip: 'Unicode 模式' },
];

export default function RegexPanel() {
  const { message } = AntApp.useApp();
  const [pattern, setPattern] = useState(REGEX_PRESETS[1].pattern);
  const [flags, setFlags] = useState(REGEX_PRESETS[1].flags);
  const [text, setText] = useState(REGEX_PRESETS[1].sample);
  const [replaceExpr, setReplaceExpr] = useState('');
  const [showReplace, setShowReplace] = useState(false);

  const result = useMemo(
    () => runRegexLab(pattern, flags, text, showReplace ? replaceExpr : ''),
    [pattern, flags, text, showReplace, replaceExpr],
  );

  const toggleFlag = (f) => {
    setFlags((prev) => (prev.includes(f) ? prev.replace(f, '') : prev + f));
  };

  const applyPreset = (preset) => {
    setPattern(preset.pattern);
    setFlags(preset.flags);
    setText(preset.sample);
  };

  const copyAllMatches = () => {
    if (!result.matches.length) return;
    const out = result.matches.map((m) => m.full).join('\n');
    navigator.clipboard.writeText(out).then(
      () => message.success(`已复制全部 ${result.matches.length} 条匹配`),
      () => message.error('复制失败'),
    );
  };

  return (
    <div className="dt-panel">
      <div className="dt-regex-bar">
        <div className="dt-regex-input-wrap">
          <span className="dt-regex-slash">/</span>
          <input
            type="text"
            className="dt-regex-input"
            value={pattern}
            onChange={(e) => setPattern(e.target.value)}
            placeholder="输入正则表达式，例如 (\d{4})-(\d{2})-(\d{2})"
            spellCheck={false}
          />
          <span className="dt-regex-slash">/</span>
          <div className="dt-flag-group">
            {FLAG_META.map((f) => (
              <Tooltip key={f.key} title={f.tip}>
                <button
                  type="button"
                  className={`dt-flag-btn${flags.includes(f.key) ? ' is-active' : ''}`}
                  onClick={() => toggleFlag(f.key)}
                >
                  {f.name}
                </button>
              </Tooltip>
            ))}
          </div>
        </div>
        <div className="dt-regex-stat">
          {result.ok ? (
            <span className={`dt-match-badge${result.matches.length ? ' is-hit' : ''}`}>
              命中 {result.matches.length}{result.truncated ? '+' : ''} 处
            </span>
          ) : (
            <span className="dt-match-badge is-err">语法错误</span>
          )}
          <Button
            size="small"
            type={showReplace ? 'primary' : 'default'}
            ghost={showReplace}
            icon={<SwapOutlined />}
            onClick={() => setShowReplace((v) => !v)}
          >
            替换预览
          </Button>
          <Button size="small" icon={<ClearOutlined />} onClick={() => { setPattern(''); setText(''); setReplaceExpr(''); }}>
            清空
          </Button>
        </div>
      </div>

      <div className="dt-presets-row">
        <span className="dt-presets-label">常用预设：</span>
        {REGEX_PRESETS.map((p) => (
          <button
            key={p.id}
            type="button"
            className={`dt-chip${pattern === p.pattern ? ' is-active' : ''}`}
            onClick={() => applyPreset(p)}
          >
            {p.label}
          </button>
        ))}
      </div>

      {!result.ok && <div className="dt-alert is-err">正则表达式错误：{result.error}</div>}

      <div className="dt-split-regex">
        <div className="dt-regex-left">
          <section className="dt-pane">
            <div className="dt-pane-head">
              <div className="dt-pane-title"><span>测试文本</span></div>
              <span className="dt-meta">{text.length} 字符</span>
            </div>
            <textarea
              className="dt-textarea dt-mono dt-textarea-md"
              value={text}
              onChange={(e) => setText(e.target.value)}
              placeholder="在此输入或粘贴待匹配文本…"
              spellCheck={false}
            />
          </section>

          <section className="dt-pane">
            <div className="dt-pane-head">
              <div className="dt-pane-title"><span>实时高亮预览</span></div>
              <span className="dt-meta">悬停高亮片段可看命中序号</span>
            </div>
            <div className="dt-regex-preview dt-mono">
              {text ? result.segments.map((seg, idx) => (
                seg.matchIndex >= 0 ? (
                  <mark
                    key={idx}
                    className={`dt-hl dt-hl-${seg.matchIndex % 2}`}
                    title={`匹配 #${seg.matchIndex + 1}`}
                  >
                    {seg.text}
                  </mark>
                ) : <React.Fragment key={idx}>{seg.text}</React.Fragment>
              )) : <span className="dt-placeholder">暂无测试文本</span>}
            </div>
          </section>

          {showReplace && (
            <section className="dt-pane">
              <div className="dt-pane-head">
                <div className="dt-pane-title"><span>替换预览（支持 $1 / $&amp;）</span></div>
                <Button
                  size="small"
                  type="text"
                  icon={<CopyOutlined />}
                  onClick={() => {
                    navigator.clipboard.writeText(result.replaced || '');
                    message.success('已复制替换结果');
                  }}
                >
                  复制结果
                </Button>
              </div>
              <div className="dt-replace-input">
                <Input
                  size="small"
                  value={replaceExpr}
                  onChange={(e) => setReplaceExpr(e.target.value)}
                  placeholder="输入替换模板，例如 [$1] 或 $1-***"
                />
              </div>
              <pre className="dt-code-block dt-code-sm">{result.replaced}</pre>
            </section>
          )}
        </div>

        <section className="dt-pane dt-regex-right">
          <div className="dt-pane-head">
            <div className="dt-pane-title">
              <span>匹配与捕获组 ({result.matches.length})</span>
            </div>
            <Button
              size="small"
              type="text"
              icon={<CopyOutlined />}
              disabled={!result.matches.length}
              onClick={copyAllMatches}
            >
              提取全部
            </Button>
          </div>

          {result.matches.length === 0 ? (
            <div className="dt-empty">未匹配到任何结果</div>
          ) : (
            <div className="dt-match-list">
              {result.matches.map((m) => (
                <div key={m.index} className="dt-match-item">
                  <div className="dt-match-head">
                    <span className={`dt-match-idx is-${m.index % 2}`}>#{m.index + 1}</span>
                    <code className="dt-match-full">{m.full || '(空匹配)'}</code>
                    <span className="dt-meta">[{m.start}..{m.end}]</span>
                  </div>
                  {m.groups.length > 0 && (
                    <div className="dt-group-list">
                      {m.groups.map((g, gi) => (
                        <div key={gi} className="dt-group-row">
                          <span className="dt-group-tag">${gi + 1}</span>
                          <code>{g === undefined ? '(未捕获)' : g}</code>
                        </div>
                      ))}
                      {m.named && Object.entries(m.named).map(([nk, nv]) => (
                        <div key={nk} className="dt-group-row">
                          <span className="dt-group-tag is-named">{nk}</span>
                          <code>{nv === undefined ? '(未捕获)' : nv}</code>
                        </div>
                      ))}
                    </div>
                  )}
                </div>
              ))}
            </div>
          )}
        </section>
      </div>
    </div>
  );
}
