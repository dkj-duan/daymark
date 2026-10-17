/* JSON Schema 校验：Ajv 动态加载，只有点「校验」时才下载这个块。
 * 支持 draft-07（面板默认生成的就是 draft-07）；其它版本给清楚提示，
 * 不让用户对着一句英文栈猜。
 */
import { parseJsonText } from './parse.js';
import { pointerToPath } from './path.js';

function humanMessage(err) {
  const p = err.params || {};
  switch (err.keyword) {
    case 'required':
      return `缺少必填字段「${p.missingProperty}」`;
    case 'type':
      return `类型应为 ${p.type}`;
    case 'enum':
      return `值必须是 ${(p.allowedValues || []).map((x) => JSON.stringify(x)).join(' / ')} 之一`;
    case 'const':
      return `值必须等于 ${JSON.stringify(p.allowedValue)}`;
    case 'minimum':
      return `不能小于 ${p.limit}`;
    case 'maximum':
      return `不能大于 ${p.limit}`;
    case 'exclusiveMinimum':
      return `必须大于 ${p.limit}`;
    case 'exclusiveMaximum':
      return `必须小于 ${p.limit}`;
    case 'minLength':
      return `长度不能少于 ${p.limit}`;
    case 'maxLength':
      return `长度不能超过 ${p.limit}`;
    case 'pattern':
      return `不匹配正则 ${p.pattern}`;
    case 'format':
      return `格式不是 ${p.format}`;
    case 'minItems':
      return `至少需要 ${p.limit} 项`;
    case 'maxItems':
      return `最多 ${p.limit} 项`;
    case 'uniqueItems':
      return '数组里有重复项';
    case 'additionalProperties':
      return `不允许出现字段「${p.additionalProperty}」`;
    case 'oneOf':
    case 'anyOf':
      return '不满足任何一个允许的结构';
    default:
      return err.message || '未通过校验';
  }
}

export async function validateJsonSchema(data, schemaText) {
  const parsed = parseJsonText(schemaText, { jsonl: false });
  if (!parsed.ok) {
    return {
      ok: false,
      valid: false,
      schemaError: parsed.error,
      errors: [],
    };
  }
  try {
    const [{ default: Ajv }, { default: addFormats }] = await Promise.all([
      import('ajv'),
      import('ajv-formats'),
    ]);
    const AjvCtor = Ajv?.default || Ajv;
    const formats = addFormats?.default || addFormats;
    const ajv = new AjvCtor({ allErrors: true, strict: false, validateFormats: true });
    formats(ajv);
    const validate = ajv.compile(parsed.data);
    const valid = !!validate(data);
    const errors = (validate.errors || []).map((err) => ({
      path: pointerToPath(err.instancePath),
      message: humanMessage(err),
      keyword: err.keyword,
      params: err.params,
      schemaPath: err.schemaPath,
    }));
    return { ok: true, valid, errors, schemaData: parsed.data };
  } catch (e) {
    return {
      ok: false,
      valid: false,
      schemaError: {
        message: e?.message || 'Schema 校验组件加载失败',
        line: 1,
        column: 1,
        lineText: '',
      },
      errors: [],
    };
  }
}
