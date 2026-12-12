"""画 JsonSound 图标：与 JsonCut 配套设计，白色圆角卡片 + 深色大括号 { } + 中央声波音频条 + 蓝色星芒"""
from pathlib import Path
from PIL import Image, ImageDraw

S = 2  # 2x 超采样抗锯齿
N = 1024 * S


def bezier(pts, steps=40):
    out = []
    for i in range(steps + 1):
        t = i / steps
        u = 1 - t
        x = u**3 * pts[0][0] + 3 * u**2 * t * pts[1][0] + 3 * u * t**2 * pts[2][0] + t**3 * pts[3][0]
        y = u**3 * pts[0][1] + 3 * u**2 * t * pts[1][1] + 3 * u * t**2 * pts[2][1] + t**3 * pts[3][1]
        out.append((x, y))
    return out


def draw_thick_curve(draw, pts, width, color):
    r = width / 2
    for i in range(len(pts) - 1):
        draw.line([pts[i], pts[i + 1]], fill=color, width=int(width))
    for x, y in pts:
        draw.ellipse((x - r, y - r, x + r, y + r), fill=color)


def brace_points(left=True):
    """生成平滑的大括号中心线点集（参照 JsonCut 比例）"""
    # 以左括号 { 为基准，右括号水平镜像
    cx = 235 * S
    top_y, mid_y, bot_y = 260 * S, 512 * S, 764 * S
    tip_x, end_x = 152 * S, 272 * S
    p1 = bezier([(end_x, top_y), (cx - 18 * S, top_y), (cx - 42 * S, top_y + 26 * S), (cx - 42 * S, top_y + 92 * S)], 32)
    p2 = [(cx - 42 * S, top_y + 92 * S), (cx - 42 * S, mid_y - 78 * S)]
    p3 = bezier([(cx - 42 * S, mid_y - 78 * S), (cx - 42 * S, mid_y - 24 * S), (cx - 58 * S, mid_y - 4 * S), (tip_x, mid_y)], 32)
    p4 = bezier([(tip_x, mid_y), (cx - 58 * S, mid_y + 4 * S), (cx - 42 * S, mid_y + 24 * S), (cx - 42 * S, mid_y + 78 * S)], 32)
    p5 = [(cx - 42 * S, mid_y + 78 * S), (cx - 42 * S, bot_y - 92 * S)]
    p6 = bezier([(cx - 42 * S, bot_y - 92 * S), (cx - 42 * S, bot_y - 26 * S), (cx - 18 * S, bot_y), (end_x, bot_y)], 32)
    pts = p1 + p2 + p3 + p4 + p5 + p6
    if not left:
        pts = [(N - x, y) for x, y in pts]
    return pts


def draw_star(draw, cx, cy, r_out, r_in, color):
    pts = [
        (cx, cy - r_out), (cx + r_in, cy - r_in),
        (cx + r_out, cy), (cx + r_in, cy + r_in),
        (cx, cy + r_out), (cx - r_in, cy + r_in),
        (cx - r_out, cy), (cx - r_in, cy - r_in),
    ]
    draw.polygon(pts, fill=color)


# 1. 柔和白灰渐变底 + 浅灰圆角边框（与 JsonCut 完全配套）
bg = Image.new('RGBA', (N, N), (0, 0, 0, 0))
grad = Image.new('RGBA', (N, N))
gd = ImageDraw.Draw(grad)
for y in range(N):
    t = y / (N - 1)
    r = int(255 - 15 * t)
    g = int(255 - 12 * t)
    b = int(255 - 8 * t)
    gd.line([(0, y), (N, y)], fill=(r, g, b, 255))

mask = Image.new('L', (N, N), 0)
md = ImageDraw.Draw(mask)
pad, rad = 44 * S, 224 * S
md.rounded_rectangle((pad, pad, N - pad, N - pad), rad, fill=255)
bg.paste(grad, (0, 0), mask)

d = ImageDraw.Draw(bg)
d.rounded_rectangle((pad, pad, N - pad, N - pad), rad, outline=(214, 221, 229, 255), width=8 * S)

# 2. 左右大括号 { }
DARK = (24, 34, 48, 255)
draw_thick_curve(d, brace_points(True), 38 * S, DARK)
draw_thick_curve(d, brace_points(False), 38 * S, DARK)

# 3. 中央声波音频条（对称 5 条：柔和灰蓝 + 中心标志性珊瑚红）
bars = [
    (-196, 176, (204, 213, 223, 255)),
    (-98,  324, (152, 166, 181, 255)),
    (0,    488, (239, 62, 54, 255)),
    (98,   324, (152, 166, 181, 255)),
    (196,  176, (204, 213, 223, 255)),
]
bw = 54 * S
cy = 512 * S
for dx, bh, col in bars:
    cx = 512 * S + dx * S
    h2 = (bh * S) // 2
    d.rounded_rectangle((cx - bw // 2, cy - h2, cx + bw // 2, cy + h2), bw // 2, fill=col)

# 4. 右上角蓝色四芒星（与 JsonCut 呼应）
draw_star(d, 640 * S, 278 * S, 46 * S, 15 * S, (29, 99, 235, 255))

final = bg.resize((1024, 1024), Image.Resampling.LANCZOS)
ico_path = Path(__file__).with_name('JsonSound.ico')
final.save(ico_path, sizes=[(s, s) for s in (16, 20, 24, 32, 40, 48, 64, 128, 256)])
