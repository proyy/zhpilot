/* ============================================================
   zhpilot — driving-systems console interactions
   custom canvas hero (lane / CAN) + simulated readouts
   no external libs · offline-first · respects reduced motion
   ============================================================ */
(function () {
  'use strict';
  var reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
  var DPR = Math.min(window.devicePixelRatio || 1, 2);
  if (/[?&]preview/.test(location.search)) {
    document.body.classList.add('preview');
    document.documentElement.style.scrollBehavior = 'auto';
  }

  var overview = document.getElementById('hero');
  var inHero = true;
  if ('IntersectionObserver' in window) {
    new IntersectionObserver(function(entries) { inHero = entries[0].isIntersecting; }).observe(overview);
  }
  function fitCanvas(cv) {
    var r = cv.getBoundingClientRect();
    cv.width = Math.max(1, Math.round(r.width * DPR));
    cv.height = Math.max(1, Math.round(r.height * DPR));
    var ctx = cv.getContext('2d');
    ctx.setTransform(DPR, 0, 0, DPR, 0, 0);
    return { w: r.width, h: r.height, ctx: ctx };
  }

  /* ---------------- HERO: perspective lane + sensor field ---------------- */
  (function heroLane() {
    var cv = document.getElementById('hero-canvas');
    if (!cv) return;
    var g = fitCanvas(cv), ctx = g.ctx, W = g.w, H = g.h;
    var t = 0, pts = [];
    function seed() {
      pts = [];
      for (var i = 0; i < 90; i++) {
        pts.push({ x: (Math.random() * 2 - 1) * 3.4, z: 1.4 + Math.random() * 34, s: 0.4 + Math.random() * 1.4 });
      }
    }
    seed();
    function resize() { g = fitCanvas(cv); W = g.w; H = g.h; ctx = g.ctx; draw(); }
    window.addEventListener('resize', resize);

    function draw() {
      ctx.clearRect(0, 0, W, H);
      var cx = W * 0.5 + Math.sin(t * 0.35) * W * 0.015;
      var hy = H * 0.40, f = H * 0.95, CAM = 1.0;
      function proj(X, Z) { return [cx + f * X / Z, hy + f * CAM / Z]; }

      // horizon glow
      var glow = ctx.createRadialGradient(cx, hy, 0, cx, hy, W * 0.5);
      glow.addColorStop(0, 'rgba(6,182,212,0.14)');
      glow.addColorStop(0.4, 'rgba(6,182,212,0.05)');
      glow.addColorStop(1, 'rgba(8,145,178,0)');
      ctx.fillStyle = glow; ctx.fillRect(0, 0, W, H);

      // road edges + lane lines
      var lanes = [-2.3, -0.78, 0.78, 2.3];
      for (var li = 0; li < lanes.length; li++) {
        var X = lanes[li], edge = (li === 0 || li === lanes.length - 1);
        ctx.beginPath();
        for (var Z = 1.15; Z <= 40; Z *= 1.06) {
          var p = proj(X, Z);
          if (Z === 1.15) ctx.moveTo(p[0], p[1]); else ctx.lineTo(p[0], p[1]);
        }
        ctx.strokeStyle = edge ? 'rgba(8,145,178,0.45)' : 'rgba(70,100,135,0.20)';
        ctx.lineWidth = edge ? 1.6 : 1;
        ctx.stroke();
      }

      // moving center dashes
      var speed = reduced ? 0 : 2.6, period = 3.0, duty = 1.3;
      for (var k = 0; k < 16; k++) {
        var z0 = 1.15 + ((k * period - t * speed) % 40 + 40) % 40;
        var z1 = z0 + duty;
        if (z1 > 40) continue;
        var a = proj(0, z0), b = proj(0, z1);
        var alpha = Math.max(0, Math.min(0.5, 1.6 / z0));
        ctx.strokeStyle = 'rgba(8,145,178,' + alpha.toFixed(3) + ')';
        ctx.lineWidth = Math.max(1, 5 / z0);
        ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); ctx.stroke();
      }

      // sensor point field (lidar-ish)
      for (var i = 0; i < pts.length; i++) {
        var pt = pts[i];
        if (!reduced) { pt.z -= 0.016 * pt.s; if (pt.z < 1.2) { pt.z = 36; pt.x = (Math.random() * 2 - 1) * 3.4; } }
        var q = proj(pt.x, pt.z);
        if (q[1] < hy || q[1] > H) continue;
        var op = Math.max(0, Math.min(0.5, 2.2 / pt.z));
        ctx.fillStyle = 'rgba(8,145,178,' + op.toFixed(3) + ')';
        var sz = Math.max(0.6, 3.2 / pt.z);
        ctx.fillRect(q[0], q[1], sz, sz);
      }

      // sweeping scan pulse
      if (!reduced) {
        var zs = 1.3 + ((t * 5) % 38);
        var sl = proj(-2.3, zs), sr = proj(2.3, zs);
        var grad = ctx.createLinearGradient(sl[0], sl[1], sr[0], sr[1]);
        grad.addColorStop(0, 'rgba(8,145,178,0)');
        grad.addColorStop(0.5, 'rgba(8,145,178,0.35)');
        grad.addColorStop(1, 'rgba(8,145,178,0)');
        ctx.strokeStyle = grad; ctx.lineWidth = Math.max(1, 6 / zs);
        ctx.beginPath(); ctx.moveTo(sl[0], sl[1]); ctx.lineTo(sr[0], sr[1]); ctx.stroke();
      }
    }

    function loop() { if (inHero) { t += 0.016; draw(); } requestAnimationFrame(loop); }
    if (reduced) { draw(); } else { loop(); }

    // fade the fixed canvas once scrolled past the hero
    function fade() {
      var y = window.scrollY || 0;
      cv.style.opacity = 0.45 * Math.max(0, 1 - y / (window.innerHeight * 0.85));
    }
    window.addEventListener('scroll', fade, { passive: true }); fade();
  })();

  (function scene3d() {
    var cv = document.getElementById('horizon-canvas');
    if (!cv) return;
    var g = fitCanvas(cv), ctx = g.ctx, W = g.w, H = g.h, ang = 0;
    function resize() { g = fitCanvas(cv); W = g.w; H = g.h; ctx = g.ctx; draw(); }
    window.addEventListener('resize', resize);

    // build a small driving scene: ground grid, ego box, lead objects, scatter
    var edges = [];
    function box(x, y, z, w, h, d, arr) {
      var v = [[x-w,y,z-d],[x+w,y,z-d],[x+w,y,z+d],[x-w,y,z+d],
               [x-w,y+h,z-d],[x+w,y+h,z-d],[x+w,y+h,z+d],[x-w,y+h,z+d]];
      var e = [[0,1],[1,2],[2,3],[3,0],[4,5],[5,6],[6,7],[7,4],[0,4],[1,5],[2,6],[3,7]];
      for (var i=0;i<e.length;i++) arr.push([v[e[i][0]], v[e[i][1]]]);
    }
    // ground grid
    for (var gx = -6; gx <= 6; gx += 2) edges.push([[gx,0,-2],[gx,0,26]]);
    for (var gz = -2; gz <= 26; gz += 2) edges.push([[-6,0,gz],[6,0,gz]]);
    // lane rails
    edges.push([[-1.8,0.02,-2],[-1.8,0.02,26]]); edges.push([[1.8,0.02,-2],[1.8,0.02,26]]);
    var roadEnd = edges.length;
    // Synthetic geometry, with heights and distances in metres.
    for (var z = -2; z < 25; z += 3) edges.push([[0,0.05,z],[0,0.05,z+1.3]]);
    var carsStart = edges.length;
    function car(x,z) {
      box(x,0,z,0.88,0.87,1.83,edges);
      box(x,0.87,z-0.18,0.75,0.62,1.09,edges);
    }
    car(0,2);
    var others = edges.length;
    car(-3.5,11); car(3.5,16); car(0,22);
    var pedestrian = edges.length;
    [[-0.25,0], [0.25,0], [-0.35,1.0],[0.35,1.0]].forEach(function(pt,i) {
      edges.push([[4.9+pt[0],pt[1],8],[4.9,i<2?0.83:1.36,8]]);
    });
    edges.push([[4.9,0.83,8],[4.9,1.55,8]]);
    box(4.9,1.55,8,0.1,0.2,0.1,edges);
    var path = [];
    for (var i=0;i<=32;i++) {
      var dz=i*0.5, dx=0.42*Math.sin(dz*0.23);
      path.push([dx-0.68,0.06,3.8+dz],[dx+0.68,0.06,3.8+dz]);
    }
    var mode = 'orbit', paused = reduced, visible = false, frame = 0;
    var pause = document.getElementById('orbit-pause');
    var views = Array.from(document.querySelectorAll('[data-view]'));
    function draw() {
      ctx.clearRect(0, 0, W, H);
      var cx = W/2, cy = H*0.49, f = Math.min(W,H)*1.24, dist = 29;
      var a0 = mode === 'orbit' ? ang : 0;
      var ca = Math.cos(a0), sa = Math.sin(a0), tilt = mode === 'bird' ? 1.57 : mode === 'front' ? 0.32 : 0.58;
      if (mode === 'front') { dist = 21; cy = H*0.35; }
      if (mode === 'bird') { dist = 49; f = H*1.18; cy = H*0.46; }
      var ct = Math.cos(tilt), st = Math.sin(tilt);
      function proj(v) {
        var x = v[0], y = v[1], z = v[2] - 12;
        var rx = x*ca - z*sa, rz = x*sa + z*ca;       // orbit Y
        var ry = y*ct + rz*st, rz2 = rz*ct - y*st;    // tilt
        var zz = rz2 + dist;
        if (zz < 0.5) return null;
        return [cx + f*rx/zz, cy - f*ry/zz, zz];
      }
      ctx.beginPath();
      path.filter(function(_,i) { return i%2===0; }).concat(path.filter(function(_,i) {return i%2;}).reverse()).forEach(function(v,i) {
        var p=proj(v); if (p) ctx[i ? 'lineTo' : 'moveTo'](p[0],p[1]);
      });
      ctx.closePath(); ctx.fillStyle='rgba(16,185,157,.24)'; ctx.fill();
      // edges
      for (var i = 0; i < edges.length; i++) {
        var a = proj(edges[i][0]), b = proj(edges[i][1]);
        if (!a || !b) continue;
        ctx.strokeStyle = i >= pedestrian ? '#b86415' : i >= others ? '#2573ad' : i >= carsStart ? '#00766c' :
          i >= roadEnd-2 ? '#479bb3' : '#c4dce6';
        ctx.lineWidth = i >= carsStart ? 1.65 : i >= roadEnd-2 ? 1.35 : 0.85;
        ctx.beginPath(); ctx.moveTo(a[0],a[1]); ctx.lineTo(b[0],b[1]); ctx.stroke();
      }
    }
    function update() {
      cancelAnimationFrame(frame);
      pause.hidden = mode !== 'orbit';
      pause.textContent = paused ? '播放' : '暂停';
      pause.setAttribute('aria-label', paused ? '播放旋转' : '暂停旋转');
      views.forEach(function(b) { b.setAttribute('aria-pressed', String(b.dataset.view === mode)); });
      draw();
      if (visible && !paused && mode === 'orbit') frame = requestAnimationFrame(rotate);
    }
    function rotate() { ang += 0.0035; draw(); frame = requestAnimationFrame(rotate); }
    views.forEach(function(b) { b.onclick = function() { mode = b.dataset.view; update(); }; });
    pause.onclick = function() { paused = !paused; update(); };
    ang = 0.58;
    if ('IntersectionObserver' in window) {
      new IntersectionObserver(function(entries) { visible=entries[0].isIntersecting; update(); }).observe(cv);
    } else { visible=true; }
    if ('ResizeObserver' in window) new ResizeObserver(resize).observe(cv);
    update();
  })();

  /* ---------------- HERO HMI: simulated cockpit ---------------- */
  (function hmiCockpit() {
    var cv = document.getElementById('hmi-canvas');
    if (!cv) return;
    var g = fitCanvas(cv), ctx = g.ctx, W = g.w, H = g.h, t = 0;
    function resize() { g = fitCanvas(cv); W = g.w; H = g.h; ctx = g.ctx; draw(); }
    window.addEventListener('resize', resize);
    var elSpeed = document.getElementById('hmi-speed'), elAngle = document.getElementById('hmi-angle'),
        elTq = document.getElementById('hmi-torque'), elAc = document.getElementById('hmi-accel'),
        elTqBar = document.getElementById('hmi-torque-bar'), elAcBar = document.getElementById('hmi-accel-bar'),
        wheel = document.getElementById('hmi-wheel-g'), elCan = document.getElementById('hmi-can');
    if (wheel) { wheel.style.transformBox = 'fill-box'; wheel.style.transformOrigin = 'center'; }

    function pathX(Z) { return Math.sin(Z * 0.16 + t * 0.5) * 0.55; }
    function draw() {
      ctx.clearRect(0, 0, W, H);
      var cx = W * 0.5, hy = H * 0.44, f = H * 1.05;
      function proj(X, Z) { return [cx + f * X / Z, hy + f / Z]; }
      // sky + road
      var sky = ctx.createLinearGradient(0, 0, 0, hy);
      sky.addColorStop(0, '#0a1424'); sky.addColorStop(1, '#12233c');
      ctx.fillStyle = sky; ctx.fillRect(0, 0, W, hy);
      var road = ctx.createLinearGradient(0, hy, 0, H);
      road.addColorStop(0, '#0e1a2c'); road.addColorStop(1, '#0a1220');
      ctx.fillStyle = road; ctx.fillRect(0, hy, W, H - hy);
      // horizon glow
      var gl = ctx.createRadialGradient(cx, hy, 0, cx, hy, W * 0.5);
      gl.addColorStop(0, 'rgba(55,224,255,0.18)'); gl.addColorStop(1, 'rgba(55,224,255,0)');
      ctx.fillStyle = gl; ctx.fillRect(0, 0, W, H);
      // road edges + lane lines
      var lanes = [-2.0, -0.72, 0.72, 2.0];
      for (var li = 0; li < lanes.length; li++) {
        var X = lanes[li], edge = (li === 0 || li === 3);
        ctx.beginPath();
        for (var Z = 1.1; Z <= 40; Z *= 1.07) { var p = proj(X, Z); if (Z === 1.1) ctx.moveTo(p[0], p[1]); else ctx.lineTo(p[0], p[1]); }
        ctx.strokeStyle = edge ? 'rgba(180,210,235,0.5)' : 'rgba(150,185,215,0.22)';
        ctx.lineWidth = edge ? 1.6 : 1; ctx.stroke();
      }
      // moving dashes
      for (var k = 0; k < 14; k++) {
        var z0 = 1.1 + ((k * 3 - t * 3) % 40 + 40) % 40, z1 = z0 + 1.2; if (z1 > 40) continue;
        var a = proj(-0.72, z0), b = proj(-0.72, z1), c = proj(0.72, z0), d = proj(0.72, z1);
        ctx.strokeStyle = 'rgba(200,225,245,' + Math.min(0.5, 1.6 / z0).toFixed(3) + ')';
        ctx.lineWidth = Math.max(1, 4 / z0);
        ctx.beginPath(); ctx.moveTo(a[0], a[1]); ctx.lineTo(b[0], b[1]); ctx.moveTo(c[0], c[1]); ctx.lineTo(d[0], d[1]); ctx.stroke();
      }
      // model path ribbon
      ctx.beginPath();
      var first = true;
      for (var Zp = 1.1; Zp <= 34; Zp *= 1.08) { var pl = proj(pathX(Zp) - 0.34, Zp); if (first) { ctx.moveTo(pl[0], pl[1]); first = false; } else ctx.lineTo(pl[0], pl[1]); }
      for (var Zq = 34; Zq >= 1.1; Zq /= 1.08) { var pr = proj(pathX(Zq) + 0.34, Zq); ctx.lineTo(pr[0], pr[1]); }
      ctx.closePath();
      var pg = ctx.createLinearGradient(0, hy, 0, H);
      pg.addColorStop(0, 'rgba(55,224,255,0.05)'); pg.addColorStop(1, 'rgba(55,224,255,0.30)');
      ctx.fillStyle = pg; ctx.fill();
      ctx.strokeStyle = 'rgba(127,240,255,0.55)'; ctx.lineWidth = 1.2; ctx.stroke();
      // lead vehicle
      var lz = 11, lx = pathX(lz);
      var tl = proj(lx - 0.5, lz), tr = proj(lx + 0.5, lz), bl = proj(lx - 0.5, lz - 1.6), br = proj(lx + 0.5, lz - 1.6);
      var top = proj(lx - 0.45, lz), topR = proj(lx + 0.45, lz);
      var roofY = tl[1] - (f * 0.55 / lz);
      ctx.fillStyle = 'rgba(30,55,85,0.9)';
      ctx.beginPath(); ctx.moveTo(bl[0], bl[1]); ctx.lineTo(br[0], br[1]); ctx.lineTo(tr[0], tr[1]); ctx.lineTo(tl[0], tl[1]); ctx.closePath(); ctx.fill();
      ctx.fillStyle = 'rgba(40,70,105,0.9)';
      ctx.fillRect(tl[0], roofY, tr[0] - tl[0], tl[1] - roofY);
      ctx.fillStyle = '#ff5f6d';
      ctx.fillRect(bl[0] + 1, bl[1] - 3, 4, 2); ctx.fillRect(br[0] - 5, br[1] - 3, 4, 2);
      // scanline
      var sy = (t * 40) % H;
      ctx.fillStyle = 'rgba(127,240,255,0.04)'; ctx.fillRect(0, sy, W, 2);
    }
    function loop() { if (inHero) { t += 0.016; draw(); } requestAnimationFrame(loop); }
    if (reduced) { draw(); } else { loop(); }

    var cans = ['0x12B STEER_CMD · 转向请求', '0x143 ACC_CMD · 纵向请求', '0x2AB ACC · 巡航状态'];
    var ci = 0, rt = 0;
    function readouts() {
      if (!inHero) return;
      rt += 0.1;
      var speed = Math.round(62 + Math.sin(rt * 0.35) * 4);
      var angle = Math.sin(rt * 0.5) * 4.2;
      var tq = Math.round(Math.sin(rt * 0.5) * 70 + Math.sin(rt * 1.7) * 12);
      var ac = (Math.sin(rt * 0.3) * 1.1 + 0.3);
      if (elSpeed) elSpeed.textContent = speed;
      if (elAngle) elAngle.textContent = (angle >= 0 ? '+' : '') + angle.toFixed(1) + '°';
      if (wheel) wheel.style.transform = 'rotate(' + (angle * 9).toFixed(1) + 'deg)';
      if (elTq) elTq.textContent = (tq >= 0 ? '+' : '-') + ('00' + Math.abs(tq)).slice(-3);
      if (elTqBar) elTqBar.style.width = Math.max(4, Math.min(100, 50 + tq / 1.6)) + '%';
      if (elAc) elAc.textContent = (ac >= 0 ? '+' : '') + ac.toFixed(1);
      if (elAcBar) elAcBar.style.width = Math.max(4, Math.min(100, 50 + ac * 30)) + '%';
    }
    if (reduced) { readouts(); } else { setInterval(readouts, 100); setInterval(function () { ci = (ci + 1) % cans.length; if (elCan) elCan.textContent = cans[ci]; }, 1800); }
  })();

  /* ---------------- reveal on scroll ---------------- */
  (function reveal() {
    var els = Array.prototype.slice.call(document.querySelectorAll('.reveal'));
    if (!('IntersectionObserver' in window) || reduced) { els.forEach(function (e) { e.classList.add('in'); }); return; }
    var io = new IntersectionObserver(function (es) {
      es.forEach(function (e) {
        if (!e.isIntersecting) return;
        var el = e.target;
        var idx = el.parentElement ? Array.prototype.indexOf.call(el.parentElement.children, el) : 0;
        el.style.transitionDelay = Math.min(idx, 8) * 60 + 'ms';
        el.classList.add('in');
        io.unobserve(el);
      });
    }, { threshold: 0.12, rootMargin: '0px 0px -40px 0px' });
    els.forEach(function (el) { io.observe(el); });
  })();

  /* ---------------- nav / progress / active / to-top ---------------- */
  (function chrome() {
    var nav = document.getElementById('nav');
    var toTop = document.getElementById('to-top');
    var progress = document.getElementById('progress');
    var toggle = document.getElementById('nav-toggle');
    var links = Array.prototype.slice.call(document.querySelectorAll('.nav-links a'));
    var secs = links.map(function (a) { return document.querySelector(a.getAttribute('href')); }).filter(Boolean);

    function onScroll() {
      var y = window.scrollY || 0;
      if (nav) nav.classList.toggle('scrolled', y > 20);
      if (toTop) toTop.classList.toggle('show', y > 600);
      if (progress) {
        var max = document.documentElement.scrollHeight - window.innerHeight;
        progress.style.width = (max > 0 ? (y / max) * 100 : 0) + '%';
      }
      var cur = null;
      for (var i = 0; i < secs.length; i++) {
        if (secs[i].getBoundingClientRect().top <= 120) cur = links[i];
      }
      links.forEach(function (a) { a.classList.toggle('active', a === cur); });
    }
    window.addEventListener('scroll', onScroll, { passive: true }); onScroll();
    if (toggle && nav) {
      toggle.addEventListener('click', function () {
        var open = nav.classList.toggle('open');
        toggle.setAttribute('aria-expanded', open ? 'true' : 'false');
      });
      links.forEach(function (a) { a.addEventListener('click', function () { nav.classList.remove('open'); toggle.setAttribute('aria-expanded', 'false'); }); });
    }
  })();

})();
