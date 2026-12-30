// Tiny depth-buffered mesh renderer for the existing CPU Raylib backend.
// Model coordinates are metres: +x right, +y forward, +z up. No GL context.
#include <algorithm>
#include <cmath>
#include <cstdint>
#include <vector>

namespace {

struct Point {
  float x, y, z;
  Point operator+(Point b) const { return {x + b.x, y + b.y, z + b.z}; }
  Point operator-(Point b) const { return {x - b.x, y - b.y, z - b.z}; }
  Point operator*(float a) const { return {x * a, y * a, z * a}; }
};

float square(float x) { return x * x; }
float sat(float x) { return std::clamp(x, 0.f, 1.f); }
uint8_t byte(float v) { return uint8_t(std::clamp(v, 0.f, 255.f)); }

struct Vertex {
  Point p, uv, normal, world;
};

struct Surface {
  int width, height;
  float scale, yaw, sn, cs;
  uint8_t *pixels;
  const uint8_t *paint;
  int lights;
  std::vector<float> depth;

  Surface(uint8_t *rgba, int w, int h, float angle, const uint8_t *tex, int flags)
      : width(w), height(h), scale(w / 3.86f), yaw(angle), sn(std::sin(yaw)), cs(std::cos(yaw)), pixels(rgba), paint(tex), lights(flags),
        depth(w * h, 0.f) {
    std::fill_n(pixels, 4 * w * h, uint8_t{});
  }

  Vertex project(Point p, Point uv, Point normal = {}) const {
    float tilt = (lights & 8) ? .24f : .435f;
    float up = (lights & 8) ? .97077f : .90043f;
    constexpr float focus = 10.6f;
    float x = cs * p.x - sn * (p.y - 1.23f), y = sn * p.x + cs * (p.y - 1.23f) + 1.23f;
    float inv = focus / (focus + up * y - tilt * p.z);
    return {{width * .5f + scale * x * inv, height * .85f + scale * (.36f - (up * p.z + tilt * y) * inv), inv}, uv, normal, p};
  }

  // Normalised to the same 1.96 m sprite width as passenger vehicles.
  // The scene scales the complete mesh to the estimated vehicle class.
  Point commercial_paint(Point p, Point normal) const {
    const bool bus = lights & 64;
    const float x = std::abs(p.x), y = p.y, z = p.z;
    if (z < .25f) return {21, 29, 38};
    if (z < .40f) return {46, 56, 68};
    float k = 166 + 46 * normal.z - 17 * normal.x + 16 * sat(z - 1.1f);
    if (y < .16f) {
      // Inset plate, lamp lenses and the bumper return at the corners.
      if (z < .52f) return {65, 78, 94};
      if (x < .18f && z > .54f && z < .663f) return {24, 34, 45};
      if (x > .72f && x < .916f && z > .53f && z < (bus ? 1.07f : .72f)) {
        if (std::abs(z-.62f) < .025f) return {186, 173, 142};
        return x > .78f ? Point{153, 36, 46} : Point{80, 37, 44};
      }
      if (bus) {
        if (x < .858f && z > 1.45f && z < 2.45f - .06f*x*x) {
          float glass = 23 + 48 * square(z - 1.45f) + 20 * sat(p.x - .35f*z + .7f);
          if (x > .81f || z > 2.33f || z < 1.51f) glass *= .5f;
          return {glass*.69f, glass, glass+15};
        }
        if (x < .59f && z > .86f && z < 1.18f && std::fmod(z, .077f) < .042f) return {40, 61, 82};
        if (z < 1.36f) {
          float gloss = 1.f - .24f*x*x + .09f*std::cos(11*z);
          return Point{59, 105, 139} * gloss;
        }
      } else {
        // Paired cargo doors, hinges, oxidised rails and recessed seams.
        if (z < .77f || z > 2.54f || x < .021f || x > .88f) return {77, 89, 105};
        if (std::abs(x - .39f) < .029f) return x < .39f ? Point{90, 106, 120} : Point{210, 218, 226};
        if (x > .73f && std::fmod(z-.33f, .61f) < .056f) return {101, 116, 134};
        k += 12 * std::cos(x*46) - 42 * sat(1.1f-z);
      }
    } else if (x > .89f && z < 2.49f) {
      if (bus && z > 1.39f) {
        float glass = std::fmod(y, 1.12f) < .09f ? 21.f : 32 + 26 * (z-1.39f);
        return {glass*.75f, glass, glass+17};
      }
      if (bus && z < 1.32f) {
        if (z < .54f || (z < 1.f && std::fmod(y, 1.24f) < .026f)) return {33, 56, 78};
        return Point{48, 89, 124} * (.85f + .16f*sat(z-.5f));
      }
      if (!bus) k += 13 * std::cos(y*39);
    }
    k -= 30 * sat((x-.84f)*6) + 12 * sat(1-y*14);
    return {k*.91f, k*.97f, k*1.04f};
  }

