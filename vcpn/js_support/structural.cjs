// Parse and describe structure only. Never execute, import, or resolve project code.
'use strict';

const { createHash } = require('node:crypto');
const { readFileSync } = require('node:fs');
const { parse } = require('./babel_parser.cjs');

const metadata = new Set([
  'start', 'end', 'loc', 'extra', 'comments', 'leadingComments', 'trailingComments',
  'innerComments', 'tokens', 'errors',
]);
const functions = new Set([
  'FunctionDeclaration', 'TSDeclareFunction', 'FunctionExpression', 'ArrowFunctionExpression',
  'ClassMethod', 'ClassPrivateMethod', 'TSDeclareMethod',
]);
const sensitive = /password|passwd|passphrase|token|secret|credential|(?:api|auth|access|private|client|signing)[_-]?key/i;
const stringNodes = new Set(['StringLiteral', 'TemplateLiteral', 'RegExpLiteral']);
const mask = '[value withheld]';

function* children(node) {
  for (const [key, value] of Object.entries(node)) {
    if (metadata.has(key)) continue;
    for (const item of Array.isArray(value) ? value : [value]) {
      if (item && typeof item.type === 'string') yield item;
    }
  }
}

function* walk(node) {
  if (!node) return;
  yield node;
  for (const child of children(node)) yield* walk(child);
}

function digest(value, allowed = new Set()) {
  const data = JSON.stringify(value, (key, item) => {
    if (metadata.has(key)) return undefined;
    return allowed.has(item) ? { type: 'VCPNApprovedBody' } : item;
  });
  return createHash('sha256').update(data).digest('hex');
}

function nameOf(node) {
  if (node?.type === 'Identifier') return node.name;
  if (node?.type === 'PrivateName') return '#' + node.id.name;
  if (node?.type === 'StringLiteral' && /^[\w$]{1,80}$/.test(node.value)) return node.value;
  return '';
}

function targetOf(node) {
  if (node?.type === 'Identifier') return node.name;
  if (node?.type === 'ThisExpression') return 'this';
  if (node?.type === 'Super') return 'super';
  if (node?.type === 'MemberExpression' || node?.type === 'OptionalMemberExpression') {
    const owner = targetOf(node.object);
    const key = (!node.computed || node.property.type === 'StringLiteral') && nameOf(node.property);
    return owner && key ? owner + '.' + key : '';
  }
  return '';
}

function isStub(body) {
  if (!body) return false;
  if (body.type === 'Identifier') return body.name === 'undefined';
  if (body.type !== 'BlockStatement' || body.directives.length) return false;
  if (!body.body.length) return true;
  if (body.body.length !== 1) return false;
  const statement = body.body[0];
  if (statement.type === 'ReturnStatement') {
    return !statement.argument || (statement.argument.type === 'Identifier' && statement.argument.name === 'undefined');
  }
  if (statement.type !== 'ThrowStatement') return false;
  const error = statement.argument;
  const message = error.arguments?.[0];
  return ['NewExpression', 'CallExpression'].includes(error.type) &&
    nameOf(error.callee) === 'Error' && message?.type === 'StringLiteral' &&
    /\b(?:todo|not implemented)\b/i.test(message.value);
}

function optionMembers(nodes, nodeType, optional) {
  const members = [];
  const keys = new Set();
  for (const node of nodes) {
    const name = !node.computed && nameOf(node.key);
    if (node.type !== nodeType || !name || keys.has(name)) return null;
    keys.add(name);
    members.push([name, digest(node), optional(node)]);
  }
  return members;
}

