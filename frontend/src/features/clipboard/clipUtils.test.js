import test from 'node:test';
import assert from 'node:assert/strict';
import {
  detectSecret, extractTemplateVars, maskSecretText, renderTemplateVars,
} from './clipUtils.js';

test('detectSecret & maskSecretText catch API keys, JWT, DB URI and ignore normal text', () => {
  const apiKey = 'sk-proj-1234567890abcdefghijklmnop';
  assert.equal(detectSecret(apiKey).isSecret, true);
  assert.notEqual(maskSecretText(apiKey), apiKey);
  assert.ok(maskSecretText(apiKey).includes('••••'));

  const dbUri = 'mysql://root:SuperSecret99@10.0.0.5:3306/app';
  assert.equal(detectSecret(dbUri).kind, 'db_uri');
  assert.ok(!maskSecretText(dbUri).includes('SuperSecret99'));

  const cnPwd = '服务器密码：Abc123456!';
  assert.equal(detectSecret(cnPwd).isSecret, true);
  assert.ok(!maskSecretText(cnPwd).includes('Abc123456'));

  const aqKey = 'AQ.Ab8RN6L9xYz0123456789abcdefXYZ';
  assert.equal(detectSecret(aqKey).kind, 'api_key');
  assert.ok(maskSecretText(aqKey).startsWith('AQ.'));
  assert.ok(!maskSecretText(aqKey).includes('0123456789'));

  const tfKey1 = 'tf_abc1234567890xyz';
  assert.equal(detectSecret(tfKey1).kind, 'api_key');
  assert.ok(maskSecretText(tfKey1).includes('••••'));

  const tfKey2 = 'tf9a8b7c6d5e4f3g2h1i';
  assert.equal(detectSecret(tfKey2).kind, 'api_key');
  assert.ok(!maskSecretText(tfKey2).includes('6d5e4f'));

  assert.equal(detectSecret('今天完成了接口性能优化').isSecret, false);
});

test('extractTemplateVars & renderTemplateVars expand {{var}} cleanly', () => {
  const tpl = 'systemctl status {{service}} && tail -n {{lines}} /var/log/{{service}}.log';
  assert.deepEqual(extractTemplateVars(tpl), ['service', 'lines']);
  assert.equal(
    renderTemplateVars(tpl, { service: 'nginx', lines: '100' }),
    'systemctl status nginx && tail -n 100 /var/log/nginx.log',
  );
});
