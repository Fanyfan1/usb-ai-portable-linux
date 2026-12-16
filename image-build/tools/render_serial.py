import sys, re

# Minimal ANSI/VT100 renderer for the installer serial log
path = sys.argv[1]
W, H = (int(sys.argv[2]), int(sys.argv[3])) if len(sys.argv) > 3 else (80, 25)
with open(path, 'rb') as f:
    data = f.read().decode('utf-8', 'replace')

grid = [[' '] * W for _ in range(H)]
r = c = 0
saved = (0, 0)
i = 0
n = len(data)
top = 0

def scroll():
    global grid
    grid = grid[1:] + [[' '] * W]

while i < n:
    ch = data[i]
    if ch == '\x1b':
        if i + 1 >= n:
            break
        nxt = data[i+1]
        if nxt == '[':
            m = re.match(r'\x1b\[([0-9;?]*)([A-Za-z])', data[i:])
            if not m:
                i += 1
                continue
            params = m.group(1)
            cmd = m.group(2)
            nums = [int(x) if x else 0 for x in params.replace('?', '').split(';')] if params.replace('?', '') else []
            if cmd in 'Hf':
                r = (nums[0] if len(nums) > 0 and nums[0] else 1) - 1
                c = (nums[1] if len(nums) > 1 and nums[1] else 1) - 1
            elif cmd == 'A':
                r = max(0, r - (nums[0] if nums and nums[0] else 1))
            elif cmd == 'B':
                r = min(H - 1, r + (nums[0] if nums and nums[0] else 1))
            elif cmd == 'C':
                c = min(W - 1, c + (nums[0] if nums and nums[0] else 1))
            elif cmd == 'D':
                c = max(0, c - (nums[0] if nums and nums[0] else 1))
            elif cmd == 'G':
                c = (nums[0] if nums and nums[0] else 1) - 1
            elif cmd == 'd':
                r = (nums[0] if nums and nums[0] else 1) - 1
            elif cmd == 'J':
                mode = nums[0] if nums else 0
                if mode in (2, 3):
                    grid = [[' '] * W for _ in range(H)]
                elif mode == 0:
                    for cc in range(c, W): grid[r][cc] = ' '
                    for rr in range(r + 1, H): grid[rr] = [' '] * W
            elif cmd == 'K':
                mode = nums[0] if nums else 0
                if mode == 0:
                    for cc in range(c, W): grid[r][cc] = ' '
                elif mode == 2:
                    grid[r] = [' '] * W
            # ignore m (colors), h/l (modes), r (scroll region), etc.
            i += len(m.group(0))
            continue
        elif nxt == '7':
            saved = (r, c); i += 2; continue
        elif nxt == '8':
            r, c = saved; i += 2; continue
        elif nxt == '(':
            i += 3; continue
        elif nxt == 'c':
            grid = [[' '] * W for _ in range(H)]; r = c = 0; i += 2; continue
        elif nxt == 'M':
            r = max(0, r - 1); i += 2; continue
        elif nxt == 'D':
            r += 1; i += 2; continue
        else:
            i += 2; continue
    elif ch == '\r':
        c = 0; i += 1; continue
    elif ch == '\n':
        r += 1
        if r >= H:
            r = H - 1; scroll()
        i += 1; continue
    elif ch == '\b':
        c = max(0, c - 1); i += 1; continue
    elif ch == '\t':
        c = min(W - 1, (c // 8 + 1) * 8); i += 1; continue
    elif ch == '\x07' or ch == '\x0e' or ch == '\x0f':
        i += 1; continue
    else:
        if 0 <= r < H and 0 <= c < W:
            grid[r][c] = ch if ch >= ' ' else ' '
        c += 1
        if c >= W:
            c = W - 1
        i += 1

tr = str.maketrans({'l': '+', 'q': '-', 'k': '+', 'x': '|', 'm': '+', 'j': '+', 't': '+', 'u': '+', 'w': '+', 'n': '+', 'v': '+'})
for row in grid:
    line = ''.join(row).translate(tr).rstrip()
    print(line)