function optionShape(param) {
  const assigned = param.type === 'AssignmentPattern';
  const pattern = assigned ? param.left : param;
  if (pattern.type !== 'ObjectPattern') return null;
  const bindings = optionMembers(pattern.properties, 'ObjectProperty', ({ value }) => {
    if (value.type === 'Identifier') return 'bare';
    const literal = value.type === 'AssignmentPattern' && value.right.type;
    return ['BooleanLiteral', 'NumericLiteral', 'StringLiteral', 'NullLiteral'].includes(literal) &&
      value.left.type === 'Identifier' ? 'default' : null;
  });
  if (!bindings) return null;

  const annotation = pattern.typeAnnotation;
  let normalized = { ...pattern, properties: [] };
  let types = null;
  if (annotation) {
    const object = annotation.typeAnnotation;
    if (object.type !== 'TSTypeLiteral') return null;
    types = optionMembers(object.members, 'TSPropertySignature', node => node.optional === true);
    if (!types) return null;
    normalized = { ...normalized, typeAnnotation: { ...annotation, typeAnnotation: { ...object, members: [] } } };
  }
  const shell = assigned ? { ...param, left: normalized } : normalized;
  return { shell, metadata: [digest(shell), bindings, types] };
}

// Track direct calls without resolving imports or exposing literals and expressions.
function parameterNames(pattern, names) {
  if (!pattern) return;
  if (pattern.type === 'Identifier') names.add(pattern.name);
  if (pattern.type === 'AssignmentPattern') parameterNames(pattern.left, names);
  if (pattern.type === 'RestElement') parameterNames(pattern.argument, names);
  if (pattern.type === 'ArrayPattern') {
    for (const item of pattern.elements) parameterNames(item, names);
  }
  if (pattern.type === 'ObjectPattern') {
    for (const item of pattern.properties) parameterNames(item.value ?? item.argument, names);
  }
}

function forwardedCalls(params, body, targets) {
  if (!body || !targets.size) return [];
  const inputs = new Set();
  for (const param of params) parameterNames(param, inputs);
  if (!inputs.size) return [];
  const local = new Set();
  const sites = new Map();
  for (const part of walk(body)) {
    // A nested callback can close over its owner's parameters. Abstain when
    // a binding anywhere inside could shadow the target or forwarded name.
    if (part.id) parameterNames(part.id, local);
    if (part.type === 'CatchClause') parameterNames(part.param, local);
    for (const param of part.params ?? []) parameterNames(param, local);
    if (part.type !== 'CallExpression' && part.type !== 'OptionalCallExpression') continue;
    if (part.callee.type !== 'Identifier' || !targets.has(part.callee.name)) continue;
    const name = part.callee.name;
    const simple = part.type === 'CallExpression' && part.arguments.every(
      arg => arg.type === 'Identifier' ? !sensitive.test(arg.name) :
        ['StringLiteral', 'NumericLiteral', 'BooleanLiteral', 'NullLiteral'].includes(arg.type));
    sites.set(name, simple && !sites.has(name) ? part : null);
  }
  const result = [];
  const visible = [...inputs].filter(name => !local.has(name) && !sensitive.test(name));
  for (const [name, call] of sites) {
    if (!call || sensitive.test(name) || inputs.has(name) || local.has(name)) continue;
    result.push({ name, target: targets.get(name), line: call.loc.start.line,
      // Keep only the presence of a literal. Never send the value to a client.
      args: call.arguments.map(arg => arg.type === 'Identifier' ? arg.name : null) });
  }
  return result.length ? [visible, result] : [];
}

// Compare only simple named operands. Repeated pairs and nested scopes are
// ambiguous. Do not evaluate properties or include computed names or values.
function boundaries(body) {
  const pairs = new Map();
  function operand(node) {
    if (node.type === 'Identifier') return node.name;
    if (node.type === 'MemberExpression' && !node.computed &&
        node.object.type === 'Identifier' && node.property.type === 'Identifier') {
      return node.object.name + '.' + node.property.name;
    }
  }
  function visit(node) {
    if (!node || functions.has(node.type) || node.type === 'ObjectMethod' ||
        node.type === 'ClassDeclaration' || node.type === 'ClassExpression') return;
    if (node.type === 'BinaryExpression' && ['<', '<=', '>', '>='].includes(node.operator)) {
      const left = operand(node.left), right = operand(node.right);
      if (left && right && left !== right && !sensitive.test(left) && !sensitive.test(right)) {
        const key = left + ' ' + right;
        pairs.set(key, pairs.has(key) ? null : [left, right, node.operator, node.loc.start.line]);
      }
    }
    for (const child of children(node)) visit(child);
  }
  visit(body);
  return [...pairs.values()].filter(Boolean);
}

