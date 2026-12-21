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

function typeShape(node) {
  const body = node.type === 'TSInterfaceDeclaration' ? node.body : node.typeAnnotation;
  const field = body?.type === 'TSInterfaceBody' ? 'body' : body?.type === 'TSTypeLiteral' ? 'members' : null;
  if (!field) return null;
  const members = optionMembers(body[field], 'TSPropertySignature', entry => entry.optional === true);
  if (!members) return null;
  const key = node.type === 'TSInterfaceDeclaration' ? 'body' : 'typeAnnotation';
  return { shell: { ...node, [key]: { ...body, [field]: [] } }, members };
}

function optionShape(param, namedTypes) {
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
    if (object.type === 'TSTypeLiteral') {
      types = optionMembers(object.members, 'TSPropertySignature', node => node.optional === true);
      normalized = { ...normalized, typeAnnotation: { ...annotation, typeAnnotation: { ...object, members: [] } } };
    } else if (object.type === 'TSTypeReference' && !object.typeParameters && !object.typeArguments) {
      types = namedTypes.get(nameOf(object.typeName));
    }
    if (!types) return null;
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

// Additional observations stay advisory. Only compare a unique direct call
// with the same receiver binding and a named read replaced by a literal.
function advisoryCalls(params, body, targets) {
  if (!body) return [];
  const names = new Set();
  for (const param of params) parameterNames(param, names);
  for (const row of body.body ?? []) {
    if (row.type === 'VariableDeclaration' && row.kind === 'const') {
      for (const decl of row.declarations) if (decl.id.type === 'Identifier') names.add(decl.id.name);
    }
  }
  const sites = new Map();
  const shadows = new Set();
  const local = new Set();
  function ref(node) {
    if (node.type === 'Identifier' || node.type === 'ThisExpression') return targetOf(node);
    if (node.type === 'MemberExpression' && !node.computed && node.property.type === 'Identifier') {
      const root = ref(node.object);
      if (root && root.split('.').length < 3) return root + '.' + node.property.name;
    }
    return '';
  }
  function visit(node) {
    if (functions.has(node.type) || node.type === 'ObjectMethod' || node.type === 'ClassDeclaration' || node.type === 'ClassExpression') return;
    if (node.type === 'VariableDeclarator') parameterNames(node.id, local);
    if (node.type === 'CatchClause') parameterNames(node.param, shadows);
    if (node.type === 'CallExpression' || node.type === 'OptionalCallExpression') {
      const name = ref(node.callee);
      if (name && !sensitive.test(name)) sites.set(name, sites.has(name) || node.type !== 'CallExpression' ? null : node);
    }
    for (const child of children(node)) visit(child);
  }
  visit(body);
  const result = [];
  for (const [name, call] of sites) {
    if (!call) continue;
    const owner = name.split('.')[0];
    const receiver = name.includes('.') && (owner === 'this' || (names.has(owner) && !shadows.has(owner)));
    const target = receiver ? 'receiver' : !local.has(owner) && !names.has(owner) && targets.get(owner);
    if (!target || shadows.has(owner)) continue;
    const args = call.arguments.map(arg => {
      const name = ref(arg);
      const root = name.split('.')[0];
      if (name && names.has(root) && !shadows.has(root) && !sensitive.test(name)) return name;
      return ['StringLiteral','NumericLiteral','BooleanLiteral','NullLiteral'].includes(arg.type) ? null : undefined;
    });
    if (args.includes(undefined)) continue;
    result.push({ name, target, line: call.loc.start.line, args });
  }
  return result.length ? [[...names].filter(name => !shadows.has(name) && !sensitive.test(name)),result] : [];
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

  const namedTypes = new Map();
  for (const [name, node, kind] of rows) {
    if (kind !== 'TypeDef') continue;
    const shape = !node.extends?.length && !node.typeParameters && typeShape(node);
    namedTypes.set(name, namedTypes.has(name) ? null : shape?.members ?? null);
  }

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
      const shape = kind === 'TypeDef' && typeShape(node);
      if (shape) optionContract = [digest([exports, shape.shell]), shape.members];
    } else if (kind !== 'ClassDef') {
      signature = { owner, surface, params, typeParameters, returnType };
      const envelope = { owner, surface, typeParameters, returnType };
      optionContract = [digest([exports, envelope]), params.map(param => [digest(param),
        param.type === 'Identifier' && param.optional === true, optionShape(param, namedTypes)?.metadata ?? null,
        param.type === 'RestElement'])];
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
      advisoryCalls: functions.has(node.type) ? advisoryCalls(params, body, targets) : [],
      boundaries: functions.has(node.type) ? boundaries(body) : [],
      span: body && ['FunctionDef', 'ArrowFunction', 'MethodDef'].includes(kind) ? [node.start, node.end] : [],
      stub: functions.has(node.type) && isStub(body), line: node.loc.start.line, calls: [...calls],
    });
  }

  return { symbols, imports: [...imports], rest: allowed.length ? digest(file.program, bodies) : null };
}

const inputs = JSON.parse(readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(inputs.map(describe)));
