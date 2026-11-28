import math
from PIL import Image, ImageDraw, ImageFilter
S = 2048
def lerp(a, b, t): return tuple(int(a[i] + (b[i]-a[i])*t) for i in range(len(a)))
# 배경: 왼쪽 위 (26,105,172) → 오른쪽 아래 (12,47,82)
bg = Image.new('RGBA', (S, S))
px = bg.load()
c1, c2 = (28, 110, 178), (11, 44, 78)
for y in range(S):
    for x in range(0, S, 4):
        t = min(1, max(0, (x + y) / (2*S)))
        c = lerp(c1, c2, t) + (255,)
        for k in range(4): px[x+k, y] = c
mask = Image.new('L', (S, S), 0)
ImageDraw.Draw(mask).rounded_rectangle([0, 0, S-1, S-1], radius=int(S*0.215), fill=255)
img = Image.new('RGBA', (S, S), (0,0,0,0))
img.paste(bg, (0, 0), mask)
# 스피커 본체 그림자
x0, y0, x1, y1 = int(S*0.29), int(S*0.15), int(S*0.71), int(S*0.80)
sh = Image.new('RGBA', (S, S), (0,0,0,0))
ImageDraw.Draw(sh).rounded_rectangle([x0+20, y0+50, x1+20, y1+50], radius=int(S*0.06), fill=(0, 20, 50, 110))
sh = sh.filter(ImageFilter.GaussianBlur(45))
img = Image.alpha_composite(img, sh)
d = ImageDraw.Draw(img)
# 본체 (흰색 → 아주 옅은 회청색 세로 그라데이션)
body = Image.new('RGBA', (S, S), (0,0,0,0))
bp = body.load()
for y in range(y0, y1+1):
    c = lerp((252, 253, 255), (236, 242, 248), (y-y0)/(y1-y0)) + (255,)
    for x in range(x0, x1+1): bp[x, y] = c
bm = Image.new('L', (S, S), 0)
ImageDraw.Draw(bm).rounded_rectangle([x0, y0, x1, y1], radius=int(S*0.06), fill=255)
img.paste(body, (0, 0), bm)
d = ImageDraw.Draw(img)
cx = S//2
def circ(cx, cy, r, fill): d.ellipse([cx-r, cy-r, cx+r, cy+r], fill=fill)
# 트위터
circ(cx, int(S*0.285), int(S*0.075), (207, 217, 230, 255))
circ(cx, int(S*0.285), int(S*0.040), (255, 213, 79, 255))
# 우퍼
circ(cx, int(S*0.565), int(S*0.150), (207, 217, 230, 255))
circ(cx, int(S*0.565), int(S*0.110), (186, 200, 218, 255))
circ(cx, int(S*0.565), int(S*0.045), (232, 238, 245, 255))
# 파도 선 (왼쪽 하늘색 → 오른쪽 파랑), Wave PDF와 같은 모양
wave = Image.new('RGBA', (S, S), (0,0,0,0))
wd = ImageDraw.Draw(wave)
xs0, xs1 = int(S*0.17), int(S*0.83)
base, amp = int(S*0.745), int(S*0.055)
w = int(S*0.062)
pts = []
N = 400
for i in range(N+1):
    t = i/N
    x = xs0 + (xs1-xs0)*t
    y = base - amp*math.sin(t*2*math.pi*1.05 + 0.25)
    pts.append((x, y, t))
for x, y, t in pts:
    col = lerp((38, 182, 246), (22, 100, 192), t) + (255,)
    wd.ellipse([x-w/2, y-w/2, x+w/2, y+w/2], fill=col)
wsh = Image.new('RGBA', (S, S), (0,0,0,0))
wsd = ImageDraw.Draw(wsh)
for x, y, t in pts:
    wsd.ellipse([x-w/2+10, y-w/2+30, x+w/2+10, y+w/2+30], fill=(0, 20, 50, 90))
wsh = wsh.filter(ImageFilter.GaussianBlur(30))
img = Image.alpha_composite(img, wsh)
img = Image.alpha_composite(img, wave)
img = Image.composite(img, Image.new('RGBA', (S, S), (0,0,0,0)), mask)
big = img.resize((512, 512), Image.LANCZOS)
big.save('soundwave-512.png')
img.resize((256, 256), Image.LANCZOS).save('soundwave.png')
img.resize((256, 256), Image.LANCZOS).save('soundwave.ico', sizes=[(16,16),(20,20),(24,24),(32,32),(40,40),(48,48),(64,64),(128,128),(256,256)])
print('ok')
