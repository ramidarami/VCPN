"""Structural candidates for running sums and row-by-row maximization."""
import ast


def tie_sites(function):
    """Recognize scalar subset DP whose reconstruction discards equal-score choices."""
    def same(node, expression):
        return ast.unparse(node)==ast.unparse(ast.parse(expression,mode='eval').body)

    for outer in ast.walk(function):
        if not isinstance(outer,ast.For) or not isinstance(outer.target,ast.Name) or len(outer.body)!=4:
            continue
        row=outer.target.id
        bindings=outer.body[:3]
        inner=outer.body[3]
        if not all(isinstance(n,ast.Assign) and len(n.targets)==1 and isinstance(n.targets[0],ast.Name)
                   and isinstance(n.value,ast.Subscript) and isinstance(n.value.value,ast.Subscript)
                   and isinstance(n.value.value.value,ast.Name) for n in bindings):
            continue
        records=bindings[0].value.value.value.id
        if not all(same(n.value,f'{records}[{row}][{i}]') for i,n in enumerate(bindings)):
            continue
        _,weight,benefit=[n.targets[0].id for n in bindings]
        if not isinstance(inner,ast.For) or not isinstance(inner.target,ast.Name) or len(inner.body)!=3:
            continue
        capacity=inner.target.id
        current,fit,store=inner.body
        if (not isinstance(current,ast.Assign) or len(current.targets)!=1 or not isinstance(current.targets[0],ast.Name)
                or not isinstance(current.value,ast.Subscript) or not isinstance(current.value.value,ast.Subscript)
                or not isinstance(current.value.value.value,ast.Name)):
            continue
        table,best=current.value.value.value.id,current.targets[0].id
        if (not same(current.value,f'{table}[{row}][{capacity}]')
                or not isinstance(store,ast.Assign) or len(store.targets)!=1
                or not same(store.targets[0],f'{table}[{row} + 1][{capacity}]') or not same(store.value,best)
                or not isinstance(fit,ast.If) or not same(fit.test,f'{capacity} >= {weight}') or len(fit.body)!=2):
            continue
        read,reachable=fit.body
        if (not isinstance(read,ast.Assign) or len(read.targets)!=1 or not isinstance(read.targets[0],ast.Name)
                or not same(read.value,f'{table}[{row}][{capacity} - {weight}]')
                or not isinstance(reachable,ast.If) or len(reachable.body)!=2):
            continue
        previous=read.targets[0].id
        check=reachable.test
        if (not isinstance(check,ast.Compare) or len(check.ops)!=1 or not isinstance(check.ops[0],ast.NotEq)
                or not same(check.left,previous) or not isinstance(check.comparators[0],ast.Name)):
            continue
        sentinel=check.comparators[0].id
        value,compare=reachable.body
        if (not isinstance(value,ast.Assign) or len(value.targets)!=1 or not isinstance(value.targets[0],ast.Name)
                or not same(value.value,f'{previous} + {benefit}') or not isinstance(compare,ast.If)
                or len(compare.body)!=1 or not isinstance(compare.body[0],ast.Assign)):
            continue
        score=value.targets[0].id
        update=compare.body[0]
        if (not same(compare.test,f'{score} > {best}') or len(update.targets)!=1
                or not same(update.targets[0],best) or not same(update.value,score)):
            continue
        if (not isinstance(outer.iter,ast.Call) or len(outer.iter.args)!=1 or not isinstance(outer.iter.args[0],ast.Name)
                or not same(outer.iter,f'range({outer.iter.args[0].id})')):
            continue
        length=outer.iter.args[0].id
        for back in ast.walk(function):
            if (not isinstance(back,ast.For) or not same(back.target,row) or len(back.body)<6
                    or not same(back.iter,f'range({length} - 1, -1, -1)')):
                continue
            skip=back.body[0]
            if (not isinstance(skip,ast.If) or len(skip.body)!=1 or not isinstance(skip.body[0],ast.Continue)
                    or not isinstance(skip.test,ast.Compare) or not isinstance(skip.test.left,ast.Subscript)
                    or not isinstance(skip.test.left.slice,ast.Name)):
                continue
            slot=skip.test.left.slice.id
            if not same(skip.test,f'{table}[{row} + 1][{slot}] == {table}[{row}][{slot}]'):
                continue
            if [ast.dump(x,include_attributes=False) for x in back.body[1:4]]!=[ast.dump(x,include_attributes=False) for x in bindings]:
                continue
            tail=back.body[-1]
            if not (isinstance(tail,ast.AugAssign) and same(tail.target,slot)
                    and isinstance(tail.op,ast.Sub) and same(tail.value,weight)):
                continue
            yield (outer,compare.test,skip.test,(records,table,row,slot,score,best,sentinel))


