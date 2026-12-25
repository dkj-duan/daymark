/* 独立随机密码生成器弹窗：支持随机强密码与易记短语两种模式，带字符着色与实时强度条。 */
import React, { useCallback, useEffect, useState } from 'react';
import { Button, Checkbox, Modal, Segmented, Slider, Tooltip } from 'antd';
import { CopyOutlined, ReloadOutlined } from '@ant-design/icons';
import {
  PASSWORD_MAX_LEN, PASSWORD_MIN_LEN,
  generatePassphrase, generatePassword, passwordStrength,
} from './passwordGen.js';

export function ColoredSecret({ value }) {
  return (
    <span className="pw-colored-secret">
      {Array.from(String(value || '')).map((ch, idx) => {
        const cls = /\d/.test(ch) ? 'ch-num' : /[^a-zA-Z0-9]/.test(ch) ? 'ch-sym' : 'ch-alpha';
        return <span key={idx} className={cls}>{ch}</span>;
      })}
    </span>
  );
}

export default function PasswordGeneratorModal({ open, onClose, onCopy }) {
  const [mode, setMode] = useState('random');
  const [len, setLen] = useState(20);
  const [words, setWords] = useState(4);
  const [upper, setUpper] = useState(true);
  const [lower, setLower] = useState(true);
  const [digits, setDigits] = useState(true);
  const [symbols, setSymbols] = useState(true);
  const [noAmbiguous, setNoAmbiguous] = useState(true);
  const [value, setValue] = useState('');

  const regen = useCallback(() => {
    try {
      if (mode === 'phrase') {
        setValue(generatePassphrase(words));
      } else {
        setValue(generatePassword(len, { upper, lower, digits, symbols, noAmbiguous }));
      }
    } catch {
      setValue('');
    }
  }, [mode, len, words, upper, lower, digits, symbols, noAmbiguous]);

  useEffect(() => {
    if (open) regen();
  }, [open, regen]);

  const strength = passwordStrength(value);

  return (
    <Modal
      open={open}
      onCancel={onClose}
      title="强密码生成器"
      width={480}
      footer={[
        <Button key="close" onClick={onClose}>关闭</Button>,
        <Button key="regen" icon={<ReloadOutlined />} onClick={regen}>换一个</Button>,
        <Button key="copy" type="primary" icon={<CopyOutlined />} disabled={!value} onClick={() => onCopy?.(value)}>
          复制密码
        </Button>,
      ]}
    >
      <div className="pw-gen-modal">
        <Segmented
          block
          value={mode}
          onChange={setMode}
          options={[
            { value: 'random', label: '随机强密码' },
            { value: 'phrase', label: '易记短语密码' },
          ]}
        />

        <div className="pw-gen-box">
          <div className="pw-gen-output">
            <ColoredSecret value={value} />
          </div>
          <div className="pw-gen-box-acts">
            <Tooltip title="重新生成">
              <Button size="small" type="text" icon={<ReloadOutlined />} onClick={regen} />
            </Tooltip>
            <Tooltip title="复制密码">
              <Button size="small" type="text" icon={<CopyOutlined />} onClick={() => onCopy?.(value)} />
            </Tooltip>
          </div>
        </div>

        <div className="pw-strength-bar">
          <div className="pw-strength-track">
            <i className={`is-${strength.cls}`} style={{ width: `${strength.pct}%` }} />
          </div>
          <span className={`pw-strength-lbl is-${strength.cls}`}>
            强度：{strength.label}（{value.length} 位）
          </span>
        </div>

        {mode === 'random' ? (
          <>
            <div className="pw-gen-slider-row">
              <span>长度 <b>{len}</b> 位</span>
              <Slider
                min={PASSWORD_MIN_LEN}
                max={PASSWORD_MAX_LEN}
                value={len}
                onChange={setLen}
                style={{ flex: 1, margin: '0 8px' }}
              />
            </div>
            <div className="pw-gen-checks">
              <Checkbox checked={upper} onChange={(e) => setUpper(e.target.checked)}>大写 A-Z</Checkbox>
              <Checkbox checked={lower} onChange={(e) => setLower(e.target.checked)}>小写 a-z</Checkbox>
              <Checkbox checked={digits} onChange={(e) => setDigits(e.target.checked)}>数字 0-9</Checkbox>
              <Checkbox checked={symbols} onChange={(e) => setSymbols(e.target.checked)}>符号 !@#</Checkbox>
              <Checkbox checked={noAmbiguous} onChange={(e) => setNoAmbiguous(e.target.checked)}>排除 l/1/O/0</Checkbox>
            </div>
          </>
        ) : (
          <div className="pw-gen-slider-row">
            <span>词数 <b>{words}</b> 词 + 3 位数字</span>
            <Slider
              min={3}
              max={7}
              value={words}
              onChange={setWords}
              style={{ flex: 1, margin: '0 8px' }}
            />
          </div>
        )}
      </div>
    </Modal>
  );
}
