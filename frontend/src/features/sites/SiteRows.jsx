import React from 'react';
import { Button, Checkbox, Dropdown, Tag, Tooltip } from 'antd';
import {
  ApiOutlined, CloudServerOutlined, CopyOutlined, DeleteOutlined, EditOutlined, GlobalOutlined,
  MoreOutlined, PauseCircleOutlined, PlayCircleOutlined, SafetyCertificateOutlined, ThunderboltOutlined,
} from '@ant-design/icons';
import { fmtAgo, fmtDay, fmtDuration, fmtLatency, fmtTime, pct, STATE_TEXT } from '../../lib/util.js';
import { expiryText } from './model.js';

const states = { ...STATE_TEXT, retrying: '待确认', stale: '探测延迟' };
const icons = { http: GlobalOutlined, domain: SafetyCertificateOutlined, tcp: ApiOutlined, ping: CloudServerOutlined };

function Identity({ m, open, subtitle, extraTag }) {
  const Icon = m.config?.json_check ? ApiOutlined : icons[m.type] || GlobalOutlined;
  const muted = Number(m.config?.mute_until || 0) > Date.now();
  const group = m.config?.group || '';
  return (
    <button type="button" className="sm-name" onClick={() => open(m.id)}>
      <span className="sm-icon"><Icon /></span>
      <span>
        <b title={m.name}>
          {m.name}
          {group ? <Tag className="sm-mini-tag">{group}</Tag> : null}
          {muted ? <Tag color="orange" className="sm-mini-tag">静默</Tag> : null}
          {extraTag}
        </b>
        <small title={subtitle || m.target}>{subtitle || m.target}</small>
      </span>
    </button>
  );
}

function History({ beats = [] }) {
  if (!beats.length) return <small>暂无样本</small>;
  return (
    <div className="sm-strip" aria-label={`最近 ${beats.length} 次检查`}>
      {Array.from({ length: 30 - beats.length }, (_, i) => <i key={'empty' + i} />)}
      {beats.map(({ s, t, l }, i) => (
        <i key={i} data-status={s}
          title={`${fmtTime(t)} · ${['失败', '正常', '降级'][s]} · ${fmtLatency(l)}`} />
      ))}
    </div>
  );
}

function Actions({ m, act, tls }) {
  const muted = Number(m.config?.mute_until || 0) > Date.now();
  const items = [
    { key: 'edit', label: '编辑监控', icon: <EditOutlined /> },
    { key: 'clone', label: '克隆监控', icon: <CopyOutlined /> },
    { key: muted ? 'unmute' : 'mute', label: muted ? '取消告警静默' : '静默告警 1 小时',
      icon: muted ? <PlayCircleOutlined /> : <PauseCircleOutlined /> },
    { key: m.active ? 'pause' : 'resume', label: m.active ? '暂停监控' : '恢复监控',
      icon: m.active ? <PauseCircleOutlined /> : <PlayCircleOutlined /> },
    ...(tls ? [{ key: 'guide', label: m.config?.ssl_renew?.ssh_host_id ? 'SSH 续签工作台' : '自动续签指引', icon: <SafetyCertificateOutlined /> }] : []),
    { type: 'divider' },
    { key: 'delete', label: '删除监控', danger: true, icon: <DeleteOutlined /> },
  ];
  return (
    <div className="sm-actions">
      <Tooltip title={m.checking ? '正在检查' : '立即检查'}>
        <Button aria-label="立即检查" loading={m.checking} type="text" icon={<ThunderboltOutlined />} onClick={() => act('check', m)} />
      </Tooltip>
      <Dropdown trigger={['click']} menu={{ items, onClick: ({ key }) => act(key, m) }}>
        <Button aria-label="更多操作" type="text" icon={<MoreOutlined />} />
      </Dropdown>
    </div>
  );
}

function Status({ state, children, title }) {
  return <span className={`sm-status sm-${state}`} title={title}>{children || states[state]}</span>;
}

export function HealthRows({ rows, range, open, act, selected = [], onToggleSelect, onToggleAll }) {
  const allChecked = rows.length > 0 && rows.every((r) => selected.includes(r.m.id));
  const someChecked = !allChecked && rows.some((r) => selected.includes(r.m.id));
  return (
    <div className="sm-health">
      <div className="sm-row sm-captions">
        <span className="sm-name-cap">
          {onToggleAll && <Checkbox checked={allChecked} indeterminate={someChecked} onChange={(e) => onToggleAll(e.target.checked)} />}
          <span>监控目标</span>
        </span>
        <span>当前状态</span><span>最近 30 次探测</span>
        <span>可用率 · {range}</span><span>响应时间</span><span>证书 / 域名</span><span>操作</span>
      </div>
      {rows.map(({ m, state, domain, tls, due, info, label, invalid }) => (
        <div className={`sm-row${selected.includes(m.id) ? ' is-selected' : ''}`} key={m.id}>
          <div className="sm-name-cell">
            {onToggleSelect && (
              <Checkbox checked={selected.includes(m.id)} onChange={(e) => onToggleSelect(m.id, e.target.checked)} />
            )}
            <Identity m={m} open={open} subtitle={m.config?.json_check ? 'JSON · ' + m.target : m.type === 'tcp' ? (tls ? 'TLS · ' : 'TCP · ') + m.target : null} />
          </div>
          <div>
            <Status state={state} title={m.message}>{state === 'degraded' && domain ? due ? '临期' : '待核实' : null}</Status>
            <small title={m.message}>{m.checking ? '检查中' : state === 'retrying' ? `失败 ${m.fails}/${m.config?.retries}` : m.last_check ? fmtAgo(m.last_check) : '尚未检查'}</small>
          </div>
          <History beats={m.spark} />
          <span className="sm-number">{pct(m.uptime?.[range])}</span>
          <span>{domain || !['up', 'degraded'].includes(state) ? '—' : fmtLatency(m.latency)}</span>
          <span className={invalid ? 'sm-down' : due ? 'sm-due' : ''} title={invalid ? m.message : info?.stale ? expiryText(info.days) : fmtDay(info?.expire_at)}>
            {domain || tls ? label : '—'}
          </span>
          <Actions m={m} act={act} tls={tls} />
        </div>
      ))}
    </div>
  );
}