function describe({ path, text, allowed, needCalls }) {
  const ts = /\.(?:ts|tsx|mts|cts)$/i.test(path);
  const plugins = [];
  if (/\.(?:js|jsx|tsx)$/i.test(path)) plugins.push('jsx');
  if (ts) plugins.push(['typescript', {
    dts: /\.d\.(?:ts|mts|cts)$/i.test(path),
    disallowAmbiguousJSXLike: /\.(?:mts|cts)$/i.test(path),
  }]);
  const sourceType = /\.(?:mjs|mts)$/i.test(path) ? 'module' :
    /\.(?:cjs|cts)$/i.test(path) ? 'commonjs' : 'unambiguous';
  let file;
  try {
    file = parse(text, { sourceType, plugins, createImportExpressions: true });
  } catch (error) {
    if (error instanceof SyntaxError && error.loc) return { syntax: error.loc.line };
    throw error;
  }

  function preview(node) {
    if (!node) return '';
    const spans = [];
    for (const child of walk(node)) {
      if (stringNodes.has(child.type)) spans.push([child.start, child.end, mask]);
      if (child.type !== 'AssignmentPattern') continue;
      const { left, right } = child;
      const privateName = [...walk(left)].some(item => item.type === 'Identifier' && sensitive.test(item.name));
      const safeLiteral = ['NumericLiteral', 'BooleanLiteral', 'NullLiteral'].includes(right.type) &&
        right.end - right.start <= 12;
      if (privateName || !safeLiteral) spans.push([right.start, right.end, mask]);
    }
    for (const comment of file.comments) {
      if (comment.start >= node.start && comment.end <= node.end) spans.push([comment.start, comment.end, ' ']);
    }
    spans.sort((a, b) => a[0] - b[0] || b[1] - a[1]);
    let offset = node.start;
    const parts = [];
    for (const [start, end, replacement] of spans) {
      if (start < offset) continue;
      parts.push(text.slice(offset, start), replacement);
      offset = end;
    }
    parts.push(text.slice(offset, node.end));
    return parts.join('').replace(/\s+/g, ' ').trim();
  }

  const symbols = Object.create(null);
  const imports = new Set();
  const bodies = new Set();
  const aliases = new Map();
  const rows = [];
  function expose(local, exported) {
    if (!local) return;
    if (!aliases.has(local)) aliases.set(local, new Set());
    aliases.get(local).add(exported);
  }
  function collect(node, mode = '') {
    if (!node) return;
    if (node.type === 'ExportNamedDeclaration' || node.type === 'ExportDefaultDeclaration') {
      collect(node.declaration, node.type === 'ExportDefaultDeclaration' ? 'default' : 'named');
      if (node.source) {
        for (const spec of node.specifiers ?? []) {
          const name = nameOf(spec.exported);
          if (name) rows.push([name, spec, 'ReExport', { spec, source: node.source, kind: node.exportKind }, name]);
        }
      }
      if (!node.source && node.exportKind !== 'type') {
        for (const spec of node.specifiers ?? []) {
          if (spec.exportKind !== 'type') expose(nameOf(spec.local), nameOf(spec.exported));
        }
      }
    } else if (node.type === 'TSInterfaceDeclaration' || node.type === 'TSTypeAliasDeclaration') {
      const name = nameOf(node.id);
      if (!name) return;
      if (mode) expose(name, mode === 'default' ? 'default' : name);
      rows.push([name, node, 'TypeDef', node, name]);
    } else if (node.type === 'VariableDeclaration') {
      for (const decl of node.declarations) {
        const name = nameOf(decl.id);
        if (name && functions.has(decl.init?.type)) {
          rows.push([name, decl.init, 'ArrowFunction', { binding: decl.id, kind: node.kind }, name]);
          if (mode) expose(name, mode === 'default' ? 'default' : name);
        }
      }
    } else if (node.type === 'ClassDeclaration' || functions.has(node.type)) {
      const name = nameOf(node.id) || (mode === 'default' ? 'default' : '');
      if (!name) return;
      if (mode) expose(name, mode === 'default' ? 'default' : name);
      if (node.type === 'ClassDeclaration') {
        const { body, ...surface } = node;
        rows.push([name, node, 'ClassDef', surface, name]);
        for (const member of body.body) {
          const key = !member.computed && nameOf(member.key);
          if (key && functions.has(member.type)) {
            rows.push([name + '.' + key, member, 'MethodDef', {}, name]);
          } else if (key && functions.has(member.value?.type)) {
            const { value, ...field } = member;
            rows.push([name + '.' + key, value, 'MethodDef', field, name]);
          }
        }
      } else {
        rows.push([name, node, 'FunctionDef', {}, name]);
      }
    }
  }
  for (const top of file.program.body) collect(top);

  const targets = new Map();
  for (const top of file.program.body) {
    if (top.type !== 'ImportDeclaration' || top.importKind === 'type') continue;
    for (const spec of top.specifiers) {
      if (spec.importKind !== 'type') targets.set(spec.local.name, digest([top.source, spec]));
    }
  }
  for (const [local, , kind] of rows) {
    if (kind === 'FunctionDef' || kind === 'ArrowFunction') targets.set(local, 'module');
  }

  function addImport(source) {
    if (source?.type !== 'StringLiteral') return;
    const root = source.value.replace(/^node:/, '').split('/')[0];
    if (/^[\w.]+$/.test(root)) imports.add(root);
  }
  for (const node of walk(file.program)) {
    if (node.type === 'ImportDeclaration' || node.type.startsWith('Export') ||
        node.type === 'ImportExpression' || node.type === 'TSExternalModuleReference') {
      addImport(node.source ?? node.expression);
    } else if (node.type === 'CallExpression' && targetOf(node.callee) === 'require') {
      addImport(node.arguments[0]);
    }
  }

  for (const [name, node, kind, owner, exportedName] of rows) {
    const exports = [...(aliases.get(exportedName) ?? [])].sort();
    const { body, params, typeParameters, returnType, ...surface } = node;
    let display = 'class ' + name;
    let signature = owner;
    let optionContract = null;
    const calls = new Set();
    if (kind === 'ReExport' || kind === 'TypeDef') {
      display = (kind === 'ReExport' ? 'export ' : 'type ') + name;
    } else if (kind !== 'ClassDef') {
      signature = { owner, surface, params, typeParameters, returnType };
      const options = params.map(optionShape);
      if (options.some(Boolean)) {
        const envelope = { ...signature, params: params.map((param, i) => options[i]?.shell ?? param) };
        optionContract = [digest([exports, envelope]), options.map(option => option?.metadata ?? null)];
      }
      const short = name.split('.').at(-1);
      const prefix = (node.async ? 'async ' : '') + (kind === 'FunctionDef' ? 'function ' : '');
      const typedReturn = returnType ? ': ' + preview(returnType.typeAnnotation) : '';
      display = prefix + short + preview(typeParameters) +
        '(' + params.map(preview).join(', ') + ')' + typedReturn;
      if (allowed.includes(name) && body) bodies.add(body);
      if (needCalls.includes(name)) {
        for (const part of walk(body)) {
          if (!['CallExpression', 'OptionalCallExpression', 'NewExpression'].includes(part.type)) continue;
          const called = targetOf(part.callee);
          if (called) {
            calls.add(called);
            calls.add(called.split('.').at(-1));
          }
        }
      }
    }
    (symbols[name] ??= []).push({
      signature: [kind, digest([exports, signature]), display.slice(0, 700), optionContract],
      forwarding: functions.has(node.type) ? forwardedCalls(params, body, targets) : [],
      boundaries: functions.has(node.type) ? boundaries(body) : [],
      stub: functions.has(node.type) && isStub(body), line: node.loc.start.line, calls: [...calls],
    });
  }

  return { symbols, imports: [...imports], rest: allowed.length ? digest(file.program, bodies) : null };
}

const inputs = JSON.parse(readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(inputs.map(describe)));
