import http.server, socketserver, sys, os

root = os.path.abspath(sys.argv[1])
port = int(sys.argv[2]) if len(sys.argv) > 2 else 8000
os.chdir(root)

class H(http.server.SimpleHTTPRequestHandler):
    def log_message(self, fmt, *args):
        with open(os.path.join(root, 'access.log'), 'a', encoding='utf-8') as f:
            f.write("%s - %s\n" % (self.address_string(), fmt % args))

socketserver.ThreadingTCPServer.allow_reuse_address = True
with socketserver.ThreadingTCPServer(('127.0.0.1', port), H) as httpd:
    httpd.serve_forever()