export function ExpiryRows({ rows, open, act, selected = [], onToggleSelect, onToggleAll, certShareCount = {} }) {
  const allChecked = rows.length > 0 && rows.every((r) => selected.includes(r.m.id));
  const someChecked = !allChecked && rows.some((r) => selected.includes(r.m.id));
  return (
    <div className="sm-expiry">
      <div className="sm-row sm-captions">
        <span className="sm-name-cap">
          {onToggleAll && <Checkbox checked={allChecked} indeterminate={someChecked} onChange={(e) => onToggleAll(e.target.checked)} />}
          <span>监控目标</span>
        </span>
        <span>签发机构 / 注册商</span><span>有效期</span><span>最近变更</span><span>提前提醒</span><span>操作</span>
      </div>
      {rows.map(({ m, domain, info, due, label, warn, unknown, invalid }) => {
        const color = invalid ? 'down' : unknown ? 'paused' : info.days <= 0 ? 'down' : due ? 'degraded' : 'up';
        const changed = info?.changed_at;
        const shareKey = info?.host || (domain ? m.target : '');
        const sharedN = shareKey ? (certShareCount[shareKey] || 0) : 0;
        return (
          <div className={`sm-row${selected.includes(m.id) ? ' is-selected' : ''}`} key={m.id}>
            <div className="sm-name-cell">
              {onToggleSelect && (
                <Checkbox checked={selected.includes(m.id)} onChange={(e) => onToggleSelect(m.id, e.target.checked)} />
              )}
              <Identity
                m={m}
                open={open}
                subtitle={domain ? '域名 · ' + m.target : info?.host && 'TLS · ' + info.host}
                extraTag={sharedN > 1 ? <Tag color="blue" className="sm-mini-tag">共用×{sharedN}</Tag> : null}
              />
            </div>
            <div>
              <span title={info?.issuer || info?.registrar}>{info?.issuer || info?.registrar || '—'}</span>
              <small>{!m.active ? '已暂停' : info?.observed_at ? fmtAgo(info.observed_at) + ' 取得' : '暂无记录'}</small>
            </div>
            <div>
              <Status state={color} title={m.message}>{label}</Status>
              <small className={due ? 'sm-due' : ''} title={fmtTime(info?.expire_at)}>{invalid && info ? '旧 ' : ''}{fmtDay(info?.expire_at)}</small>
            </div>
            <div title={changed ? `${fmtDay(info.previous_expire_at)} → ${fmtDay(info.expire_at)}` : ''}>
              {changed ? info.expire_at > info.previous_expire_at ? '到期日延后' : '到期日提前' : '—'}
              {changed && <small>{fmtDay(changed)}</small>}
            </div>
            <button type="button" className="sm-link" onClick={() => act('edit', m)}>{m.notify && !m.config?.ignore_tls ? warn + ' 天' : '已关闭'}</button>
            <div className="sm-actions">
              {domain ? <Button size="small" onClick={() => open(m.id)}>详情</Button> :
                <Button size="small" onClick={() => act('guide', m)}>{m.config?.ssl_renew?.ssh_host_id ? 'SSH 续签' : '续签指引'}</Button>}
              <Actions m={m} act={act} />
            </div>
          </div>
        );
      })}
    </div>
  );
}

export function IncidentRows({ incidents, open }) {
  return (
    <div className="sm-incidents">
      <div className="sm-row sm-captions">
        <span>监控目标</span><span>故障状态</span><span>故障原因</span><span>开始时间</span><span>持续时间</span>
      </div>
      {incidents.map((i) => (
        <div key={i.id} className="sm-row">
          <button className="sm-link" onClick={() => open(i.monitor_id)}>{i.monitor_name || '监控 ' + i.monitor_id}</button>
          <Status state={i.end_time ? 'up' : 'down'}>{i.end_time ? '已恢复' : '未恢复'}</Status>
          <span title={i.message}>{i.message}</span>
          <div>{fmtTime(i.start_time)}{i.end_time && <small>恢复于 {fmtTime(i.end_time)}</small>}</div>
          <span>{fmtDuration((i.end_time || Date.now()) - i.start_time)}</span>
        </div>
      ))}
    </div>
  );
}