  void commercial() {
    const bool bus = lights & 64;
    const float length = bus ? 7.6f : 5.9f;
    // Successive octagonal cross-sections bevel the corners and roof.
    constexpr float X[] = {-.84f,.84f,.98f,.98f,.85f,-.85f,-.98f,-.98f};
    constexpr float Z[] = {.38f,.38f,.46f,2.48f,2.62f,2.62f,2.48f,.46f};
    Vertex ring[8], previous[8];
    for (float y : {0.f, .14f, length}) {
      for (int i = 0; i < 8; ++i) {
        Point v = {X[i]*(y == 0.f ? .94f : 1.f), y, Z[i]};
        Point n = {X[i], y == 0.f ? -1.f : 0.f, Z[i] > 2.5f ? 1.f : 0.f};
        ring[i] = project(v, {}, n);
      }
      for (int i = 0; i < 8; ++i) {
        int j = (i+1)%8;
        if (y == 0.f) {
          triangle(project({0, 0, 1.4f}, {}, {0,-1,0}), ring[i], ring[j]);
        } else {
          triangle(previous[i], previous[j], ring[j]);
          triangle(previous[i], ring[j], ring[i]);
        }
      }
      std::copy_n(ring, 8, previous);
    }
    for (float side : {-1.f, 1.f}) {
      for (float axle : {.92f, length-1.f}) {
        for (int i = 0; i < 20; ++i) {
          auto rim = [&](int j, float x) {
            float t = j * .31415927f;
            return project({x*side, axle + .385f*std::cos(t), .39f + .385f*std::sin(t)}, {}, {});
          };
          Vertex a = rim(i, .99f), b = rim(i+1, .99f);
          triangle(a, b, rim(i, .69f));
          triangle(b, rim(i+1, .69f), rim(i, .69f));
          triangle(project({side*.99f, axle, .39f}, {}), a, b);
        }
      }
    }
  }

