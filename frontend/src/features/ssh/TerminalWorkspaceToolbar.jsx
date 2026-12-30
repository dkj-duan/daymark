import React from 'react';
import { Button } from 'antd';
import { CompressOutlined, ExpandOutlined, FolderOpenOutlined, RobotOutlined, SearchOutlined } from '@ant-design/icons';

export default function TerminalWorkspaceToolbar({
  focused, onFocusToggle, searching, onSearch, onFiles, onAi, aiOpen = false, aiBadge = false, transferPanel, children,
}) {
  return (
    <div className="ssh-workspace-tools" role="toolbar" aria-label="终端工作区">
      {children}
      <Button size="small" type="text" icon={<SearchOutlined />} title="搜索终端输出（Ctrl+Shift+F）"
        aria-label="打开终端搜索" aria-expanded={searching} onClick={onSearch} />
      <Button size="small" type="text" icon={<FolderOpenOutlined />} title="打开远程文件"
        aria-label="打开远程文件" onClick={onFiles} />
      {transferPanel}
      {onAi && (
        <>
          <span className="ssh-ws-sep" aria-hidden="true" />
          <Button
            size="small"
            type="text"
            className={`ssh-ai-entry-btn${aiOpen ? ' is-open' : ''}`}
            icon={<RobotOutlined />}
            title={aiOpen ? '收起 AI 运维助手（Ctrl+Shift+A）' : '打开 AI 运维助手（Ctrl+Shift+A）'}
            aria-label="AI 运维助手"
            aria-pressed={aiOpen}
            onClick={onAi}
          >
            <span>AI 助手</span>
            {!aiOpen && aiBadge && <i className="ssh-ai-unread-dot" aria-label="有新回复" />}
          </Button>
          <span className="ssh-ws-sep" aria-hidden="true" />
        </>
      )}
      <Button size="small" type="text" icon={focused ? <CompressOutlined /> : <ExpandOutlined />}
        aria-label={focused ? '退出终端专注' : '终端专注模式'} aria-pressed={focused}
        title={focused ? '退出专注模式' : '专注终端'} onClick={onFocusToggle} />
    </div>
  );
}
