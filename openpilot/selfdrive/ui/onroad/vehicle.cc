// Tiny depth-buffered mesh renderer for the existing CPU Raylib backend.
// Model coordinates are metres: +x right, +y forward, +z up. No GL context.
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <initializer_list>
#include <iterator>
#include <vector>

namespace {
constexpr float pi = 3.14159265f;
struct Point {
  float x, y, z;
  Point operator+(Point b) const { return {x + b.x, y + b.y, z + b.z}; }
  Point operator-(Point b) const { return {x - b.x, y - b.y, z - b.z}; }
  Point operator*(float a) const { return {x * a, y * a, z * a}; }
};

Point rgb(int col) { return {float(col >> 16), float((col >> 8) & 255), float(col & 255)}; }
float square(float x) { return x * x; }
float sat(float x) { return std::clamp(x, 0.f, 1.f); }
uint8_t byte(float v) { return uint8_t(std::clamp(v, 0.f, 255.f)); }

struct Vertex {
  Point p, c;
};

struct Surface {
  int width, height;
  float scale, yaw, sn, cs;
  uint8_t *pixels;
  std::vector<float> depth;

  Surface(uint8_t *rgba, int w, int h, float angle)
      : width(w), height(h), scale(w / 3.86f), yaw(angle), sn(std::sin(yaw)), cs(std::cos(yaw)), pixels(rgba), depth(w * h, 0.f) {
    std::fill_n(pixels, 4 * w * h, uint8_t{});
  }

  Vertex project(Point p, Point c) const {
    constexpr float tilt = 0.239f, up = 0.97102f, focus = 9.5f;
    float x = cs * p.x - sn * (p.y - 1.23f), y = sn * p.x + cs * (p.y - 1.23f) + 1.23f;
    float inv = focus / (focus + up * y - tilt * p.z);
    return {{width * .5f + scale * x * inv, height * .85f + scale * (.17f - (up * p.z + tilt * y) * inv), inv}, c};
  }

  // Linear interpolation of reciprocal depth and pre-lit vertex colors.
  void triangle(Vertex a, Vertex b, Vertex c) {
    Point u = b.p - a.p, v = c.p - a.p, du = b.c - a.c, dv = c.c - a.c;
    float det = u.x * v.y - u.y * v.x;
    if (std::abs(det) < .001f) return;
    const int x0 = std::max(0, int(std::min({a.p.x, b.p.x, c.p.x})));
    const int x1 = std::min(width - 1, int(std::max({a.p.x, b.p.x, c.p.x})));
    const int y0 = std::max(0, int(std::min({a.p.y, b.p.y, c.p.y})));
    const int y1 = std::min(height - 1, int(std::max({a.p.y, b.p.y, c.p.y})));
    const float dx = v.y / det, dy = -v.x / det, ex = -u.y / det, ey = u.x / det;
    for (int j = y0; j <= y1; ++j) {
      float f = dx * (x0 + .5f - a.p.x) + dy * (j + .5f - a.p.y);
      float g = ex * (x0 + .5f - a.p.x) + ey * (j + .5f - a.p.y);
      for (int i = x0; i <= x1; ++i, f += dx, g += ex) {
        if (f < -.0001f || g < -.0001f || f + g > 1.0001f) continue;
        float z = a.p.z + u.z * f + v.z * g;
        int k = j * width + i;
        if (z < depth[k]) continue;
        depth[k] = z;
        Point col = a.c + du * f + dv * g;
        uint8_t *p = pixels + 4 * k;
        p[0] = byte(col.x);
        p[1] = byte(col.y);
        p[2] = byte(col.z);
        p[3] = 255;
      }
    }
  }
  void quad(Vertex a, Vertex b, Vertex c, Vertex d) {
    triangle(a, b, c);
    triangle(a, c, d);
  }
  void face(Point a, Point b, Point c, Point d, int col, int top = -1) {
    Point low = rgb(col), high = top < 0 ? low : rgb(top);
    quad(project(a, low), project(b, low), project(c, high), project(d, high));
  }