def numeric_sites(function):
    """Return observations and edit anchors derived from local dataflow."""
    sites = []
    nodes = list(ast.walk(function))
    assignments = [x for x in nodes if isinstance(x, ast.Assign) and len(x.targets)==1]
    divisions = {(x.left.id,x.right.id) for x in nodes if isinstance(x,ast.BinOp)
                 and isinstance(x.op,ast.Div) and isinstance(x.left,ast.Name) and isinstance(x.right,ast.Name)}
    for loop in nodes:
        if not (isinstance(loop,ast.For) and isinstance(loop.target,ast.Name)
                and isinstance(loop.iter,ast.Call) and isinstance(loop.iter.func,ast.Name)
                and loop.iter.func.id=='range' and len(loop.iter.args)==2 and not loop.iter.keywords):
            continue
        lower=loop.iter.args[0]
        if (not isinstance(lower,ast.BinOp) or not isinstance(lower.op,ast.Add)
                or not isinstance(lower.left,ast.Name) or not isinstance(lower.right,ast.Name)):
            continue
        start,offset,end=lower.left.id,lower.right.id,loop.target.id
        if not loop.body or not isinstance(step:=loop.body[0],ast.AugAssign):
            continue
        item=step.value
        if not (isinstance(step.target,ast.Name) and isinstance(step.op,ast.Add)
                and isinstance(item,ast.Subscript) and isinstance(item.value,ast.Name)
                and isinstance(item.slice,ast.BinOp) and isinstance(item.slice.op,ast.Sub)
                and isinstance(item.slice.left,ast.Name) and item.slice.left.id==end
                and isinstance(item.slice.right,ast.Constant) and item.slice.right.value==1):
            continue
        total=step.target.id
        lengths={x.targets[0].id for x in assignments if isinstance(x.targets[0],ast.Name)
                 and isinstance(x.value,ast.BinOp) and isinstance(x.value.op,ast.Sub)
                 and isinstance(x.value.left,ast.Name) and isinstance(x.value.right,ast.Name)
                 and (x.value.left.id,x.value.right.id)==(end,start) and x in loop.body}
        if not any((total,k) in divisions for k in lengths):
            continue
        for outer in nodes:
            block=getattr(outer,'body',None)
            if not isinstance(block,list) or loop not in block or block.index(loop)==0:
                continue
            seed=block[block.index(loop)-1]
            if (isinstance(seed,ast.Assign) and len(seed.targets)==1 and isinstance(seed.targets[0],ast.Name)
                    and seed.targets[0].id==total and isinstance(seed.value,ast.Constant)
                    and type(seed.value.value) is int and seed.value.value==0):
                seq=item.value.id
                sites.append(('accumulator_prefix',step.lineno,(total,seq,start,end,offset),seed.value,
                              f'sum({seq}[{start}:{start} + {offset} - 1])'))

    def grid(expression):
        if (isinstance(expression,ast.Subscript) and isinstance(expression.value,ast.Subscript)
                and isinstance(expression.value.value,ast.Name)):
            return expression.value.value.id,expression.value.slice,expression.slice
        return None

    for loop in nodes:
        if not isinstance(loop,ast.For) or not loop.body:
            continue
        head,tail=loop.body[0],loop.body[-1]
        if not (isinstance(head,ast.Assign) and len(head.targets)==1 and isinstance(head.targets[0],ast.Name)
                and isinstance(tail,ast.Assign) and len(tail.targets)==1 and isinstance(tail.value,ast.Name)
                and tail.value.id==head.targets[0].id):
            continue
        lower,upper=grid(head.value),grid(tail.targets[0])
        if not lower or not upper or lower[0]!=upper[0] or not isinstance(lower[1],ast.Name):
            continue
        table,row=lower[0],lower[1].id
        plus=upper[1]
        if not (isinstance(plus,ast.BinOp) and isinstance(plus.op,ast.Add)
                and isinstance(plus.left,ast.Name) and plus.left.id==row
                and isinstance(plus.right,ast.Constant) and plus.right.value==1
                and ast.dump(lower[2])==ast.dump(upper[2])):
            continue
        best=head.targets[0].id
        maximum=any(isinstance(x,ast.Compare) and len(x.ops)==1 and isinstance(x.ops[0],ast.Gt)
                    and isinstance(x.comparators[0],ast.Name) and x.comparators[0].id==best for x in ast.walk(loop))
        if not maximum:
            continue
        for sub in ast.walk(loop):
            if not isinstance(sub,ast.Assign) or len(sub.targets)!=1 or not isinstance(sub.targets[0],ast.Name):
                continue
            prior=grid(sub.value)
            if not prior or prior[0]!=table:
                continue
            index=prior[1]
            if (isinstance(index,ast.BinOp) and isinstance(index.op,ast.Sub) and isinstance(index.left,ast.Name)
                    and index.left.id==row and isinstance(index.right,ast.Constant) and index.right.value==1):
                sites.append(('previous_dp_row',sub.lineno,(row,),index,row))
            for guard in ast.walk(loop):
                if not (isinstance(guard,ast.Compare) and isinstance(guard.left,ast.Name)
                        and guard.left.id==sub.targets[0].id and len(guard.ops)==1
                        and isinstance(guard.ops[0],ast.NotEq) and isinstance(guard.comparators[0],ast.Name)):
                    continue
                sentinel=guard.comparators[0].id
                initialized=any(isinstance(x,ast.ListComp) and isinstance(x.elt,ast.BinOp)
                                and isinstance(x.elt.op,ast.Mult) and isinstance(x.elt.left,ast.List)
                                and len(x.elt.left.elts)==1 and isinstance(x.elt.left.elts[0],ast.Name)
                                and x.elt.left.elts[0].id==sentinel
                                for assign in assignments if isinstance(assign.targets[0],ast.Name)
                                and assign.targets[0].id==table for x in ast.walk(assign.value))
                if not initialized:
                    continue
                for assign in assignments:
                    val=assign.value
                    if (isinstance(assign.targets[0],ast.Name) and assign.targets[0].id==sentinel
                            and isinstance(val,ast.Call) and isinstance(val.func,ast.Name) and val.func.id=='float'
                            and len(val.args)==1 and not val.keywords and isinstance(val.args[0],ast.Constant)
                            and val.args[0].value in ('inf','+inf','Infinity')):
                        entry=('maximize_positive_infinity',guard.lineno,(best,sentinel),val,"float('-inf')")
                        if entry not in sites:
                            sites.append(entry)
    return sites
