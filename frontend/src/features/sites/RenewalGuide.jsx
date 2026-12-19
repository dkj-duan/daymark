import React, { useState } from 'react';
import { App, Button, Drawer, Input, Select } from 'antd';
import { CopyOutlined, SafetyCertificateOutlined } from '@ant-design/icons';
import { fmtDay, fmtTime } from '../../lib/util.js';
import { hostOf, renewalPlan } from './model.js';
import '../../styles/sites.css';

function Command({ command }) {
  const { message } = App.useApp();
  async function copy() {
    try {
      await navigator.clipboard.writeText(command);
      message.success('已复制，请在目标 Linux 服务器上核对后执行');
    } catch {
      message.warning('请选中代码手动复制');
    }
  }
  return <div className="renew-code">
    <pre>{command}</pre>
    <Button size="small" type="text" icon={<CopyOutlined />} onClick={copy} aria-label="复制命令" />
  </div>;
}

export default function RenewalGuide({ monitor, onClose, onCheck }) {
  const [service, setService] = useState('nginx');
  const [name, setName] = useState(() => hostOf(monitor?.target));
  const plan = renewalPlan(name, service);
  const cert = monitor?.cert;
  return (
    <Drawer open width={548} title={<><SafetyCertificateOutlined /> 服务器自动续签</>} onClose={onClose}>
      <div className="renew-guide">
        <div className="renew-intro">
          <strong>{monitor?.name || 'Linux · Certbot'}</strong>
          <p>在提供 HTTPS 的服务器上用有 sudo 权限的账号完成配置。这里不会登录服务器或收集凭据。配置完成后，关闭日迹也能续签。</p>
        </div>
        <h3>1　确认谁在管理证书</h3>
        <Command command={'sudo certbot certificates\nsystemctl list-timers --all | grep -i certbot\nsudo grep -h certbot /etc/crontab /etc/cron.d/*'} />
        <p>找到覆盖目标域名的证书，核对 Certificate Name 和正在使用的证书路径。已有 timer 或 cron 时保留原有调度。若使用手动 DNS 验证，请先改用可自动更新记录的 DNS 插件。</p>
        <details>
          <summary>尚未使用 Certbot</summary>
          <p>先确认没有面板或其他 ACME 客户端管理此证书。按 <a href="https://certbot.eff.org/instructions" target="_blank" rel="noreferrer">官方安装向导</a> 选择系统与 Web 服务，备份配置后完成首次签发。常规 HTTP 验证要求域名解析到该服务器，外网能访问 80 端口。通配符需使用 DNS 验证，并将最小权限令牌留在服务器。</p>
        </details>
        <h3>2　测试指定证书</h3>
        <div className="renew-fields">
          <label>Web 服务
            <Select value={service} onChange={setService} options={[
              { value: 'nginx', label: 'Nginx' }, { value: 'apache2', label: 'Apache · apache2' },
              { value: 'httpd', label: 'Apache · httpd' },
            ]} />
          </label>
          <label>Certificate Name
            <Input value={name} placeholder="例如 example.com-0001" onChange={e => setName(e.target.value)} />
          </label>
        </div>
        <p>域名仅为预填示例，请用上一步的实际名称。试运行不会替换正式证书，可能触发已有的前置和后置脚本。</p>
        {!plan ? <p role="alert">请以字母或数字开头，只使用英文字母、数字、点、横线和下划线，最多 160 个字符。</p> : <>
          <Command command={plan.check} />
          <Command command={plan.dryRun} />
          <h3>3　按需补齐自动化</h3>
          <p>测试通过且已有定时任务和自动部署时，直接进入第 4 步。以下可选命令会写入服务器，适用于系统默认路径，遇到同名文件会停止。</p>
          <details>
            <summary>仅签发证书，服务未自动重载</summary>
            <p>适用于使用 systemd、直接引用 /etc/letsencrypt/live/{name}/ 下证书的服务。添加部署脚本，实际续签成功后先检查配置，通过才重载。已有部署插件或脚本时无需重复添加。</p>
            <Command command={plan.deploy} />
          </details>
          <details>
            <summary>没有定时任务，添加 cron</summary>
            <p>确认服务器运行 cron 或 crond，且系统 PATH 或 /snap/bin 中有 Certbot。每天 03:17 和 15:17 检查这张证书，由 Certbot 决定是否需要续签。</p>
            <Command command={plan.cron} />
          </details>
        </>}
        <h3>4　核对线上生效情况</h3>
        <p>正式续签后再检查站点。到期日延后说明当前入口已提供有效期更长的证书。若使用 CDN，这里看到的是边缘证书，源站需单独验证。</p>
        {monitor && <div className="renew-intro">
          <strong>{cert?.host || hostOf(monitor.target)}</strong>
          <p>{cert ? `${cert.stale ? '上次记录' : '线上到期日'} ${fmtDay(cert.expire_at)} · 检查于 ${fmtTime(cert.observed_at)}` :
            monitor.config?.ignore_tls ? '请先编辑监控，关闭「忽略证书错误」。' : '尚未获取已验证的证书'}</p>
          {cert?.changed_at && <p>上次变化　{fmtDay(cert.previous_expire_at)} → {fmtDay(cert.expire_at)}</p>}
          {onCheck && <Button onClick={() => onCheck(monitor)} disabled={monitor.config?.ignore_tls}>重新检查线上证书</Button>}
        </div>}
        <p><a href="https://eff-certbot.readthedocs.io/en/stable/using.html#automated-renewals" target="_blank" rel="noreferrer">查看 Certbot 自动续签文档 ↗</a></p>
      </div>
    </Drawer>
  );
}