  // Translucent contact shadows below the tyres and chassis.
  void shadow(float x, float y, float rx, float ry, float strength) {
    Point p = project({x, y, 0}, {}).p;
    rx *= scale;
    ry *= scale;
    for (int j = std::max(0, int(p.y - ry)); j < std::min(height, int(p.y + ry + 1)); ++j) {
      for (int i = std::max(0, int(p.x - rx)); i < std::min(width, int(p.x + rx + 1)); ++i) {
        float t = sat(1 - square((i - p.x) / rx) - square((j - p.y) / ry));
        auto &alpha = pixels[4 * (j * width + i) + 3];
        alpha += byte((255 - alpha) * strength * t * t);
      }
    }
  }

  // Horizontal body sections join at a rounded shoulder and a convex tailgate.
  // The clear coat reflects a broad sky and narrow overhead light strips.
  struct Section {
    float z, w, back, front, radius;
    int color;
  };
  void shell(std::initializer_list<Section> rings, float cx = 0.f, float gloss = 1.f) {
    constexpr int steps = 12;
    std::array<Vertex, 4 * (steps + 1)> prev{}, row{};
    bool first = true;
    for (auto r : rings) {
      for (int side = 0; side < 4; ++side) {
        float x0 = (side == 0 || side == 3 ? 1 : -1) * (r.w - r.radius);
        float y0 = side < 2 ? r.front - r.radius : r.back + r.radius;
        for (int i = 0; i <= steps; ++i) {
          float a = (side + float(i) / steps) * pi * .5f;
          float nx = std::cos(a), ny = std::sin(a);
          float spec = sat(1 - std::abs(.47f - std::abs(nx + .18f * sn)) * 7.f);
          float light = 1 - .39f * std::abs(nx) - .14f * nx + .1f * ny - .04f * sn;
          Point c = rgb(r.color) * light + Point{47, 54, 63} * (spec * spec * gloss);
          row[side * (steps + 1) + i] = project({cx + x0 + nx * r.radius, y0 + ny * r.radius, r.z}, c);
        }
      }
      for (size_t k = 0; k < row.size(); ++k) {
        size_t n = (k + 1) % row.size();
        if (first)
          triangle(row[k], row[n], project({cx, (r.front + r.back) / 2, r.z}, rgb(r.color) * .45f));
        else
          quad(prev[k], prev[n], row[n], row[k]);
      }
      prev = row;
      first = false;
    }
    const auto &last = *std::prev(rings.end());
    for (auto &v : row) v.c = rgb(last.color) * (.93f + .12f * (v.p.y / height));
    Vertex center = project({cx, (last.front + last.back) / 2, last.z}, rgb(last.color) * .98f);
    for (size_t k = 0; k < row.size(); ++k) triangle(center, row[k], row[(k + 1) % row.size()]);
  }

  // Rear trim, light blades and inset panels, in the same camera as the body.
  void panel(float x, float y, float z, float w, float h, int low, int high = -1, float rake = 0.f) {
    face({x - w / 2, y, z}, {x + w / 2, y, z}, {x + w / 2, y + rake, z + h}, {x - w / 2, y + rake, z + h}, low, high);
  }

  void wheel(int side, float axle, float steer) {
    const float co = std::cos(steer), si = std::sin(steer);
    auto at = [&](float w, float radius, float angle) {
      float y = radius * std::cos(angle);
      return Point{side * (.851f + w * co) - y * si, axle + co * y + side * w * si, .369f + radius * std::sin(angle)};
    };
    for (int i = 0; i < 36; ++i) {
      float a = i * pi / 18, b = (i + 1) * pi / 18;
      auto rim = [&](float w, float r, float w2, float r2, int color) {
        face(at(w, r, a), at(w, r, b), at(w2, r2, b), at(w2, r2, a), color);
      };
      rim(-.128f, .369f, .108f, .369f, i % 2 ? 0x11141a : 0x161a21);
      rim(.108f, .369f, .138f, .339f, 0x292d33);
      rim(.138f, .339f, .14f, .249f, 0x12161e);
      rim(.14f, .249f, .142f, .228f, 0xa3acb6);
      rim(.142f, .228f, .142f, .06f, i % 3 ? 0x20232b : 0x909ba7);
      rim(.142f, .06f, .144f, 0, 0x454e59);
    }
    for (int i = 0; i < 20; ++i) {
      float a = i * pi / 20, b = (i + 1) * pi / 20;
      face(at(.156f, .39f, a), at(.156f, .39f, b), at(.15f, .471f, b), at(.15f, .471f, a), 0x171e29, 0x333c49);
    }
  }

