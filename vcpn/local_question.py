"""Ask a local model through this project's already approved, metered relay."""
from http.client import HTTPConnection, HTTPException
import json

from .progress import unique_keys
from .relay_frames import decode


def _session(service, engine):
    with service.lock:
        service._ensure()
        session = service.devices.sessions.get(engine) if isinstance(engine, str) else None
        if not session or session['protocol'] not in ('ollama', 'openai'):
            raise ValueError('Connect a local engine first.')
        return session


def _request(service, engine, session, path, packet=None):
    conn = HTTPConnection('127.0.0.1', session['relay'].port, timeout=5)
    try:
        # Pin the connection before releasing the lock. Generation must not
        # prevent status updates, shutdown or a change of the selected engine.
        with service.lock:
            service._ensure()
            if service.devices.sessions.get(engine) is not session:
                raise ValueError
            conn.connect()
        headers = {'Authorization': 'Bearer ' + session['key']}
        if packet is None:
            conn.request('GET', path, headers=headers)
        else:
            conn.sock.settimeout(None)
            headers['Content-Type'] = 'application/json'
            conn.request('POST', path, json.dumps(packet).encode(), headers)
        with conn.getresponse() as response:
            if response.status != 200:
                raise ValueError
            data = json.loads(response.read().decode(), object_pairs_hook=unique_keys)
            if not isinstance(data, dict) or data.get('error'):
                raise ValueError
        if _session(service, engine) is not session:
            raise ValueError
        return data
    except (OSError, HTTPException, ValueError, RecursionError):
        # Never echo upstream errors, request contents or credentials.
        raise ValueError('Local engine unavailable. Check the connection and model.') from None
    finally:
        conn.close()


def _catalog(service, engine, session):
    ollama = session['protocol'] == 'ollama'
    route = '/api/tags' if ollama else '/v1/models'
    rows = _request(service, engine, session, route).get('models' if ollama else 'data')
    if not isinstance(rows, list):
        raise ValueError('Could not read the local model list.')
    names = {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        name = (row.get('name') or row.get('model')) if ollama else row.get('id')
        if not isinstance(name, str) or not name.strip() or not name.isprintable():
            continue
        try:
            # Apply the relay's local-only checks to both the ID and metadata.
            decode(json.dumps(dict(row, name=name)).encode())
        except (ValueError, RecursionError):
            names[name] = False
        else:
            names.setdefault(name, True)
    return [name for name, local in names.items() if local]


def models(service, engine):
    return {'models': _catalog(service, engine, _session(service, engine))}


def ask(service, engine, model, prompt):
    """One explicit user message. No tools, history storage or automatic retry."""
    if not isinstance(prompt, str) or not prompt.strip():
        raise ValueError('Enter a question.')
    session = _session(service, engine)
    if not isinstance(model, str) or model not in _catalog(service, engine, session):
        raise ValueError('Select an available local model.')
    packet = dict(model=model, messages=[dict(role='user', content=prompt)], stream=False)
    ollama = session['protocol'] == 'ollama'
    route = '/api/chat' if ollama else '/v1/chat/completions'
    data = _request(service, engine, session, route, packet)
    try:
        choice = data if ollama else data['choices'][0]
        answer = choice['message']['content']
        if not isinstance(answer, str) or not answer.strip():
            raise ValueError
        if ollama:
            complete = data.get('done') is True and data.get('done_reason') in (None, 'stop')
        else:
            complete = choice.get('finish_reason') == 'stop'
    except (KeyError, TypeError, ValueError, IndexError):
        raise ValueError('No text answer received. Check the model and try again.') from None
    return {'answer': answer, 'complete': complete}
