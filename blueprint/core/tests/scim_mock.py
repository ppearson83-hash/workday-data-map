"""A SCIM 2.0 directory small enough to read, for tests (HR-009): /Users with create, replace, read, a filter on
externalId or userName, and paging (RFC 7644 sections 3.3, 3.4.2, 3.5.1). It runs in this process on a loopback port.
`fail_next` makes the next N requests answer 503, and `calls` records (method, path, status) for every request.
"""
import json, re, threading, urllib.parse, uuid
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

TOKEN = 'test-double-token'
LIST = 'urn:ietf:params:scim:api:messages:2.0:ListResponse'
ERROR = 'urn:ietf:params:scim:api:messages:2.0:Error'


class Directory:
    def __init__(self):
        self.users, self.calls, self.fail_next, self.lock = {}, [], 0, threading.Lock()
        directory = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def answer(self, status, body=None):
                directory.calls.append((self.command, self.path.split('?')[0], status))
                raw = json.dumps(body).encode() if body is not None else b''
                self.send_response(status)
                self.send_header('Content-Type', 'application/scim+json')
                self.send_header('Content-Length', str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def error(self, status, detail, scim_type=None):
                self.answer(status, {'schemas': [ERROR], 'status': str(status), 'detail': detail, **({'scimType': scim_type} if scim_type else {})})

            def handle_one(self):
                with directory.lock:
                    n = int(self.headers.get('Content-Length') or 0)
                    body = json.loads(self.rfile.read(n)) if n else None
                    if self.headers.get('Authorization') != f'Bearer {TOKEN}':
                        return self.error(401, 'no bearer token')
                    if directory.fail_next > 0:
                        directory.fail_next -= 1
                        return self.error(503, 'the directory is busy')
                    url = urllib.parse.urlsplit(self.path)
                    q = urllib.parse.parse_qs(url.query)
                    m = re.fullmatch(r'/Users(?:/([^/]+))?', url.path)
                    if not m:
                        return self.error(404, 'no such endpoint')
                    uid = urllib.parse.unquote(m.group(1)) if m.group(1) else None
                    if self.command == 'GET' and uid is None:
                        found = list(directory.users.values())
                        if 'filter' in q:
                            f = re.fullmatch(r'(externalId|userName) eq "((?:[^"\\]|\\.)*)"', q['filter'][0])
                            if not f:
                                return self.error(400, 'filter not supported', 'invalidFilter')
                            want = re.sub(r'\\(.)', r'\1', f.group(2))
                            found = [u for u in found if u.get(f.group(1)) == want]
                        start, count = int(q.get('startIndex', ['1'])[0]), int(q.get('count', ['100'])[0])
                        page = found[start - 1:start - 1 + count]
                        return self.answer(200, {'schemas': [LIST], 'totalResults': len(found), 'startIndex': start,
                                                 'itemsPerPage': len(page), 'Resources': page})
                    if self.command == 'GET':
                        return self.answer(200, directory.users[uid]) if uid in directory.users else self.error(404, 'no such user')
                    if not isinstance(body, dict) or not body.get('userName') or 'schemas' not in body:
                        return self.error(400, 'userName and schemas are required', 'invalidValue')
                    clash = [u for u in directory.users.values() if u['userName'] == body['userName'] and u['id'] != uid]
                    if clash:
                        return self.error(409, 'userName is taken', 'uniqueness')
                    if self.command == 'POST' and uid is None:
                        new = {**body, 'id': uuid.uuid4().hex, 'meta': {'resourceType': 'User'}}
                        directory.users[new['id']] = new
                        return self.answer(201, new)
                    if self.command == 'PUT' and uid in directory.users:
                        directory.users[uid] = {**body, 'id': uid, 'meta': {'resourceType': 'User'}}
                        return self.answer(200, directory.users[uid])
                    return self.error(404, 'no such user')
            do_GET = do_POST = do_PUT = handle_one

        self.server = ThreadingHTTPServer(('127.0.0.1', 0), Handler)
        self.url = f'http://127.0.0.1:{self.server.server_address[1]}/scim/v2'
        # The handler matches paths from /Users, so strip the mount point the client is given.
        prefix = '/scim/v2'
        inner = Handler.handle_one

        def mounted(h):
            if h.path.startswith(prefix):
                h.path = h.path[len(prefix):]
            return inner(h)
        Handler.do_GET = Handler.do_POST = Handler.do_PUT = mounted
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def by_external_id(self, external_id):
        return next((u for u in self.users.values() if u.get('externalId') == external_id), None)

    def add(self, **user):
        u = {'schemas': ['urn:ietf:params:scim:schemas:core:2.0:User'], 'active': True, **user, 'id': uuid.uuid4().hex}
        self.users[u['id']] = u
        return u

    def close(self):
        self.server.shutdown()
        self.server.server_close()
