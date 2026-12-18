"""Durable, project-local history and disposable prompt projections.

Only explicit public project notes and approved plan modules are projected.
Never execute stored code. The cache is not a verifier or an inference KV cache.
"""
from . import core


def create(db):
    db.executescript("""
    CREATE TABLE memory_notes(id INTEGER PRIMARY KEY, scope TEXT NOT NULL,
        name TEXT NOT NULL, body TEXT NOT NULL, revision TEXT NOT NULL);
    CREATE TABLE memory_blobs(hash TEXT PRIMARY KEY, content BLOB NOT NULL);
    CREATE TABLE memory_versions(revision TEXT NOT NULL, path TEXT NOT NULL,
        hash TEXT NOT NULL, PRIMARY KEY(revision,path));
    CREATE TABLE active_context(slot INTEGER PRIMARY KEY CHECK(slot=1),
        key TEXT NOT NULL, payload TEXT NOT NULL, checksum TEXT NOT NULL);
    """)


def enabled(db):
    return db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='memory_notes'").fetchone() is not None


def archive(db, data, source):
    """Save only the plan's editable modules, deduplicated across revisions."""
    if core.revision(source) != data['revision']:
        raise core.VCPNError('memory snapshot revision mismatch')
    for path in sorted({n['file'] for n in data['plan']['nodes']}):
        body=source[path]
        sha=core.digest(body)
        db.execute('INSERT OR IGNORE INTO memory_blobs VALUES (?,?)',(sha,body))
        db.execute('INSERT OR IGNORE INTO memory_versions VALUES (?,?,?)',(data['revision'],path,sha))


def collect(db):
    return db.execute('DELETE FROM active_context').rowcount


def record(state, name, text, scope=''):
    """Append a decision. Replacement only changes the projection, never the log."""
    with state.writer():
        d=state.get()
        if not enabled(state.db):
            raise core.VCPNError('use a new candidate 3 capsule, legacy memory is read-only')
        if not name.strip() or not text.strip() or (scope and scope not in d['nodes']):
            raise core.VCPNError('nonempty memory key, text and valid node scope required')
        if d['pending'] or core.revision(state.snapshot())!=d['revision']:
            raise core.VCPNError('reconcile source before recording decisions')
        if name in ('objective','invariants'):
            raise core.VCPNError('changing the baseline requires a new plan and verification')
        with state.db:
            i=state.db.execute('INSERT INTO memory_notes(scope,name,body,revision) VALUES(?,?,?,?)',
                               (scope,name,text,d['revision'])).lastrowid
            state.save(d,'MEMORY_RECORDED',{'id':i,'scope':scope,'name':name,
                                           'sha256':core.digest(text),'evicted':collect(state.db)})
        return i


def active(db, data, node):
    """Global decisions plus those belonging to this node and its prerequisites."""
    if not enabled(db):
        return []
    nodes={n['id']:n for n in data['plan']['nodes']}
    scope={''}
    todo=[node['id']]
    while todo:
        key=todo.pop()
        if key not in scope:
            scope.add(key)
            todo.extend(nodes[key].get('depends',[]))
    return [dict(scope=s,name=k,text=t) for s,k,t in db.execute(
        'SELECT scope,name,body FROM memory_notes WHERE id IN '
        '(SELECT max(id) FROM memory_notes GROUP BY scope,name) ORDER BY scope,name') if s in scope]


def project(db, key, build):
    """Return a reconstructible read-only projection for the exact active binding."""
    if not enabled(db):
        return build(), 'legacy'
    key=core.digest(core.canon(key))
    row=db.execute('SELECT key,payload,checksum FROM active_context').fetchone()
    if row and row[0]==key and core.digest(row[1])==row[2]:
        return row[1], 'hit'
    value=build()
    with db:
        db.execute('INSERT OR REPLACE INTO active_context VALUES(1,?,?,?)',
                   (key,value,core.digest(value)))
    return value, 'refreshed' if row else 'created'


def recall(db, rev=None, path=None):
    if not enabled(db):
        raise core.VCPNError('legacy capsule has no project memory journal')
    if rev or path:
        if not rev or not path:
            raise core.VCPNError('specify both revision and file')
        row=db.execute('SELECT b.hash,b.content FROM memory_versions v JOIN memory_blobs b '
                       'ON v.hash=b.hash WHERE v.revision=? AND v.path=?',(rev,path)).fetchone()
        if not row or core.digest(row[1])!=row[0]:
            raise core.VCPNError('missing or corrupt archived source')
        return row[1].decode('utf-8')
    return dict(notes=[dict(id=i,scope=s,name=k,text=t,revision=r)
                       for i,s,k,t,r in db.execute('SELECT * FROM memory_notes ORDER BY id')],
                versions=[dict(revision=r,file=p,sha256=h)
                          for r,p,h in db.execute('SELECT * FROM memory_versions ORDER BY rowid')],
                active_cache=db.execute('SELECT count(*) FROM active_context').fetchone()[0])
