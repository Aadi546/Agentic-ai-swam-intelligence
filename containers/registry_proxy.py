"""Credential-free registry-only CONNECT proxy, isolated from build clients' network."""
import ipaddress
import select
import socket
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

HOSTS = {'registry.npmjs.org', 'registry.yarnpkg.com', 'pypi.org', 'files.pythonhosted.org'}


class Proxy(BaseHTTPRequestHandler):
    def do_CONNECT(self):
        host, separator, port = self.path.partition(':')
        if not separator or host not in HOSTS or port != '443':
            self.send_error(403, 'Registry host is not allowed')
            return
        try:
            addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
            if not addresses or any(not ipaddress.ip_address(item[4][0]).is_global for item in addresses):
                raise ValueError('Non-public registry address')
            remote = None
            for family, kind, protocol, _, address in sorted(addresses, key=lambda item: item[0] != socket.AF_INET):
                candidate = socket.socket(family, kind, protocol)
                candidate.settimeout(15)
                try:
                    candidate.connect(address)
                    remote = candidate
                    break
                except OSError:
                    candidate.close()
            if remote is None:
                raise OSError('No reachable registry address')
            with remote:
                self.send_response(200)
                self.end_headers()
                peers = [self.connection, remote]
                while True:
                    ready, _, _ = select.select(peers, [], [], 60)
                    if not ready:
                        break
                    for source in ready:
                        data = source.recv(65536)
                        if not data:
                            return
                        (remote if source is self.connection else self.connection).sendall(data)
        except (OSError, ValueError) as exc:
            print('Registry connection failed:', host, type(exc).__name__, flush=True)
            return

    def do_GET(self):
        self.send_error(403, 'HTTPS registry requests only')

    def log_message(self, *args):
        pass


if __name__ == '__main__':
    ThreadingHTTPServer(('0.0.0.0', 3128), Proxy).serve_forever()
