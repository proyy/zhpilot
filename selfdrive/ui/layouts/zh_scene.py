"""Bright animated road scene for the zhpilot big-screen hero.

Pure raylib primitives, driven by a time value so the home page feels alive:
perspective road, lane dashes flowing toward the ego car, a planned path,
radar rings/sweep and a top-view ego car. Big-UI only.
"""
import math
import pyray as rl


def _quad(a, b, c, d, col):
  rl.draw_triangle(a, b, c, col)
  rl.draw_triangle(a, c, d, col)


def _v(x, y):
  return rl.Vector2(x, y)


def draw_road_scene(rect, t):
  x, y, w, h = rect.x, rect.y, rect.width, rect.height
  cx = x + w * 0.5
  hor = y + h * 0.30
  bot = y + h

  rl.begin_scissor_mode(int(x), int(y), int(w), int(h))

  # ------------------------------------------------------------------ backdrop
  rl.draw_rectangle_rounded(rect, 0.06, 24, rl.Color(236, 247, 255, 255))
  # sun / horizon glow
  rl.draw_circle_gradient(_v(cx, hor + h * 0.04), w * 0.52,
                          rl.Color(255, 255, 255, 235), rl.Color(236, 247, 255, 0))
  # faint technical grid on the sky
  for i in range(1, 7):
    gx = x + w * i / 7
    rl.draw_line_ex(_v(gx, y + 20), _v(gx, hor), 1, rl.Color(0, 112, 243, 10))
  for i in range(1, 4):
    gy = y + (hor - y) * i / 4
    rl.draw_line_ex(_v(x + 20, gy), _v(x + w - 20, gy), 1, rl.Color(0, 112, 243, 8))

  # horizon line
  rl.draw_line_ex(_v(x + 26, hor), _v(x + w - 26, hor), 1.2, rl.Color(0, 112, 243, 55))

  # ------------------------------------------------------------------ road
  top_half = w * 0.05
  bot_half = w * 0.30
  road0 = _v(cx - top_half, hor)
  road1 = _v(cx + top_half, hor)
  road2 = _v(cx + bot_half, bot)
  road3 = _v(cx - bot_half, bot)
  _quad(road0, road1, road2, road3, rl.Color(217, 236, 252, 255))

  # boundaries
  rl.draw_line_ex(road0, road3, 2.5, rl.Color(0, 112, 243, 110))
  rl.draw_line_ex(road1, road2, 2.5, rl.Color(0, 112, 243, 110))

  # ------------------------------------------------------------------ flowing dashes (center line)
  phase = (t * 0.30) % 1.0
  N = 11
  for i in range(N):
    z = (i + phase) / N
    if z < 0.03:
      continue
    z2 = z + 0.055
    y0 = hor + (bot - hor) * (z ** 2.0)
    y1 = hor + (bot - hor) * (min(1.0, z2) ** 2.0)
    if y1 - y0 < 1.5:
      continue
    hw0 = 1.5 + 7.0 * z * z
    hw1 = 1.5 + 7.0 * (min(1.0, z2) ** 2.0)
    _quad(_v(cx - hw0, y0), _v(cx + hw0, y0), _v(cx + hw1, y1), _v(cx - hw1, y1),
          rl.Color(255, 255, 255, int(140 + 90 * z)))

  # lane separators (subtle, dashed too)
  for sx in (-1, 1):
    for i in range(N):
      z = (i + phase * 1.0 + 0.5) / N if False else (i + phase) / N
      if z < 0.05:
        continue
      z2 = z + 0.04
      y0 = hor + (bot - hor) * (z ** 2.0)
      y1 = hor + (bot - hor) * (min(1.0, z2) ** 2.0)
      if y1 - y0 < 1.2:
        continue
      ox0 = sx * (top_half + (bot_half - top_half) * z) * 0.55
      ox1 = sx * (top_half + (bot_half - top_half) * min(1.0, z2)) * 0.55
      hw0 = 0.8 + 3.0 * z * z
      hw1 = 0.8 + 3.0 * (min(1.0, z2) ** 2.0)
      _quad(_v(cx + ox0 - hw0, y0), _v(cx + ox0 + hw0, y0),
            _v(cx + ox1 + hw1, y1), _v(cx + ox1 - hw1, y1), rl.Color(255, 255, 255, 120))

  # ------------------------------------------------------------------ planned trajectory
  car_cy = y + h * 0.79
  car_h = h * 0.30
  car_w = car_h * 0.42
  front = car_cy - car_h * 0.50
  pts = []
  for i in range(26):
    z = i / 25.0
    yy = front - (front - hor) * z
    xx = cx + math.sin(z * math.pi * 1.1) * w * 0.035 * z
    pts.append(_v(xx, yy))
  for i in range(len(pts) - 1):
    wd = 6.0 * (1.0 - i / len(pts)) + 1.0
    rl.draw_line_ex(pts[i], pts[i + 1], wd, rl.Color(0, 112, 243, int(80 * (0.35 + 0.65 * (1.0 - i / len(pts))))))
  for i in range(len(pts) - 1):
    wd = 2.0 * (1.0 - i / len(pts)) + 0.6
    rl.draw_line_ex(pts[i], pts[i + 1], wd, rl.Color(0, 180, 255, int(170 * (0.3 + 0.7 * (1.0 - i / len(pts))))))

  # ------------------------------------------------------------------ radar rings + sweep
  for k, rr in enumerate((0.34, 0.46, 0.58)):
    rl.draw_circle_lines(int(cx), int(car_cy), int(h * rr), rl.Color(0, 112, 243, 26 - k * 7))
  angle = (t * 50.0) % 360.0
  rl.draw_ring(_v(cx, car_cy), h * 0.58 - 3, h * 0.58, angle, angle + 26, 24, rl.Color(0, 112, 243, 80))
  rl.draw_ring(_v(cx, car_cy), h * 0.34 - 2, h * 0.34, angle, angle + 26, 16, rl.Color(0, 112, 243, 100))

  # ------------------------------------------------------------------ ego car (top view)
  # shadow
  rl.draw_ellipse(int(cx), int(car_cy + car_h * 0.05), int(car_w * 0.78), int(car_h * 0.30),
                  rl.Color(12, 44, 74, 38))
  body = rl.Rectangle(cx - car_w / 2, car_cy - car_h / 2, car_w, car_h)
  rl.draw_rectangle_rounded(body, 0.36, 18, rl.Color(10, 29, 46, 255))
  # hood / roof plane
  rl.draw_rectangle_rounded(rl.Rectangle(cx - car_w * 0.39, car_cy - car_h * 0.31,
                                         car_w * 0.78, car_h * 0.62), 0.30, 12, rl.Color(21, 50, 76, 255))
  # windshield (front)
  rl.draw_rectangle_rounded(rl.Rectangle(cx - car_w * 0.31, car_cy - car_h * 0.30,
                                         car_w * 0.62, car_h * 0.15), 0.24, 8, rl.Color(150, 214, 246, 255))
  # rear glass
  rl.draw_rectangle_rounded(rl.Rectangle(cx - car_w * 0.27, car_cy + car_h * 0.16,
                                         car_w * 0.54, car_h * 0.10), 0.24, 8, rl.Color(120, 190, 230, 255))
  # wheels
  for dx in (-car_w * 0.50, car_w * 0.50):
    for dy in (-car_h * 0.27, car_h * 0.27):
      rl.draw_rectangle_rounded(rl.Rectangle(cx + dx - 5, car_cy + dy - 15, 10, 30), 0.4, 4,
                                rl.Color(6, 18, 30, 255))
  # head lights (front, up) and tail lights
  for dx in (-car_w * 0.30, car_w * 0.30):
    rl.draw_rectangle_rounded(rl.Rectangle(cx + dx - 6, car_cy - car_h * 0.49, 12, 6), 0.5, 4,
                              rl.Color(150, 232, 255, 255))
    rl.draw_rectangle_rounded(rl.Rectangle(cx + dx - 6, car_cy + car_h * 0.44, 12, 5), 0.5, 4,
                              rl.Color(255, 96, 110, 255))

  # ------------------------------------------------------------------ corner brackets
  bw, bh = 20, 20
  col = rl.Color(0, 112, 243, 90)
  for (ox, oy, sx, sy) in ((x + 20, y + 20, 1, 1), (x + w - 20, y + 20, -1, 1),
                           (x + 20, y + h - 20, 1, -1), (x + w - 20, y + h - 20, -1, -1)):
    rl.draw_line_ex(_v(ox, oy), _v(ox + sx * bw, oy), 2, col)
    rl.draw_line_ex(_v(ox, oy), _v(ox, oy + sy * bh), 2, col)

  rl.end_scissor_mode()
  # border
  rl.draw_rectangle_rounded_lines_ex(rect, 0.06, 24, 2, rl.Color(0, 112, 243, 40))