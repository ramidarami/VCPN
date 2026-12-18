import ast, json, re
from . import core

def declaration(function):
    return (type(function).__name__, function.name, ast.dump(function.args),
            ast.dump(function.returns) if function.returns else None,
            tuple(ast.dump(item) for item in getattr(function, 'type_params', ())))


def split_function(text):
    import io, tokenize
    depth=0
    for tok in tokenize.generate_tokens(io.StringIO(text).readline):
        if tok.type != tokenize.OP: continue
        if tok.string in '([{': depth+=1
        elif tok.string in ')]}': depth-=1
        elif tok.string==':' and depth==0:
            row,col=tok.end
            lines=text.splitlines(keepends=True)
            head=''.join(lines[:row-1])+lines[row-1][:col]
            tail=lines[row-1][col:].strip()
            if tail and not tail.startswith('#'):
                return head, '    '+tail+'\n'+''.join(lines[row:])
            return head, ''.join(lines[row:])
    raise core.PatchError('SYNTAX: missing function boundary')


def decode_body(raw, original, *, module=''):
    def unique(pairs):
        fields = dict(pairs)
        if len(fields) != len(pairs):
            raise ValueError('duplicate field')
        return fields

    try:
        fields = json.loads(raw, object_pairs_hook=unique)
        if not isinstance(fields, dict) or fields.keys() != {'body'} or not isinstance(fields['body'], str):
            raise ValueError('expected body string')
    except (TypeError, ValueError):
        raise core.PatchError('FORMAT: expected a JSON body string') from None
    body = fields['body'].strip('\r\n')
    fenced = re.fullmatch(r'```(?:python|py)?[ \t]*\r?\n(.*?)\r?\n```', body, re.DOTALL)
    normalized = ['fence'] if fenced else []
    if fenced:
        body = fenced[1]
    if body.startswith(('import ', 'from ', 'def ', 'async def ', '@')):
        try:
            *imports, proposal = ast.parse(body).body
            target, = ast.parse(original).body
        except (SyntaxError, ValueError):
            raise core.PatchError('SYNTAX: invalid repeated declaration') from None
        if imports:
            approved=[n for n in ast.parse(module).body if isinstance(n,(ast.Import,ast.ImportFrom))]
            if ([ast.dump(n) for n in imports]!=[ast.dump(n) for n in approved]
                    or not isinstance(proposal,(ast.FunctionDef,ast.AsyncFunctionDef))):
                raise core.PatchError('SCOPE: unauthorized module prefix')
            normalized.append('imports')
        if (not isinstance(proposal,(ast.FunctionDef,ast.AsyncFunctionDef)) or proposal.decorator_list
                or declaration(proposal)!=declaration(target)):
            raise core.PatchError('SCOPE: repeated declaration changed the interface')
        _,body=split_function(''.join(body.splitlines(keepends=True)[proposal.lineno-1:]))
        normalized.append('declaration')
    head,_=split_function(original)
    return head+'\n'+body, normalized