  // Sample the baked albedo, then shade glass, paint and emissive surfaces
  // against a two-tone studio environment. +z is the sky hemisphere.
  Point shade(Point uv, Point normal, Point world) const {
    if (lights & (64 | 128)) {
      if (normal.x == 0 && normal.y == 0 && normal.z == 0) return {21, 29, 38};
      return commercial_paint(world, normal);
    }
    int u = int(767.f * sat(uv.x)), v = int(767.f * sat(uv.y));
    float tex = paint[v * 768 + u];
    bool traffic = lights & 8;
    float x = std::abs(world.x), y = world.y, z = world.z;
    if (!traffic && y < .58f) {
      bool signal = lights & (world.x < 0 ? 2 : 4);
      bool brake = lights & 1;
      // The light blade and its bevel are evaluated on the actual boot
      // and rear quarter panels, so they wrap around either corner.
      float edge = z - 1.026f - .054f * square(x);
      float wing = sat((x - .37f) * 3.0f);
      if (edge > -.045f - .099f * wing && edge < .044f && x < .922f && y < .45f) {
        if (edge > .034f) return {76, 86, 103};
        if (edge > -.011f && edge < .018f) return brake ? Point{255, 215, 146} : Point{255, 65, 68};
        if (edge > -.035f && edge <= -.011f) return {205, 7, 22};
        if (x > .55f && edge < -.043f && edge > -.11f * wing - .022f) {
          if (signal) return {255, 177, 21};
          if (std::fmod(x + edge * .36f, .072f) > .019f) return brake ? Point{255, 119, 53} : Point{207, 9, 30};
        }
        return {40, 13, 25};
      }
      if (x < .228f && z > .672f && z < .815f) {
        if (x > .218f || z < .682f || z > .805f) return {99, 112, 137};
        return {14, 27, 45};
      }
      if (x < .078f && std::abs(z - .895f - .62f * x) < .013f) return {222, 234, 242};
      if (z < .407f + x * x * .084f && y < .3f) return {22, 30, 39};
      if (x > .59f && x < .85f && z > .48f + x * .068f && z < .509f + x * .068f) return {161, 19, 34};
    }
    if ((lights & 16) && y < .55f) {
      if (x > .41f && z > .945f && z < 1.046f) return {113, 34, 42};
      if (x < .217f && z > .667f && z < .814f) return {25, 36, 45};
    } else if (traffic && y < .55f) {
      if (x > .73f && z > 1.045f && z < 1.31f) return x < .85f && (x > .79f || z > 1.25f) ? Point{129, 35, 40} : Point{48, 26, 34};
      if (x < .72f && z > 1.315f && z < 1.591f) {
        float k = 17 + sat((z - 1.34f) * 4) * 42;
        return {k * .73f, k * .88f, k + 11};
      }
      if (x < .219f && z > .887f && z < 1.013f) return {19, 26, 39};
      if (z < .501f || (z > .76f && z < .784f)) return {27, 33, 40};
    }
    normal = normal * (1.f / std::sqrt(std::max(.001f, square(normal.x) + square(normal.y) + square(normal.z))));
    float nx = normal.x * cs - normal.y * sn, ny = normal.y * cs + normal.x * sn;
    float nz = normal.z;
    float eye = sat(-ny * .9f + nz * .435f);
    float horizon = nz * eye * 2 - .435f;
    float strip = square(sat(1.f - std::abs(horizon - .68f + nx * .42f) * 7.f));
    float key = square(sat(1.f - std::abs(nx + .63f) * 9));
    float light = .72f + .24f * nz - .12f * ny - .16f * nx;
    float spec = (.18f + .82f * sat((tex - 9) / 98)) * (strip * 36 + key * 49 + 21 * sat(horizon));
    if ((!traffic || (lights & 16)) && z > 1.188f && y > .35f && y < 3.18f) {
      float panel = x + .14f * square(y - 1.52f);
      if (panel < .704f && z > 1.208f) {
        if ((lights & 1) && x < .274f && z < 1.253f && y < 1.f) return {255, 42, 15};
        float diagonal = world.x + y * .64f + sn * 1.7f;
        float sheen = sat((diagonal - .21f) * 23) * sat((.97f - diagonal) * 1.5f);
        float sky = sat((z - 1.21f) * 2.6f);
        float value = 12 + 62 * sky + sheen * 32 + spec * .27f - 20 * x * x;
        if (panel > .67f || std::abs(y - 1.29f) < .022f || z < 1.233f) value *= .43f;
        return {value * .74f, value * .93f + 4, value * 1.19f + 10};
      }
    }
    float tone = traffic ? 1.36f * tex : tex;
    if (lights & 16) tone = tex * .66f;
    if (lights & 32) tone = 1.85f * tex + 29.f;
    if (y < .51f && !traffic) {
      float stripe = sat(1 - std::abs(z - .631f) * 18);
      float crease = .29f * sat(1 - std::abs(z - .858f) * 11) + .28f * sat(1 - std::abs(z - .458f) * 22);
      tone = (tone * .55f + 88.f) * (1 - crease) + stripe * 47.f;
    }
    Point albedo = {tone * .92f, tone, tone * 1.09f};
    return albedo * light + Point{.83f, .93f, 1} * spec;
  }

