import socket, sys, time, os

port = int(sys.argv[1]) if len(sys.argv) > 1 else 4444
out = os.path.abspath(sys.argv[2] if len(sys.argv) > 2 else 'logs/screen.ppm')

s = socket.create_connection(('127.0.0.1', port), timeout=10)
time.sleep(0.3)
try:
    s.recv(65536)
except Exception:
    pass
s.sendall(b'screendump ' + out.replace('\\', '/').encode() + b'\n')
time.sleep(0.7)
s.settimeout(1)
try:
    while s.recv(65536):
        pass
except Exception:
    pass
s.close()
print('saved', out, os.path.exists(out))
