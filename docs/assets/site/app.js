/* zhpilot landing page interactions */
(function () {
  'use strict';

  /* ---------------- 3D hero (three.js) ---------------- */
  (function hero3d() {
    var canvas = document.getElementById('hero-canvas');
    if (!canvas || !window.THREE) return;
    var renderer;
    try {
      renderer = new THREE.WebGLRenderer({ canvas: canvas, alpha: true, antialias: true });
    } catch (e) {
      canvas.style.display = 'none';
      return;
    }
    renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
    renderer.setSize(window.innerWidth, window.innerHeight, false);

    var scene = new THREE.Scene();
    var camera = new THREE.PerspectiveCamera(55, window.innerWidth / window.innerHeight, 0.1, 400);
    camera.position.set(0, 0, 18);

    /* star field */
    var starCount = 1600;
    var starPos = new Float32Array(starCount * 3);
    for (var i = 0; i < starCount; i++) {
      var r = 16 + Math.random() * 46;
      var th = Math.random() * Math.PI * 2;
      var ph = Math.acos(2 * Math.random() - 1);
      starPos[i * 3] = r * Math.sin(ph) * Math.cos(th);
      starPos[i * 3 + 1] = r * Math.sin(ph) * Math.sin(th) * 0.7;
      starPos[i * 3 + 2] = r * Math.cos(ph);
    }
    var starGeo = new THREE.BufferGeometry();
    starGeo.setAttribute('position', new THREE.BufferAttribute(starPos, 3));
    var starMat = new THREE.PointsMaterial({
      color: 0x7dd3fc, size: 0.09, transparent: true, opacity: 0.8,
      blending: THREE.AdditiveBlending, depthWrite: false
    });
    var stars = new THREE.Points(starGeo, starMat);
    scene.add(stars);

    /* core wireframe object */
    var group = new THREE.Group();
    scene.add(group);

    var coreGeo = new THREE.IcosahedronGeometry(3.6, 1);
    var coreEdges = new THREE.EdgesGeometry(coreGeo);
    var coreMat = new THREE.LineBasicMaterial({ color: 0x22d3ee, transparent: true, opacity: 0.34 });
    var core = new THREE.LineSegments(coreEdges, coreMat);
    group.add(core);

    var shellEdges = new THREE.EdgesGeometry(new THREE.IcosahedronGeometry(6.6, 1));
    var shellMat = new THREE.LineBasicMaterial({ color: 0x8b5cf6, transparent: true, opacity: 0.13 });
    var shell = new THREE.LineSegments(shellEdges, shellMat);
    group.add(shell);

    var ringMat = new THREE.LineBasicMaterial({ color: 0x38bdf8, transparent: true, opacity: 0.22 });
    var ringGeo = new THREE.TorusGeometry(8.4, 0.016, 8, 140);
    var ring1 = new THREE.LineSegments(new THREE.EdgesGeometry(ringGeo), ringMat);
    ring1.rotation.x = Math.PI / 2.4;
    group.add(ring1);
    var ring2 = new THREE.LineSegments(new THREE.EdgesGeometry(ringGeo), ringMat.clone());
    ring2.rotation.x = -Math.PI / 3.2;
    ring2.rotation.y = Math.PI / 5;
    ring2.scale.setScalar(0.82);
    group.add(ring2);

    /* orbit dots at the icosahedron vertices */
    var vpos = coreGeo.attributes.position.array;
    var vCount = vpos.length / 3;
    var dotPos = new Float32Array(vCount * 3);
    for (var j = 0; j < vCount; j++) {
      dotPos[j * 3] = vpos[j * 3] * 1.52;
      dotPos[j * 3 + 1] = vpos[j * 3 + 1] * 1.52;
      dotPos[j * 3 + 2] = vpos[j * 3 + 2] * 1.52;
    }
    var dotGeo = new THREE.BufferGeometry();
    dotGeo.setAttribute('position', new THREE.BufferAttribute(dotPos, 3));
    var dots = new THREE.Points(dotGeo, new THREE.PointsMaterial({
      color: 0x67e8f9, size: 0.13, transparent: true, opacity: 0.9,
      blending: THREE.AdditiveBlending, depthWrite: false
    }));
    group.add(dots);

    var pointerX = 0, pointerY = 0, t = 0;
    window.addEventListener('pointermove', function (e) {
      pointerX = (e.clientX / window.innerWidth - 0.5) * 2;
      pointerY = (e.clientY / window.innerHeight - 0.5) * 2;
    }, { passive: true });

    window.addEventListener('resize', function () {
      camera.aspect = window.innerWidth / window.innerHeight;
      camera.updateProjectionMatrix();
      renderer.setSize(window.innerWidth, window.innerHeight, false);
    });

    var reduced = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;

    function animate() {
      requestAnimationFrame(animate);
      t += 0.0025;
      if (!reduced) {
        group.rotation.y += 0.0016;
        group.rotation.x = Math.sin(t) * 0.12;
        shell.rotation.y -= 0.0012;
        shell.rotation.z += 0.0008;
        ring1.rotation.z += 0.0011;
        ring2.rotation.z -= 0.0008;
        stars.rotation.y += 0.00016;
        coreMat.opacity = 0.28 + Math.sin(t * 8) * 0.06;
      }
      camera.position.x += (pointerX * 1.4 - camera.position.x) * 0.035;
      camera.position.y += (-pointerY * 0.9 - camera.position.y) * 0.035;
      camera.lookAt(0, 0, 0);
      renderer.render(scene, camera);
    }
    animate();
  })();

  /* ---------------- nav / scroll chrome ---------------- */
  var nav = document.getElementById('nav');
  var toTop = document.getElementById('to-top');
  var navToggle = document.getElementById('nav-toggle');

  function onScroll() {
    var y = window.scrollY || window.pageYOffset;
    if (nav) nav.classList.toggle('scrolled', y > 20);
    if (toTop) toTop.classList.toggle('show', y > 600);
  }
  window.addEventListener('scroll', onScroll, { passive: true });
  onScroll();

  if (navToggle && nav) {
    navToggle.addEventListener('click', function () { nav.classList.toggle('open'); });
    nav.querySelectorAll('.nav-links a').forEach(function (a) {
      a.addEventListener('click', function () { nav.classList.remove('open'); });
    });
  }

  /* ---------------- reveal on scroll ---------------- */
  var reveals = Array.prototype.slice.call(document.querySelectorAll('.reveal'));
  if ('IntersectionObserver' in window) {
    var ro = new IntersectionObserver(function (entries) {
      entries.forEach(function (en) {
        if (!en.isIntersecting) return;
        var el = en.target;
        var siblings = el.parentElement ? Array.prototype.indexOf.call(el.parentElement.children, el) : 0;
        el.style.transitionDelay = Math.min(siblings, 8) * 55 + 'ms';
        el.classList.add('in');
        ro.unobserve(el);
      });
    }, { threshold: 0.12, rootMargin: '0px 0px -40px 0px' });
    reveals.forEach(function (el) { ro.observe(el); });
  } else {
    reveals.forEach(function (el) { el.classList.add('in'); });
  }

  /* ---------------- 3d tilt on cards ---------------- */
  if (window.matchMedia && !window.matchMedia('(prefers-reduced-motion: reduce)').matches) {
    document.querySelectorAll('.tilt').forEach(function (card) {
      card.addEventListener('pointermove', function (e) {
        var r = card.getBoundingClientRect();
        var px = (e.clientX - r.left) / r.width - 0.5;
        var py = (e.clientY - r.top) / r.height - 0.5;
        card.style.transform = 'perspective(900px) rotateX(' + (-py * 6).toFixed(2) + 'deg) rotateY(' + (px * 6).toFixed(2) + 'deg) translateY(-2px)';
      });
      card.addEventListener('pointerleave', function () {
        card.style.transform = '';
      });
    });
  }

  /* ---------------- carousel ---------------- */
  (function carousel() {
    var root = document.getElementById('carousel');
    if (!root) return;
    var slides = Array.prototype.slice.call(root.querySelectorAll('.slide'));
    var dotsWrap = document.getElementById('carousel-dots');
    var prev = document.getElementById('carousel-prev');
    var next = document.getElementById('carousel-next');
    var idx = 0, timer = null, hovering = false;

    slides.forEach(function (_, i) {
      var b = document.createElement('button');
      b.type = 'button';
      b.setAttribute('aria-label', '第 ' + (i + 1) + ' 张');
      b.addEventListener('click', function () { go(i); });
      if (dotsWrap) dotsWrap.appendChild(b);
    });
    var dotBtns = dotsWrap ? Array.prototype.slice.call(dotsWrap.children) : [];

    function go(n) {
      idx = (n + slides.length) % slides.length;
      slides.forEach(function (s, i) { s.classList.toggle('is-active', i === idx); });
      dotBtns.forEach(function (d, i) { d.classList.toggle('is-active', i === idx); });
      restart();
    }
    function restart() {
      clearInterval(timer);
      timer = setInterval(function () { if (!hovering) go(idx + 1); }, 5500);
    }
    if (prev) prev.addEventListener('click', function () { go(idx - 1); });
    if (next) next.addEventListener('click', function () { go(idx + 1); });
    root.addEventListener('mouseenter', function () { hovering = true; });
    root.addEventListener('mouseleave', function () { hovering = false; });
    if (window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches) return;
    go(0);
  })();

  /* ---------------- quick-start tabs + copy ---------------- */
  (function tabs() {
    var btns = Array.prototype.slice.call(document.querySelectorAll('.tab-btn'));
    var panels = Array.prototype.slice.call(document.querySelectorAll('.tab-panel'));
    var copyBtn = document.getElementById('copy-btn');
    function activePanel() { return document.querySelector('.tab-panel.is-active'); }
    btns.forEach(function (b) {
      b.addEventListener('click', function () {
        btns.forEach(function (x) { x.classList.remove('is-active'); });
        b.classList.add('is-active');
        panels.forEach(function (p) { p.classList.toggle('is-active', p.id === 'tab-' + b.dataset.tab); });
      });
    });
    if (copyBtn) {
      copyBtn.addEventListener('click', function () {
        var p = activePanel();
        if (!p) return;
        var code = p.querySelector('code');
        if (!code) return;
        var text = code.innerText;
        var done = function () {
          copyBtn.textContent = '已复制 ✓';
          setTimeout(function () { copyBtn.textContent = '复制命令'; }, 1600);
        };
        if (navigator.clipboard && navigator.clipboard.writeText) {
          navigator.clipboard.writeText(text).then(done).catch(function () {});
        } else {
          var ta = document.createElement('textarea');
          ta.value = text; document.body.appendChild(ta); ta.select();
          try { document.execCommand('copy'); done(); } catch (e) {}
          document.body.removeChild(ta);
        }
      });
    }
  })();
})();