  void draw(float steer, bool brake, bool left, bool right, bool traffic) {
    shadow(0, 1.3f, 1.80f, .78f, .82f);
    shadow(0, .80f, 1.40f, .42f, .95f);
    for (int side : {-1, 1}) {
      shadow(side * .81f, .87f, .41f, .15f, 1);
    }
    // Lower valance, wheel arches and beltline.
    shell({{.29f, .829f, .066f, 4.48f, .12f, 0x060911},
           {.302f, .928f, -.028f, 4.57f, .18f, 0x191f29},
           {.401f, .955f, -.062f, 4.59f, .21f, 0x131a25},
           {.439f, .958f, -.066f, 4.59f, .21f, 0x354151},
           {.512f, .95f, -.058f, 4.58f, .19f, 0x4d5a67},
           {.536f, .941f, -.04f, 4.56f, .18f, 0x121923}});
    shell({{.524f, .943f, -.04f, 4.56f, .19f, 0x8797ab},
           {.551f, .95f, -.057f, 4.57f, .18f, 0xc2cfdf},
           {.579f, .954f, -.057f, 4.57f, .18f, 0xffffff},
           {.62f, .948f, -.018f, 4.54f, .17f, 0x9dafbe},
           {.632f, .939f, .007f, 4.53f, .16f, 0x586879},
           {.65f, .941f, -.004f, 4.53f, .16f, 0xd7e3f4},
           {.766f, .963f, -.01f, 4.56f, .17f, 0xf4f8ff},
           {.822f, .965f, -.014f, 4.57f, .175f, 0xf3f8ff},
           {.877f, .962f, .007f, 4.56f, .18f, 0xb4c0cd},
           {.91f, .96f, .012f, 4.56f, .18f, 0xd0ddec},
           {.964f, .95f, .019f, 4.50f, .18f, 0xf1f6ff},
           {1.027f, .94f, .026f, 4.40f, .175f, 0xffffff},
           {1.085f, .906f, .073f, 3.69f, .148f, 0xe4ecf6},
           {1.108f, .89f, .116f, 3.46f, .14f, 0x778595}});
    for (int side : {-1, 1}) {
      wheel(side, .87f, 0);
      wheel(side, 3.63f, steer);
    }
    // Glasshouse. Slanted reflections move with the orbiting view.
    shell({{1.09f, .891f, .098f, 3.46f, .135f, 0x10161e},
           {1.118f, .885f, .104f, 3.4f, .135f, 0x232b37},
           {1.13f, .874f, .11f, 3.37f, .129f, 0x070c13},
           {1.205f, .855f, .142f, 3.24f, .129f, 0x121c29},
           {1.43f, .803f, .256f, 2.91f, .127f, 0x2c425b},
           {1.545f, .773f, .322f, 2.8f, .124f, 0x4b6582},
           {1.579f, .767f, .342f, 2.75f, .12f, 0x192432},
           {1.615f, .759f, .35f, 2.71f, .114f, 0x080c12}},
          0, .48f);
    float x = .28f * sn;
    face({-.61f + x, .115f, 1.175f}, {-.18f + x, .115f, 1.175f}, {.24f + x, .312f, 1.538f}, {-.37f + x, .312f, 1.538f}, 0x16222f,
         0x425671);
    for (int i = 0; i < 7; ++i) panel(0, .139f + i * .023f, 1.222f + i * .044f, 1.31f, .004f, 0x233346);
    panel(.047f, .101f, 1.166f, .60f, .019f, 0x060c13, 0x202937);
    panel(-.207f, .087f, 1.147f, .097f, .046f, 0x0c131b, 0x303a43);
    // Floating roof, panoramic insert and spoiler.
    shell({{1.60f, .762f, .30f, 2.75f, .12f, 0x1c2532},
           {1.64f, .753f, .29f, 2.73f, .13f, 0xf0f6ff},
           {1.673f, .697f, .37f, 2.69f, .13f, 0xffffff},
           {1.687f, .618f, .53f, 2.61f, .14f, 0xc9d9e8}});
    shell({{1.687f, .565f, .72f, 2.5f, .09f, 0x223147}, {1.696f, .559f, .73f, 2.49f, .09f, 0x46576d}});
    shell({{1.544f, .741f, .179f, .442f, .057f, 0x080d15},
           {1.582f, .774f, .136f, .459f, .075f, 0x172130},
           {1.607f, .776f, .127f, .49f, .08f, 0x93a5b5},
           {1.641f, .746f, .16f, .55f, .09f, 0xffffff},
           {1.663f, .694f, .252f, .586f, .10f, 0xd8e1ee}});
    panel(0, .111f, 1.568f, .643f, .031f, brake ? 0xff2920 : 0x670e17, brake ? 0xff9574 : 0xad1724);
    shell({{1.69f, .044f, .52f, .826f, .035f, 0x263041}, {1.756f, .018f, .536f, .64f, .011f, 0x52637a}});
    for (int s : {-1, 1}) {
      const float side = float(s);
      shell({{1.67f, .035f, .504f, 2.48f, .03f, 0x111824},
             {1.705f, .032f, .59f, 2.4f, .03f, 0x263447},
             {1.724f, .024f, .63f, 2.31f, .02f, 0xb7c7d9}},
            side * .675f);
      for (float y : {.42f, 1.14f, 2.05f}) {
        face({side * .887f, y, 1.117f}, {side * .887f, y + .094f, 1.117f}, {side * .766f, y + .176f, 1.594f},
             {side * .766f, y + .08f, 1.594f}, 0x090f17, 0x17212d);
      }
      for (float y : {1.22f, 2.24f}) {
        face({side * .949f, y, .99f}, {side * .949f, y + .18f, .99f}, {side * .948f, y + .18f, 1.013f}, {side * .948f, y, 1.013f},
             0x263242, 0xe1f4ff);
      }
      // Mirror arms and cap.
      shell({{1.075f, .115f, 2.675f, 2.78f, .037f, 0x080c12}, {1.154f, .098f, 2.677f, 2.78f, .04f, 0x182431}}, side * .941f);
      shell({{1.126f, .101f, 2.569f, 2.754f, .059f, 0x161d27},
             {1.171f, .14f, 2.54f, 2.82f, .084f, 0x354457},
             {1.222f, .134f, 2.558f, 2.82f, .094f, 0xe5f1ff},
             {1.248f, .087f, 2.589f, 2.756f, .058f, 0xffffff}},
            side * 1.035f);
    }
    // Recessed trapezoid between the stamped tailgate shoulders.
    face({-.415f, -.026f, .662f}, {.415f, -.026f, .662f}, {.48f, -.027f, .832f}, {-.48f, -.027f, .832f}, 0xd1dce6, 0x8e9ba9);
    for (float side : {-1.f, 1.f}) {
      face({side * .415f, -.026f, .662f}, {side * .46f, -.02f, .662f}, {side * .52f, -.017f, .833f}, {side * .48f, -.027f, .832f},
           0xd0dae6, 0xfbffff);
      face({side * .46f, -.032f, .832f}, {side * .52f, -.032f, .832f}, {side * .69f, -.032f, .877f}, {side * .64f, -.032f, .877f},
           0x9cabb9, 0xe1ecf3);
    }
    panel(0, -.028f, .832f, .96f, .012f, 0xa3b0c0, 0xe5f2ff);
    // Bumper insert, diffuser and tailgate shut lines.
    face({-.564f, -.079f, .302f}, {.564f, -.079f, .302f}, {.47f, -.078f, .45f}, {-.47f, -.078f, .45f}, 0x586574, 0xe0ebf7);
    panel(0, -.085f, .38f, 1.127f, .016f, 0xf0f5ff);
    for (int n = -4; n <= 4; ++n) panel(n * .116f, -.088f, .3f, .015f, .065f, 0x1a2430, 0x485261);
    panel(0, -.017f, .637f, 1.482f, .011f, 0x3e4b5b);
    panel(0, -.023f, .894f, 1.498f, .019f, 0x6a7788, 0x2e3b4b);
    panel(0, -.027f, .912f, 1.548f, .123f, 0x0b101a, 0x263346);
    panel(0, -.038f, 1.027f, 1.531f, .011f, 0x8998ab);
    panel(0, -.029f, .921f, 1.465f, .012f, 0x060a0d);
    for (int side : {-1, 1}) {
      float s = float(side);
      panel(s * .734f, -.083f, .351f, .225f, .068f, 0x858e9b, 0x475567);
      panel(s * .734f, -.089f, .365f, .189f, .043f, 0x070e16);
      panel(s * .754f, -.081f, .473f, .196f, .027f, 0x7f1018, 0xe51b2b);
      panel(s * .689f, -.028f, .643f, .011f, .257f, 0x4b5561);
      panel(s * .707f, -.045f, .881f, .322f, .165f, 0x210e1c, 0x2a1c2e);
      face({s * .864f, -.045f, .881f}, {s * .985f, .13f, .892f}, {s * .975f, .134f, 1.031f}, {s * .864f, -.045f, 1.046f}, 0x400f19,
           0x9c1221);
      face({s * .985f, .13f, .892f}, {s * .957f, .41f, .938f}, {s * .952f, .39f, 1.028f}, {s * .975f, .134f, 1.031f}, 0x2a101f,
           0x87162c);
      int led = traffic ? 0x671f2c : (brake ? 0xff4a32 : 0xfd1227);
      int hot = traffic ? 0x823645 : (brake ? 0xffdb9e : 0xff574c);
      int signal = (side < 0 ? left : right) ? 0xffab0e : led;
      face({s * .864f, -.05f, .989f}, {s * .985f, .128f, .989f}, {s * .985f, .128f, 1.018f}, {s * .864f, -.05f, 1.018f}, led, hot);
      panel(s * .62f, -.052f, .987f, .48f, .034f, 0xb40819, led);
      panel(s * .619f, -.057f, 1.01f, .482f, .012f, hot);
      for (int n = 0; n < 3; ++n) {
        float px = s * (.81f - n * .084f);
        face({px - s * .038f, -.056f, .923f}, {px + s * .015f, -.056f, .923f}, {px + s * .044f, -.056f, .982f},
             {px - s * .009f, -.056f, .982f}, led, hot);
      }
      panel(s * .706f, -.059f, .898f, .303f, .019f, signal);
      if (side < 0 ? left : right) panel(s * .716f, -.063f, .904f, .287f, .047f, 0xff8204, 0xffea76);
      if (brake) panel(s * .71f, -.06f, .943f, .272f, .041f, 0xff160b, 0xffb94b);
      if (!traffic) panel(s * .243f, -.049f, .971f, .188f, .01f, 0xbcc9d9);
    }
    panel(0, -.061f, .949f, .15f, .049f, 0x8c9eb5, 0xf6fbff);
    panel(0, -.068f, .959f, .122f, .028f, 0x101e2b);
    panel(0, -.03f, .677f, .459f, .143f, 0x778394, 0x223141);
    panel(0, -.036f, .69f, .428f, .116f, 0x142537, 0x213347);
    // Small recessed wordmark. No registration plate from the source footage.
    if (!traffic) {
      const int letters[] = {0x72a7, 0x5bed, 0x6ba4, 0x7497, 0x4927, 0x7b6f, 0x7492};
      for (int i = 0; i < 7; ++i)
        for (int bit = 0; bit < 15; ++bit)
          if (letters[i] & (1 << (14 - bit)))
            panel((i * 4 + bit % 3 - 13) * .013f, -.041f, .78f - (bit / 3) * .016f, .013f, .016f, 0xe1eff9);
    }
  }
};
}  // namespace

extern "C" void render_vehicle(uint8_t *rgba, int width, int height, float yaw, float steer, int lights) {
  if (!rgba || width <= 0 || height <= 0 || width > 1536 || height > 1024 || !std::isfinite(yaw) || !std::isfinite(steer)) return;
  Surface surface(rgba, width, height, std::clamp(yaw, -.45f, .45f));
  surface.draw(std::clamp(steer, -.6f, .6f), lights & 1, lights & 2, lights & 4, lights & 8);
}