  void triangle(Vertex a, Vertex b, Vertex c) {
    Point u = b.p - a.p, v = c.p - a.p, du = b.uv - a.uv, dv = c.uv - a.uv;
    Point dn = b.normal - a.normal, dm = c.normal - a.normal;
    Point dw = b.world - a.world, ds = c.world - a.world;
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
        Point col = shade(a.uv + du * f + dv * g, a.normal + dn * f + dm * g, a.world + dw * f + ds * g);
        uint8_t *p = pixels + 4 * k;
        p[0] = byte(col.x);
        p[1] = byte(col.y);
        p[2] = byte(col.z);
        p[3] = 255;
      }
    }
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
        float edge = std::min({height - 1 - j, i, width - 1 - i});
        alpha += byte((255 - alpha) * strength * t * t * sat(edge / (scale * .22f)));
      }
    }
  }

  // Soft additive lamp bloom on the paint and underbody. Keep the
  // translucent part in straight alpha for the Raylib texture sampler.
  void glow(Point pos, float rx, float ry, Point color) {
    Point p = project(pos, {}).p;
    rx *= scale;
    ry *= scale;
    for (int j = std::max(0, int(p.y - ry)); j < std::min(height, int(p.y + ry + 1)); ++j) {
      for (int i = std::max(0, int(p.x - rx)); i < std::min(width, int(p.x + rx + 1)); ++i) {
        float f = square(sat(1 - square((i - p.x) / rx) - square((j - p.y) / ry)));
        auto *dst = pixels + 4 * (j * width + i);
        dst[0] = byte(dst[0] + f * color.x);
        dst[1] = byte(dst[1] + f * color.y);
        dst[2] = byte(dst[2] + f * color.z);
        dst[3] = std::max(dst[3], byte(f * 85));
      }
    }
  }

  void draw(const float *mesh, int count, const uint16_t *indices, int faces, float steer) {
    shadow(.12f, .98f, 1.85f, 1.0f, .57f);
    shadow(0, .91f, 1.55f, .77f, .98f);
    shadow(0, .66f, 1.25f, .38f, .96f);
    for (float s : {-1.f, 1.f})
      shadow(s * .815f, .79f, .40f, .18f, 1);
    if (lights & (64 | 128)) {
      commercial();
      return;
    }
    std::vector<Vertex> verts(count);
    float co = std::cos(steer), si = std::sin(steer);
    for (int i = 0; i < count; ++i, mesh += 8) {
      Point p = {mesh[0], mesh[1], mesh[2]};
      Point n = {mesh[3], mesh[4], mesh[5]};
      float dx = p.x - std::copysign(.81f, p.x), dy = p.y - 3.77f;
      if (std::abs(dx) < .16f && square(dy) + square(p.z - .35f) < .115f) {
        p.x += dx * (co - 1) - dy * si;
        p.y += dy * (co - 1) + dx * si;
        n = {co * n.x - si * n.y, si * n.x + co * n.y, n.z};
      }
      verts[i] = project(p, {mesh[6], mesh[7], 0}, n);
      if (lights & 32) {
        Point high = {p.x, p.y, p.z + .33f * std::max(0.f, p.z-.52f)};
        verts[i].p = project(high, {}).p;
      }
    }
    for (int i = 0; i < faces; ++i, indices += 3) {
      if (indices[0] < count && indices[1] < count && indices[2] < count) triangle(verts[indices[0]], verts[indices[1]], verts[indices[2]]);
    }
    if (lights & 8) return;
    glow({0, .08f, 1.026f}, .91f, .088f, {lights & 1 ? 156.f : 84.f, 0, 1});
    for (int side : {-1, 1}) {
      bool turn = lights & (side < 0 ? 2 : 4);
      bool brake = lights & 1;
      glow({side * .72f, .17f, 1.035f}, .36f, .13f, {brake ? 135.f : 45.f, turn ? 66.f : 0.f, 1});
      if (brake || turn) glow({side * .78f, -.053f, .084f}, .61f, .183f, {147, turn ? 62.f : 4.f, 1});
    }
  }
};
} // namespace

extern "C" void render_sr_vehicle(uint8_t *rgba, int width, int height, float yaw, float steer, int lights, const float *mesh, int count,
                                  const uint16_t *indices, int faces, const uint8_t *paint) {
  if (!rgba || !mesh || !indices || !paint || width <= 0 || height <= 0 || width > 1536 || height > 1024 || count <= 0 || count > 65536 ||
      faces <= 0 || faces > 100000 || !std::isfinite(yaw) || !std::isfinite(steer))
    return;
  Surface surface(rgba, width, height, std::clamp(yaw, -.45f, .45f), paint, lights);
  surface.draw(mesh, count, indices, faces, std::clamp(steer, -.6f, .6f));
}
