(() => {
  "use strict";
  const el = id => document.getElementById(id);
  const make = (tag, text) => {
    const node = document.createElement(tag);
    if (text != null) node.textContent = text;
    return node;
  };
  const base = "https://github.com/proyy/zhpilot/blob/openpilot-1.0/";
  document.querySelectorAll("[data-source]").forEach(a => { a.href = base + a.dataset.source; });
  const profiles = [
    ["坦克 500", "TANK 500", "本地实录 21 段", "0x2AB · CRUISE_STATE_2 为 3 或 5", "未启用原车前车目标。0x16F 提供盲区输入。", "与猛龙的底盘指纹可能重合，需核对前摄 0x143 空闲帧。记录中有 5 段部分损坏。"],
    ["哈弗猛龙", "RAPTOR / 2023–24", "本地实录 25 段", "0x2AB · CRUISE_STATE_2 为 3 或 5", "0x2B8 与 0x2AB 配对。目标无效或过期时抑制纵控。", "没有独立的目标横向位置测量，切入场景需进一步验证。记录中有 1 段部分损坏。"],
    ["哈弗大狗", "HAVAL / DG", "本地实录 1 段", "0x2AB · ACC_MODE_STATE 为 8", "读取 0x2B8 原车目标。转向输入看 0x162，驻车状态看 0x16B。", "现有记录中驻车制动始终处于释放状态，需补充驻车、过渡、弯道与切入场景。"],
    ["H6 PHEV MK3", "HAVAL / 2024", "公开参考 3 段 · MOCK", "0x2AB · CRUISE_STATE_2 为 3 或 5", "未启用原车前车目标。0x147 包含两块独立校验，计数从 14 回到 0。", "参考日志中的车型记录为 MOCK，未进入车辆控制模式。真实接管和执行响应待验证。"],
    ["H6 PHEV MK4", "HAVAL / PHEV19", "仅合成帧", "0x2AB · CRUISE_ENGAGED 置位", "未启用原车前车目标。实验路径只接受 0x0C7 的 15 → 75 → 15 轻拨回位，深拨 90 留给原车。", "使用独立 CRC 初值与模 16 计数假设。拨杆、转角响应、保留位均缺实录。未合成原车取消指令。"]
  ];
  let atlas, index = 0, current;
  const selector = el("car-select");
  const fields = el("fields");
  const list = el("messages");
  const query = el("query");
  const bus = el("bus");
  const payload = el("payload");
  function tags(id, items) {
    el(id).replaceChildren(...items.map(text => make("span", text)));
  }
  function chooseCar(i) {
    index = i;
    selector.value = String(i);
    const [name, series, evidence, state, targets, limit] = profiles[i];
    [...el("profiles").children].forEach((b, j) => b.setAttribute("aria-pressed", String(j === i)));
    el("series").textContent = series;
    el("car-name").textContent = name;
    el("car-src").textContent = evidence;
    tags("car-meta", [i === 4 ? "角度转向" : "扭矩转向", "原车 ACC", "实验纵控"]);
    const facts = [["原车巡航", state], ["输入差异", targets], ["证据边界", limit]];
    if (atlas) {
      const {messages, dbc, sha} = atlas[i];
      const count = messages.reduce((n, m) => n + m.signals.length, 0);
      facts.unshift(["DBC", dbc + " · " + messages.length + " 条报文 · " + count + " 个信号"]);
      const link = el("source-dbc");
      link.href = base + "opendbc_repo/opendbc/dbc/" + dbc;
      link.textContent = dbc + " ↗";
      link.hidden = false;
      el("sha").textContent = "SHA-256 " + sha;
    }
    el("car-facts").replaceChildren(...facts.flatMap(([k,v]) => [make("dt", k), make("dd", v)]));
    resetFilter();
  }
  profiles.forEach(([name], i) => {
    const button = make("button", name);
    button.addEventListener("click", () => chooseCar(i));
    el("profiles").append(button);
    selector.add(new Option(name, String(i)));
  });
  selector.onchange = () => chooseCar(Number(selector.value));
  function resetFilter() {
    query.value = "";
    bus.value = "";
    current = null;
    renderList();
  }
  function renderList() {
    if (!atlas) return;
    const q = query.value.trim().toUpperCase();
    const messages = atlas[index].messages;
    const options = messages.filter(m => {
      if (bus.value === "overlap" ? !m.overlap.length : (bus.value && String(m.bus) !== bus.value)) return false;
      if (/^0X[A-F0-9]+$/.test(q) && parseInt(q,16) === parseInt(m.id,16)) return true;
      return [m.id, m.id.replace(/^0x0+/, "0x"), m.name, ...m.extra, ...m.signals.map(s => s[0])]
        .some(key => key.toUpperCase().includes(q));
    });
    el("results").textContent = options.length + " / " + messages.length + " 条报文";
    list.replaceChildren(...options.map(m => {
      const b = make("button");
      b.append(make("strong", m.id), make("span", m.name), make("small", m.signals.length));
      b.onclick = () => inspect(m);
      return b;
    }));
    const selected = options.includes(current) ? current : options.find(m => m.id === "0x12B") || options[0];
    inspect(selected);
    const active = list.querySelector('[aria-pressed="true"]');
    list.scrollTop = active ? active.offsetTop - list.clientHeight / 3 : 0;
  }
  function inspect(m) {
    if (current !== m) payload.value = "";
    current = m;
    el("empty").hidden = !!m;
    el("details").hidden = !m;
    if (!m) return;
    [...list.children].forEach(b => b.setAttribute("aria-pressed", String(b.firstChild.textContent === m.id)));
    el("msg-name").textContent = m.id + "  " + m.name;
    tags("msg-meta", [
      m.size + " 字节", m.signals.length + " 个信号",
      m.bus == null ? "未订阅" : "总线 " + m.bus + (m.hz ? " · " + m.hz + " Hz" : " · 无频率要求"),
      ...(m.overlap.length ? [m.overlap.length + " 个信号共享位"] : [])
    ]);
    el("extra").hidden = !m.extra.length;
    el("extra").textContent = "运行时补充 · " + m.extra.join(" / ");
    const q = query.value.trim().toUpperCase();
    fields.replaceChildren(...m.signals.map(([name,start,width,type,factor,offset,unit,crc]) => {
      const tr = make("tr");
      const first = make("td", name);
      if (m.overlap.includes(name)) first.append(make("small", "共享位"));
      if (crc) first.append(make("small","校验"));
      if (q && name.toUpperCase().includes(q)) tr.className = "match";
      tr.append(first, ...["—",start,width,type,factor,offset,unit || "—"].map(v => make("td",v)));
      return tr;
    }));
    const box = fields.closest(".signals");
    const match = fields.querySelector(".match");
    box.scrollTop = match ? match.offsetTop - 45 : 0;
    box.scrollLeft = 0;
    decode();
  }

  // Extract from the wire bytes, with DBC Motorola start-bit numbering.
  function physical(bytes, [, start, width, type, scale, offset]) {
    let value = 0n;
    const little = type.startsWith("LE");
    let bit = start;
    for (let i = 0; i < width; i++) {
      const digit = (bytes[bit >> 3] >> (bit & 7)) & 1;
      value |= BigInt(digit) << BigInt(little ? i : width - i - 1);
      bit += little ? 1 : (bit % 8 === 0 ? 15 : -1);
    }
    if (type.endsWith("-")) value = BigInt.asIntN(width, value);
    if (Number.isSafeInteger(scale) && Number.isSafeInteger(offset)) return String(value * BigInt(scale) + BigInt(offset));
    return String(Number((Number(value) * scale + offset).toPrecision(12)));
  }
  function decode() {
    if (!current) return;
    const hex = payload.value.replace(/\s/g, "");
    const ok = /^[a-fA-F0-9]+$/.test(hex) && hex.length === current.size * 2;
    const hint = el("decode-hint");
    const expect = "需要 " + current.size + " 字节，即 " + current.size * 2 + " 个十六进制字符。";
    hint.textContent = ok ? "已在本机解码。示例为递增字节，仅用于演示位布局。" : (hex ? "格式或长度不符。" : "") + expect;
    payload.setAttribute("aria-invalid", String(!!hex && !ok));
    const bytes = ok ? hex.match(/../g).map(v => parseInt(v, 16)) : [];
    [...fields.rows].forEach((row, i) => {
      row.cells[1].textContent = ok ? physical(bytes, current.signals[i]) : "—";
    });
  }
  query.oninput = bus.onchange = renderList;
  el("clear").onclick = resetFilter;
  el("sample").onclick = () => {
    payload.value = Array.from({length: current.size}, (_,i) => i.toString(16).padStart(2, "0")).join(" ");
    decode();
  };
  el("erase").onclick = () => { payload.value = ""; decode(); };
  payload.oninput = decode;
  chooseCar(0);
  fetch("assets/site/gwm-data.json?v=f889a5bb", {credentials: "omit"})
    .then(r => { if (!r.ok) throw Error(r.status); return r.json(); })
    .then(data => { atlas = data; chooseCar(index); })
    .catch(() => { el("results").textContent = "无法加载索引，请刷新重试，或在文档区下载 JSON。"; });


  const plans = [...document.querySelectorAll("#roadmap details")];
  const expand = el("expand-plans");
  function syncPlans() {
    const all = plans.every(plan => plan.open);
    expand.setAttribute("aria-expanded", String(all));
    expand.textContent = all ? "收起全部验收条件" : "展开全部验收条件";
  }
  plans.forEach(plan => plan.addEventListener("toggle", syncPlans));
  expand.onclick = () => {
    const next = !plans.every(plan => plan.open);
    plans.forEach(plan => { plan.open = next; });
    syncPlans();
  };

  const targets = {
    macos: ["Apple Silicon · Metal", "使用 AVFoundation 选择 USB 相机，首次使用相机时需授权。外接 USB Red Panda 按设备与固件版本校验。"],
    pad5: ["Pad 5 · Linux aarch64", "使用 V4L2 与 Adreno OpenCL，需要可用的驱动和 X11 或 XWayland 桌面。此入口无法直接在 Android 中运行。"],
    c3x: ["C3X · AGNOS / QCOM", "需要匹配 AGNOS 的相机驱动头文件。使用内置相机和 SPI Panda。随源码保留六份模型及图像变换文件。"]
  };
  const actions = {
    clone: ["首次获取与编译", "在新目录中下载源码并构建，不启动 manager。后续命令从仓库根目录执行。"],
    check: ["检查更新源", "只查询 GitHub 上 openpilot-1.0 分支的最新提交。下载与安装请在设置 → 软件中进行。"],
    devices: ["枚举设备", "列出 USB Panda。Mac 和 Pad 还会列出前摄。内置 SPI Panda 不属于 USB 设备。"],
    build: ["更新后重新编译", "准备依赖，构建原生程序和 H7 固件，不启动运行进程。"],
    ui: ["合成联测与界面", "检查管理器、界面与模型。Mac 和 Pad 还会检查合成图像流，使用独立参数目录。"],
    gwm: ["五车型合成联测", "模拟单摄和底盘输入，检查两种纵控模式的启用和退出，不连接物理 Panda。"],
    camera: ["真实前摄测量", "检查外接 IMX678 的格式、帧号和延迟。使用合成车况，不启动 Panda 或车控。"],
    run: ["启动已编译版本", "仅用于隔离台架。启动真实设备进程，内置 SPI 或外置 H7 Red Panda 会按需自动更新。请先熄火并确认供电、固件与设备选择。"]
  };
  const args = {clone: "build-only", check: "check-update", devices: "devices", build: "build-only", ui: "ui-smoke", gwm: "gwm-smoke", camera: "camera-smoke", run: "run-only"};
  const task = el("task");
  const lens = el("lens");
  let platform;
  function setPlatform(key) {
    platform = key;
    const previous = task.value;
    [...el("targets").children].forEach(b => b.setAttribute("aria-pressed", String(b.dataset.target === key)));
    [el("platform-title").textContent, el("platform-note").textContent] = targets[key];
    task.replaceChildren();
    Object.entries(actions).forEach(([action, [label]]) => {
      if (key !== "c3x" || !["camera","gwm"].includes(action)) task.add(new Option(label, action));
    });
    if ([...task.options].some(opt => opt.value === previous)) task.value = previous;
    commands();
  }
  function commands() {
    const action = task.value;
    const showLens = platform !== "c3x" && ["camera","run","ui"].includes(action);
    el("camera-config").hidden = !showLens;
    const prefixes = {single: "WIDE_CAM='' ", dual: "WIDE_CAM=usb:imx678 ", auto: ""};
    const lines = action === "clone" ? [
      "git clone --single-branch --branch openpilot-1.0 https://github.com/proyy/zhpilot.git zhpilot-1.0", "cd zhpilot-1.0"
    ] : [];
    lines.push((showLens ? prefixes[lens.value] : "") + "./launch_" + platform + ".sh --" + args[action]);
    el("terminal-label").textContent = platform.toUpperCase() + " / " + args[action];
    el("cmd").textContent = lines.join("\n");
    el("cmd-note").textContent = actions[action][1] + (action === "ui" && showLens && lens.value === "auto" ? " 自动模式下模拟双摄。" : "");
    el("copy").textContent = "复制命令";
  }
  [...el("targets").children].forEach(b => { b.onclick = () => setPlatform(b.dataset.target); });
  task.onchange = lens.onchange = commands;
  setPlatform("macos");
  el("copy").onclick = async () => {
    try {
      await navigator.clipboard.writeText(el("cmd").textContent);
      el("copy").textContent = "已复制";
    } catch {
      const range = document.createRange();
      range.selectNodeContents(el("cmd"));
      const sel = window.getSelection();
      sel.removeAllRanges();
      sel.addRange(range);
      el("copy").textContent = "已选中，请手动复制";
    }
  };
})();
