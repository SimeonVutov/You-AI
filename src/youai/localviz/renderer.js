(() => {
  'use strict';

  if (window.__localVizInstalled) return;
  window.__localVizInstalled = true;
  const css = document.createElement('style');
  css.textContent = `
.localviz{border:1px solid #8886;border-radius:14px;padding:12px;margin:12px 0;max-width:100%;min-width:0;color:inherit;background:transparent;font:14px system-ui,sans-serif;overflow:hidden}
.localviz h4{margin:0 0 8px;font-size:15px;font-weight:650;color:inherit}.localviz canvas{display:block;width:100%;height:255px;touch-action:pan-y}.localviz label{display:block;margin:10px 0 4px;color:inherit}.localviz input[type=range]{display:block;width:100%;accent-color:#4389e8}.localviz .lv-legend{display:flex;flex-wrap:wrap;gap:6px 12px;font-size:12px;line-height:1.5}.localviz .lv-chip{display:inline-flex;align-items:center;gap:5px}.localviz .lv-dot{width:9px;height:9px;border-radius:50%;display:inline-block}.localviz .lv-info{font-size:12px;line-height:1.6;margin:8px 0;overflow-wrap:anywhere}.localviz button{border:1px solid #8886;border-radius:7px;background:transparent;color:inherit;font:inherit;font-size:12px;padding:5px 9px;margin:6px 6px 0 0;cursor:pointer}.localviz-hidden{display:none!important}.localviz .lv-error{font-size:12px;color:#dc6969}.localviz .lv-step-label{font-size:13px;font-weight:600;line-height:1.5;margin:8px 0}.localviz input[type=range]{min-height:28px}.localviz button:disabled{opacity:.5}
`;
  document.head.append(css);
  const colors = ['#4285e5', '#20a678', '#de9635', '#c66ce3', '#db6969', '#42b9c9'];
  const el = (tag, cls, txt) => {
    const e = document.createElement(tag);
    if (cls) e.className = cls;
    if (txt !== undefined) e.textContent = txt;
    return e;
  };
  const finite = (n, d = 0) => Number.isFinite(Number(n)) ? Number(n) : d;
  const clamp = (n, lo, hi) => Math.max(lo, Math.min(hi, n));
  const fmt = n => !Number.isFinite(n) ? 'undefined' : Math.abs(n) >= 10000 || Math.abs(n) > 0 && Math.abs(n) < .001 ? n.toExponential(2) : String(Number(n.toPrecision(4)));
  // Bounded arithmetic parser: no eval, no JavaScript execution, no property access.
  const fn = {
    sin: Math.sin,
    cos: Math.cos,
    tan: Math.tan,
    asin: Math.asin,
    acos: Math.acos,
    atan: Math.atan,
    exp: Math.exp,
    ln: Math.log,
    log10: Math.log10,
    log: Math.log10,
    sqrt: Math.sqrt,
    abs: Math.abs,
    floor: Math.floor,
    ceil: Math.ceil,
    round: Math.round,
    sinh: Math.sinh,
    cosh: Math.cosh,
    tanh: Math.tanh
  };
  function compile(source) {
    let s = String(source).trim().replace(/^y\s*=\s*/i, '').replace(/−/g, '-').replace(/×/g, '*').replace(/÷/g, '/').replace(/π/g, 'pi').replace(/\*\*/g, '^');
    if (s.length > 240) throw Error('Expression too long');
    const ts = [];
    let i = 0;
    while (i < s.length) {
      if (/\s/.test(s[i])) {
        i++;
        continue;
      }
      const m = s.slice(i).match(/^(?:(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?|log10|[A-Za-z]+|[+\-*/^()])/);
      if (!m) throw Error('Unsupported symbol');
      ts.push(m[0]);
      i += m[0].length;
    }
    if (ts.length > 160) throw Error('Expression too complex');
    let p = 0;
    const take = t => ts[p] === t ? (p++, true) : false;
    function primary() {
      let t = ts[p++];
      if (t === undefined) throw Error('Incomplete expression');
      if (t === '(') {
        let f = sum();
        if (!take(')')) throw Error('Missing )');
        return f;
      }
      if (/^(?:\d|\.)/.test(t)) {
        let n = Number(t);
        if (!Number.isFinite(n)) throw Error('Invalid number');
        return () => n;
      }
      t = t.toLowerCase();
      if (t === 'x' || t === 't') return x => x;
      if (t === 'y') return (x, y) => y;
      if (t === 'pi') return () => Math.PI;
      if (t === 'e') return () => Math.E;
      if (Object.prototype.hasOwnProperty.call(fn, t)) {
        if (!take('(')) throw Error('Use parentheses');
        let f = sum();
        if (!take(')')) throw Error('Missing )');
        return (x, y) => fn[t](f(x, y));
      }
      throw Error('Unsupported name: ' + t);
    }
    function power() {
      let a = primary();
      if (take('^')) {
        let b = unary();
        return (x, y) => Math.pow(a(x, y), b(x, y));
      }
      return a;
    }
    function unary() {
      if (take('+')) return unary();
      if (take('-')) {
        let a = unary();
        return (x, y) => -a(x, y);
      }
      return power();
    }
    function product() {
      let a = unary();
      while (ts[p] === '*' || ts[p] === '/') {
        let o = ts[p++],
          b = unary(),
          old = a;
        a = o === '*' ? (x, y) => old(x, y) * b(x, y) : (x, y) => old(x, y) / b(x, y);
      }
      return a;
    }
    function sum() {
      let a = product();
      while (ts[p] === '+' || ts[p] === '-') {
        let o = ts[p++],
          b = product(),
          old = a;
        a = o === '+' ? (x, y) => old(x, y) + b(x, y) : (x, y) => old(x, y) - b(x, y);
      }
      return a;
    }
    const f = sum();
    if (p !== ts.length) throw Error('Unexpected token: ' + ts[p]);
    return f;
  }
  function bounds(v, d) {
    if (!Array.isArray(v) || v.length !== 2) return d;
    const a = Number(v[0]),
      b = Number(v[1]);
    return Number.isFinite(a) && Number.isFinite(b) && a < b && Math.abs(a) < 1e12 && Math.abs(b) < 1e12 ? [a, b] : d;
  }
  // The graph and schematic share one time cursor and one set of electrical values.
  function chargeDiagram(card) {
    const svg = document.createElementNS(NS, "svg");
    svg.setAttribute("viewBox", "0 0 360 134");
    svg.setAttribute("role", "img");
    svg.setAttribute("aria-label", "Series RC circuit during charging");
    svg.style.cssText = "display:block;width:100%;max-height:180px";
    function add(tag, attrs, text) {
      const node = document.createElementNS(NS, tag);
      for (const [k,v] of Object.entries(attrs)) node.setAttribute(k,v);
      if (text) node.textContent = text;
      svg.append(node);
      return node;
    }
    function label(x,y) {
      return add("text",{x,y,"font-size":12,"text-anchor":"middle",fill:"currentColor"});
    }
    add("rect", {x:0,y:0,width:360,height:134,rx:14,fill:"#658ea715"});
    add("path",{
      d:"M62 50 V34 H124 M124 26 H192 V42 H124 Z M192 34 H247 V66 M225 66 H269 M225 76 H269 M247 76 V110 H62 V90",
      stroke:"currentColor","stroke-width":2,fill:"none"
    });
    add("circle",{cx:62,cy:70,r:20,stroke:"currentColor","stroke-width":2,fill:"none"});
    label(62,65).textContent="+";
    label(62,83).textContent="−";
    label(180,126).textContent="Charging · ideal series RC";
    const source=label(22,74),resistor=label(158,19),cap=label(311,75);
    add("rect",{x:201,y:47,width:12,height:48,rx:4,fill:"#8099aa55"});
    const level=add("rect",{x:201,width:12,rx:4,fill:"#18a481"});
    const detail=el("div","lv-info");
    card.append(svg,detail);
    return (rc,voltage)=>{
      source.textContent=fmt(rc.v)+" V";
      resistor.textContent=fmt(rc.r)+" kΩ";
      cap.textContent=fmt(rc.c)+" µF";
      const height=48*voltage/rc.v;
      level.setAttribute("y",95-height);
      level.setAttribute("height",height);
      detail.textContent="Capacitor "+fmt(voltage)+" V · Charge "+fmt(rc.c*voltage)+
        " µC · Current "+fmt((rc.v-voltage)/rc.r)+" mA";
    };
  }

  function makeCard(spec, source) {
    const card = el('section', 'localviz');
    const kind = spec.viz;
    const colors = Array.isArray(spec.palette) && spec.palette.every(x => /^#[0-9a-f]{6}$/i.test(x)) ? spec.palette : ['#4285e5', '#20a678', '#de9635', '#c66ce3', '#db6969', '#42b9c9'];
    let title = spec.title || {
      plot: 'Function plot',
      rc: 'RC circuit simulator',
      bar: 'Bar chart',
      line: 'Line chart'
    }[kind];
    card.append(el('h4', '', String(title).slice(0, 120)));
    const updateCharge = kind === "rc" ? chargeDiagram(card) : null;
    const canvas = el('canvas');
    canvas.setAttribute('role', 'img');
    canvas.setAttribute('aria-label', String(title));
    card.append(canvas);
    const legend = el('div', 'lv-legend'),
      info = el('div', 'lv-info');
    card.append(legend, info);
    const controls = el('div');
    card.append(controls);
    const actions = el('div');
    card.append(actions);
    let selected = .2,
      functions = [],
      domain = [0, 5],
      yrange = null,
      points = null,
      labels = [],
      xLabel = String(spec.x_label || 'x').slice(0, 40),
      yLabel = String(spec.y_label || 'y').slice(0, 40),
      rc = null;
    function slider(label, min, max, step, value, cb) {
      const lab = el('label');
      const name = el('span');
      const input = el('input');
      input.type = 'range';
      input.min = min;
      input.max = max;
      input.step = step;
      input.value = value;
      lab.append(name, input);
      controls.append(lab);
      const update = () => {
        name.textContent = label + ': ' + fmt(Number(input.value));
        cb(Number(input.value));
      };
      input.addEventListener('input', update);
      name.textContent = label + ': ' + fmt(Number(input.value));
      return input;
    }
    const hidden = new Set();
    function setLegend() {
      legend.replaceChildren();
      labels.forEach((name, i) => {
        const chip = el('button', 'lv-chip'),
          dot = el('span', 'lv-dot');
        dot.style.background = colors[i % colors.length];
        chip.append(dot, document.createTextNode(String(name).slice(0, 100)));
        chip.setAttribute("aria-pressed", "true");
        chip.onclick = () => {
          if (hidden.has(i)) hidden.delete(i);else if (hidden.size + 1 < labels.length) hidden.add(i);
          chip.style.opacity = hidden.has(i) ? '.45' : '1';
          chip.setAttribute("aria-pressed", String(!hidden.has(i)));
          draw();
        };
        legend.append(chip);
      });
    }
    if (kind === 'rc') {
      rc = {
        r: clamp(finite(spec.r_kohm, 10), .1, 1000),
        c: clamp(finite(spec.c_uf, 100), .1, 10000),
        v: clamp(finite(spec.voltage, 5), .1, 48)
      };
      labels = ['Charging', 'Discharging'];
      xLabel = 'Time (s)';
      yLabel = 'Voltage (V)';
      const initialEnd = 5 * rc.r * rc.c / 1000;
      let fixed = false;
      const lock = el("button", "", "Pin initial time axis");
      lock.onclick = () => {
        fixed = !fixed;
        lock.textContent = fixed ? "Follow time constant" : "Pin initial time axis";
        recalc();
        draw();
      };
      controls.append(lock);
      function recalc() {
        const tau = rc.r * rc.c / 1000;
        domain = [0, fixed ? initialEnd : 5 * tau];
        yrange = [0, rc.v];
        functions = [x => rc.v * (1 - Math.exp(-x / tau)), x => rc.v * Math.exp(-x / tau)];
      }
      rc.recalc = recalc;
      recalc();
      slider('Resistance (kΩ)', .1, Math.max(100, rc.r), .1, rc.r, x => {
        rc.r = x;
        recalc();
        draw();
      });
      slider('Capacitance (µF)', .1, Math.max(1000, rc.c), .1, rc.c, x => {
        rc.c = x;
        recalc();
        draw();
      });
      slider('Voltage (V)', .1, Math.max(12, rc.v), .1, rc.v, x => {
        rc.v = x;
        recalc();
        draw();
      });
    } else if (kind === 'plot') {
      if (!Array.isArray(spec.functions) || !spec.functions.length || spec.functions.length > 6) throw Error('Use 1–6 functions');
      functions = spec.functions.map(compile);
      labels = spec.functions.map((s, i) => Array.isArray(spec.labels) && typeof spec.labels[i] === 'string' ? spec.labels[i] : s);
      domain = bounds(spec.domain, [-5, 5]);
      yrange = bounds(spec.range, null);
    } else if (kind === 'bar' || kind === 'line') {
      if (!Array.isArray(spec.data) || spec.data.length < 1 || spec.data.length > 80) throw Error('Use 1–80 [label,value] pairs');
      points = spec.data.map((p, i) => {
        if (!Array.isArray(p) || p.length !== 2 || !Number.isFinite(Number(p[1]))) throw Error('Invalid data pair');
        return [String(p[0]).slice(0, 28), Number(p[1])];
      });
      labels = [String(spec.series || 'Value')];
    } else throw Error('Unsupported visualization');
    if (!points) slider('Explore the horizontal axis (%)', 0, 100, 1, 20, x => {
      selected = x / 100;
      draw();
    });
    if (kind === 'plot') {
      const [lo, hi] = domain;
      let zoom = 1,
        center = .5;
      function explore() {
        const width = (hi - lo) / zoom,
          left = lo + (hi - lo - width) * center;
        domain = [left, left + width];
        yrange = null;
        draw();
      }
      slider("Horizontal zoom", 1, 16, .25, 1, x => {
        zoom = x;
        explore();
      });
      slider("Pan (%)", 0, 100, 1, 50, x => {
        center = x / 100;
        explore();
      });
      if (spec.zoom_domain) {
        const b = el("button", "", "Inspect detail");
        b.onclick = () => {
          domain = bounds(spec.zoom_domain, [lo, hi]);
          yrange = null;
          draw();
        };
        actions.append(b);
      }
    }
    if (spec.caption) card.append(el('div', 'lv-info', String(spec.caption)));
    setLegend();
    function draw() {
      if (!card.isConnected) return;
      const w = Math.max(230, Math.floor(canvas.getBoundingClientRect().width)),
        h = 255,
        dpr = Math.min(window.devicePixelRatio || 1, 2);
      canvas.width = w * dpr;
      canvas.height = h * dpr;
      const g = canvas.getContext('2d');
      g.scale(dpr, dpr);
      const ink = getComputedStyle(card).color || '#888',
        l = 53,
        r = w - 14,
        t = 15,
        b = h - 43,
        pw = r - l,
        ph = b - t;
      let ylo,
        yhi,
        samples = [];
      if (points) {
        const vals = points.map(p => p[1]);
        ylo = Math.min(0, ...vals);
        yhi = Math.max(0, ...vals);
        if (ylo === yhi) yhi = ylo + 1;
      } else {
        const [a, z] = domain;
        for (const f of functions) {
          const arr = [];
          for (let i = 0; i <= 300; i++) {
            let x = a + (z - a) * i / 300,
              y = f(x);
            arr.push([x, Number.isFinite(y) && Math.abs(y) < 1e12 ? y : NaN]);
          }
          samples.push(arr);
        }
        if (yrange) {
          [ylo, yhi] = yrange;
        } else {
          const ys = samples.filter((_, i) => !hidden.has(i)).flat().map(p => p[1]).filter(Number.isFinite).sort((a, b) => a - b);
          if (!ys.length) {
            info.textContent = 'No finite values in this domain.';
            return;
          }
          ylo = ys[0];
          yhi = ys[ys.length - 1];
          if (ylo === yhi) {
            ylo -= 1;
            yhi += 1;
          } else {
            const pad = (yhi - ylo) * .06;
            ylo = ylo >= 0 ? Math.max(0, ylo - pad) : ylo - pad;
            yhi += pad;
          }
        }
      }
      const Y = y => b - (y - ylo) / (yhi - ylo) * ph;
      const X = x => l + (x - domain[0]) / (domain[1] - domain[0]) * pw;
      g.font = '11px system-ui';
      g.fillStyle = ink;
      g.strokeStyle = ink;
      g.lineWidth = 1;
      for (let i = 0; i <= 5; i++) {
        let y = ylo + (yhi - ylo) * i / 5,
          py = Y(y);
        g.globalAlpha = .13;
        g.beginPath();
        g.moveTo(l, py);
        g.lineTo(r, py);
        g.stroke();
        g.globalAlpha = 1;
        g.textAlign = 'right';
        g.textBaseline = 'middle';
        g.fillText(fmt(y), l - 5, py);
      }
      g.globalAlpha = .6;
      g.beginPath();
      g.moveTo(l, t);
      g.lineTo(l, b);
      g.lineTo(r, b);
      g.stroke();
      g.globalAlpha = 1;
      g.save();
      g.translate(11, t + ph / 2);
      g.rotate(-Math.PI / 2);
      g.textAlign = 'center';
      g.fillText(yLabel, 0, 0);
      g.restore();
      g.textAlign = 'center';
      g.textBaseline = 'alphabetic';
      g.fillText(xLabel, l + pw / 2, h - 5);
      if (points) {
        const dx = pw / points.length;
        g.save();
        g.beginPath();
        g.rect(l, t, pw, ph);
        g.clip();
        if (kind === 'bar') {
          g.fillStyle = colors[0];
          points.forEach((p, i) => {
            let y = Y(p[1]),
              zero = Y(0);
            g.fillRect(l + (i + .16) * dx, Math.min(y, zero), dx * .68, Math.max(1, Math.abs(y - zero)));
          });
        } else {
          g.strokeStyle = colors[0];
          g.lineWidth = 2;
          g.beginPath();
          points.forEach((p, i) => {
            const x = l + (i + .5) * dx,
              y = Y(p[1]);
            i ? g.lineTo(x, y) : g.moveTo(x, y);
          });
          g.stroke();
          g.fillStyle = colors[0];
          points.forEach((p, i) => {
            g.beginPath();
            g.arc(l + (i + .5) * dx, Y(p[1]), 3, 0, 2 * Math.PI);
            g.fill();
          });
        }
        g.restore();
        g.fillStyle = ink;
        let step = Math.max(1, Math.ceil(points.length / 5));
        points.forEach((p, i) => {
          if (i % step === 0) g.fillText(p[0].slice(0, 9), l + (i + .5) * dx, b + 15);
        });
        info.textContent = points.length + ' data points · ' + fmt(Math.min(...points.map(p => p[1]))) + ' to ' + fmt(Math.max(...points.map(p => p[1])));
        return;
      }
      for (let i = 0; i <= 5; i++) {
        let x = domain[0] + (domain[1] - domain[0]) * i / 5;
        g.fillStyle = ink;
        g.fillText(fmt(x), X(x), b + 15);
      }
      g.save();
      g.beginPath();
      g.rect(l, t, pw, ph);
      g.clip();
      samples.forEach((arr, i) => {
        if (hidden.has(i)) return;
        g.strokeStyle = colors[i % colors.length];
        g.lineWidth = spec.focus === labels[i] ? 3.8 : 2.3;
        g.beginPath();
        let prev = null;
        arr.forEach(([x, y]) => {
          if (!Number.isFinite(y)) {
            prev = null;
            return;
          }
          const px = X(x),
            py = Y(y);
          if (prev === null || Math.abs(py - prev) > ph * 2) g.moveTo(px, py);else g.lineTo(px, py);
          prev = py;
        });
        g.stroke();
      });
      const x = domain[0] + (domain[1] - domain[0]) * selected;
      g.strokeStyle = ink;
      g.globalAlpha = .5;
      g.setLineDash([4, 4]);
      g.beginPath();
      g.moveTo(X(x), t);
      g.lineTo(X(x), b);
      g.stroke();
      g.setLineDash([]);
      g.globalAlpha = 1;
      if (rc) {
        updateCharge(rc,functions[0](x));
        g.strokeStyle = '#de9635';
        g.setLineDash([5, 4]);
        g.beginPath();
        g.moveTo(X(rc.r * rc.c / 1000), t);
        g.lineTo(X(rc.r * rc.c / 1000), b);
        g.stroke();
        g.setLineDash([]);
      }
      functions.forEach((f, i) => {
        if (hidden.has(i)) return;
        let y = f(x);
        if (Number.isFinite(y)) {
          g.fillStyle = colors[i % colors.length];
          g.beginPath();
          g.arc(X(x), Y(y), 4, 0, 2 * Math.PI);
          g.fill();
        }
      });
      g.restore();
      const values = functions.map((f, i) => String(labels[i]).slice(0, 40) + ': ' + fmt(f(x))).filter((_, i) => !hidden.has(i)).join(' · ');
      info.textContent = (rc ? 'τ = ' + fmt(rc.r * rc.c / 1000) + ' s · ' : '') + xLabel + ' = ' + fmt(x) + ' · ' + values;
    }
    const toggle = el('button', '', 'Show specification');
    toggle.type = 'button';
    toggle.onclick = () => {
      const hide = source.classList.toggle('localviz-hidden');
      toggle.textContent = hide ? 'Show specification' : 'Hide specification';
    };
    actions.append(toggle);
    const redraw = () => requestAnimationFrame(draw);
    if (window.ResizeObserver) {
      const obs = new ResizeObserver(redraw);
      obs.observe(card);
      card._lvObs = obs;
    } else window.addEventListener('resize', redraw);
    card._lvDraw = redraw;
    return card;
  }
  // General-purpose declarative SVG scenes. No model-supplied JavaScript is executed.
  const NS = 'http://www.w3.org/2000/svg';
  const tags = {
    rect: 'rect',
    circle: 'circle',
    ellipse: 'ellipse',
    line: 'line',
    arrow: 'line',
    polygon: 'polygon',
    polyline: 'polyline',
    path: 'path',
    text: 'text',
    group: 'g',
    g: 'g'
  };
  const attrs = new Set('x y x1 y1 x2 y2 cx cy r rx ry width height d points fill stroke stroke-width stroke-linecap stroke-linejoin stroke-dasharray opacity fill-opacity stroke-opacity transform text-anchor dominant-baseline font-size font-weight font-style'.split(' '));
  function attrName(a) {
    return String(a).replace(/[A-Z]/g, m => '-' + m.toLowerCase()).replace(/_/g, '-');
  }
  function setAttr(node, k, v) {
    k = attrName(k);
    if (!attrs.has(k) || !['string', 'number'].includes(typeof v)) return;
    v = String(v);
    if (v.length > 10000 || /url\s*\(|javascript:|https?:|data:/i.test(v)) return;
    node.setAttribute(k, v);
  }
  function addActions(card, source) {
    const actions = el('div');
    const toggle = el('button', '', 'Show specification');
    toggle.type = 'button';
    toggle.onclick = () => {
      const hide = source.classList.toggle('localviz-hidden');
      toggle.textContent = hide ? 'Show specification' : 'Hide specification';
    };
    actions.append(toggle);
    card.append(actions);
    return actions;
  }
  let sceneSequence = 0;
  function makeScene(spec, source) {
    const card = el('section', 'localviz');
    card.append(el('h4', '', String(spec.title || 'Interactive scene').slice(0, 120)));
    const w = clamp(finite(spec.width, 400), 100, 2000),
      h = clamp(finite(spec.height, 250), 60, 1600);
    const viewport = el('div');
    viewport.style.overflow = 'auto';
    card.append(viewport);
    const svg = document.createElementNS(NS, 'svg');
    svg.setAttribute('viewBox', `0 0 ${w} ${h}`);
    svg.setAttribute('role', 'img');
    svg.setAttribute('aria-label', String(spec.title || 'Scene'));
    svg.style.cssText = 'display:block;width:100%;height:auto;max-height:none;overflow:hidden';
    viewport.append(svg);
    addRange(card, 'Diagram scale (%)', 100, 300, 10, 100, x => svg.style.width = x + '%');
    const defs = document.createElementNS(NS, 'defs'),
      marker = document.createElementNS(NS, 'marker'),
      arrow = document.createElementNS(NS, 'path'),
      mid = 'lv-arrow-' + ++sceneSequence;
    marker.setAttribute('id', mid);
    marker.setAttribute('viewBox', '0 0 10 10');
    marker.setAttribute('refX', '9');
    marker.setAttribute('refY', '5');
    marker.setAttribute('markerWidth', '6');
    marker.setAttribute('markerHeight', '6');
    marker.setAttribute('orient', 'auto-start-reverse');
    arrow.setAttribute('d', 'M0 0L10 5L0 10Z');
    arrow.setAttribute('fill', 'context-stroke');
    marker.append(arrow);
    defs.append(marker);
    svg.append(defs);
    const ids = new Map();
    let count = 0;
    function build(o, parent, depth) {
      if (!o || typeof o !== 'object' || depth > 10 || ++count > 250) throw Error('Scene exceeds shape limit');
      const tag = tags[o.type];
      if (!tag || !Object.hasOwn(tags, o.type)) throw Error('Unknown shape: ' + o.type);
      const node = document.createElementNS(NS, tag);
      if (['line', 'arrow', 'polyline'].includes(o.type)) {
        node.setAttribute('stroke', 'currentColor');
        node.setAttribute('fill', 'none');
        node.setAttribute('stroke-width', '2');
      } else if (o.type === 'text') {
        node.setAttribute('fill', 'currentColor');
        node.setAttribute('font-size', '15');
      } else if (o.type !== 'group' && o.type !== 'g') {
        node.setAttribute('fill', 'none');
        node.setAttribute('stroke', 'currentColor');
        node.setAttribute('stroke-width', '2');
      }
      for (const [k, v] of Object.entries(o)) setAttr(node, k, v);
      if (o.attrs && typeof o.attrs === 'object') for (const [k, v] of Object.entries(o.attrs)) setAttr(node, k, v);
      if (o.type === 'arrow') node.setAttribute('marker-end', `url(#${mid})`);
      if (o.id != null) ids.set(String(o.id), node);
      if (o.type === 'text') node.textContent = String(o.text ?? '').slice(0, 1000);
      parent.append(node);
      if ((o.type === 'group' || o.type === 'g') && Array.isArray(o.children)) o.children.forEach(c => build(c, node, depth + 1));
    }
    if (!Array.isArray(spec.objects) || !spec.objects.length) throw Error('Scene requires objects');
    spec.objects.forEach(o => build(o, svg, 0));
    const panel = el('div'),
      info = el('div', 'lv-info');
    card.append(panel, info);
    if (Array.isArray(spec.story) && spec.story.length >= 2) {
      const frames = spec.story.slice(0, 30);
      let index = 0,
        timer = null,
        rate = 1;
      const label = el('div', 'lv-step-label'),
        range = el('input');
      range.type = 'range';
      range.min = 0;
      range.max = frames.length - 1;
      range.step = 1;
      range.setAttribute('aria-label', String(spec.step_label || 'Step'));
      const previous = el('button', '', 'Previous'),
        next = el('button', '', 'Next'),
        play = el('button', '', 'Play');
      const show = i => {
        index = clamp(Math.round(i), 0, frames.length - 1);
        for (const n of [...svg.children]) if (n !== defs) n.remove();
        ids.clear();
        count = 0;
        frames[index].objects.forEach(o => build(o, svg, 0));
        range.value = index;
        label.textContent = `${spec.step_label || 'Step'} ${index + 1}/${frames.length} · ${frames[index].label}`;
        previous.disabled = index === 0;
        next.disabled = index === frames.length - 1;
      };
      const pause = () => {
        if (timer !== null) clearInterval(timer);
        timer = null;
        play.textContent = 'Play';
      };
      range.oninput = () => {
        pause();
        show(+range.value);
      };
      previous.onclick = () => {
        pause();
        show(index - 1);
      };
      next.onclick = () => {
        pause();
        show(index + 1);
      };
      play.onclick = () => {
        if (timer !== null) {
          pause();
          return;
        }
        if (index === frames.length - 1) show(0);
        play.textContent = 'Pause';
        timer = setInterval(() => {
          if (!card.isConnected || index >= frames.length - 1) {
            pause();
            return;
          }
          show(index + 1);
        }, 1200 / rate);
      };
      addRange(panel, "Steps per 1.2 s", .25, 3, .25, 1, x => {
        pause();
        rate = x;
      });
      panel.append(label, range, previous, play, next);
      show(0);
      if (spec.caption) info.textContent = String(spec.caption);
      addActions(card, source);
      card._lvDraw = () => {};
      card._lvDispose = pause;
      return card;
    }
    const duration = clamp(finite(spec.duration, 5), .1, 120);
    const tracks = [];
    for (const a of (Array.isArray(spec.animations) ? spec.animations : []).slice(0, 100)) {
      const node = ids.get(String(a.target)),
        key = attrName(a.attr);
      if (!node || !attrs.has(key)) continue;
      let frames = Array.isArray(a.frames) ? a.frames : [[finite(a.start, 0), a.from], [finite(a.end, duration), a.to]];
      frames = frames.filter(f => Array.isArray(f) && f.length === 2 && Number.isFinite(Number(f[0])) && ['number', 'string'].includes(typeof f[1])).slice(0, 100).map(f => [clamp(Number(f[0]), 0, duration), f[1]]).sort((a, b) => a[0] - b[0]);
      if (frames.length > 0) tracks.push({
        node,
        key,
        frames
      });
    }
    function interpolate(a, b, t) {
      if (typeof a === 'number' && typeof b === 'number') return a + (b - a) * t;
      const sa = String(a),
        sb = String(b),
        num = /-?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?/gi;
      const aa = sa.match(num),
        bb = sb.match(num);
      if (aa && bb && aa.length === bb.length && sa.replace(num, '#') === sb.replace(num, '#')) {
        let i = 0;
        return sa.replace(num, () => {
          const j = i++;
          return String(Number(aa[j]) + (Number(bb[j]) - Number(aa[j])) * t);
        });
      }
      return t < 1 ? a : b;
    }
    let time = 0,
      playing = false,
      stamp = 0,
      raf = 0,
      scrub,
      clock,
      play,
      speed = 1;
    function frame(t) {
      time = clamp(t, 0, duration);
      for (const {
        node,
        key,
        frames
      } of tracks) {
        let i = frames.findIndex(f => f[0] >= time);
        if (i === 0) setAttr(node, key, frames[0][1]);else if (i < 0) setAttr(node, key, frames.at(-1)[1]);else {
          const a = frames[i - 1],
            b = frames[i];
          setAttr(node, key, interpolate(a[1], b[1], (time - a[0]) / Math.max(.000001, b[0] - a[0])));
        }
      }
      if (scrub) scrub.value = time;
      if (clock) clock.textContent = fmt(time) + ' / ' + fmt(duration) + ' s';
    }
    function pause() {
      playing = false;
      cancelAnimationFrame(raf);
      if (play) play.textContent = 'Play';
    }
    function tick(now) {
      if (!playing || !card.isConnected) {
        pause();
        return;
      }
      const elapsed = (now - stamp) / 1000;
      stamp = now;
      let next = time + elapsed * speed;
      if (next >= duration) {
        if (spec.loop === true) next = next % duration;else {
          frame(duration);
          pause();
          return;
        }
      }
      frame(next);
      raf = requestAnimationFrame(tick);
    }
    if (tracks.length) {
      play = el('button', '', 'Play');
      play.type = 'button';
      play.onclick = () => {
        if (playing) {
          pause();
          return;
        }
        if (time >= duration) frame(0);
        playing = true;
        play.textContent = 'Pause';
        stamp = performance.now();
        raf = requestAnimationFrame(tick);
      };
      const reset = el('button', '', 'Reset');
      reset.type = 'button';
      reset.onclick = () => {
        pause();
        frame(0);
      };
      clock = el('span', 'lv-info');
      scrub = el('input');
      scrub.type = 'range';
      scrub.min = 0;
      scrub.max = duration;
      scrub.step = .01;
      scrub.setAttribute('aria-label', 'Animation timeline');
      scrub.oninput = () => {
        pause();
        frame(Number(scrub.value));
      };
      const sl = el('label', 'lv-info', 'Playback speed: 1×'),
        sr = el('input');
      sr.type = 'range';
      sr.min = .25;
      sr.max = 3;
      sr.step = .25;
      sr.value = 1;
      sr.setAttribute('aria-label', 'Playback speed');
      sr.oninput = () => {
        speed = +sr.value;
        sl.firstChild.textContent = `Playback speed: ${speed}×`;
      };
      sl.append(sr);
      panel.append(play, reset, clock, scrub, sl);
      frame(0);
    }
    for (const c of (Array.isArray(spec.controls) ? spec.controls : []).slice(0, 12)) {
      const node = ids.get(String(c.target)),
        key = attrName(c.attr);
      if (!node || !attrs.has(key)) continue;
      const min = finite(c.min, 0),
        max = finite(c.max, 100);
      if (max <= min) continue;
      const label = el('label'),
        name = el('span'),
        range = el('input');
      range.type = 'range';
      range.min = min;
      range.max = max;
      range.step = Math.max(.000001, finite(c.step, 1));
      range.value = clamp(finite(c.value, finite(node.getAttribute(key), min)), min, max);
      const update = () => {
        name.textContent = String(c.label || key) + ': ' + fmt(Number(range.value));
        setAttr(node, key, Number(range.value));
      };
      range.oninput = update;
      update();
      label.append(name, range);
      panel.append(label);
    }
    if (spec.caption) info.textContent = String(spec.caption).slice(0, 500);
    addActions(card, source);
    card._lvDraw = () => {};
    card._lvDispose = pause;
    return card;
  }
  function plotCardBase(spec, source, height = 260) {
    const card = el('section', 'localviz');
    card.append(el('h4', '', String(spec.title || 'Visualization').slice(0, 120)));
    const canvas = el('canvas');
    canvas.style.height = height + 'px';
    canvas.setAttribute('role', 'img');
    canvas.setAttribute('aria-label', String(spec.title || 'Visualization'));
    card.append(canvas);
    const controls = el('div'),
      detail = el('div', 'lv-info');
    card.append(detail, controls);
    if (spec.caption) card.append(el('div', 'lv-info', String(spec.caption)));
    addActions(card, source);
    return {
      card,
      canvas,
      controls,
      detail,
      context() {
        const w = Math.max(230, Math.floor(canvas.getBoundingClientRect().width)),
          h = height,
          dpr = Math.min(devicePixelRatio || 1, 2);
        canvas.width = w * dpr;
        canvas.height = h * dpr;
        const g = canvas.getContext('2d');
        g.scale(dpr, dpr);
        g.font = '12px system-ui';
        return {
          g,
          w,
          h,
          ink: getComputedStyle(card).color || '#888'
        };
      },
      watch(draw) {
        const redraw = () => requestAnimationFrame(() => {
          if (card.isConnected) draw();
        });
        const obs = new ResizeObserver(redraw);
        obs.observe(card);
        card._lvObs = obs;
        card._lvDraw = redraw;
        return card;
      }
    };
  }
  function addRange(parent, label, min, max, step, value, cb) {
    const lab = el('label', '', label),
      r = el('input');
    r.type = 'range';
    r.min = min;
    r.max = max;
    r.step = step;
    r.value = value;
    r.setAttribute('aria-label', label);
    r.oninput = () => cb(+r.value);
    lab.append(r);
    parent.append(lab);
    return r;
  }
  function barCard(spec, source) {
    const data = spec.data;
    if (!Array.isArray(data) || !data.length || data.length > 30 || data.some(p => !Array.isArray(p) || p.length !== 2 || !Number.isFinite(p[1]))) throw Error('Invalid bars');
    const horizontal = spec.layout === 'horizontal',
      H = horizontal ? Math.max(150, data.length * 39 + 35) : 250;
    const a = plotCardBase(spec, source, H);
    const palette = Array.isArray(spec.palette) ? spec.palette : colors;
    const values = data.map(p => p[1]);
    let lo = Math.min(0, ...values),
      hi = Math.max(0, ...values);
    if (hi === lo) hi = lo + 1;
    let selected = data.findIndex(([name]) => name === spec.focus);
    addRange(a.controls, 'Highlight category', -1, data.length - 1, 1, selected, x => {
      selected = x;
      draw();
    });
    function draw() {
      const {
        g,
        w,
        h,
        ink
      } = a.context();
      g.fillStyle = ink;
      g.strokeStyle = ink;
      const color = (name, i) => i === selected ? palette[1] : palette[0];
      if (horizontal) {
        const left = Math.min(118, w * .35),
          right = w - 54,
          scale = x => left + (right - left) * (x - lo) / (hi - lo),
          zero = scale(0);
        g.globalAlpha = .25;
        g.beginPath();
        g.moveTo(zero, 5);
        g.lineTo(zero, h - 26);
        g.stroke();
        g.globalAlpha = 1;
        data.forEach(([n, v], i) => {
          const y = 9 + i * 39,
            x = scale(v);
          g.fillStyle = color(n, i);
          g.fillRect(Math.min(zero, x), y, Math.abs(x - zero), 21);
          g.fillStyle = ink;
          g.textAlign = 'right';
          g.textBaseline = 'middle';
          g.fillText(String(n).slice(0, 26), left - 8, y + 10, left - 12);
          g.textAlign = v >= 0 ? 'left' : 'right';
          g.fillText(fmt(v), x + (v >= 0 ? 5 : -5), y + 10, 47);
        });
        g.textAlign = 'center';
        g.fillText(String(spec.unit || ''), (left + right) / 2, h - 12);
      } else {
        const l = 52,
          r = w - 14,
          t = 26,
          b = h - 43,
          Y = y => b - (b - t) * (y - lo) / (hi - lo),
          z = Y(0),
          d = (r - l) / data.length;
        g.textAlign = 'right';
        g.textBaseline = 'middle';
        for (let i = 0; i < 5; i++) {
          const v = lo + (hi - lo) * i / 4,
            y = Y(v);
          g.strokeStyle = ink;
          g.globalAlpha = .12;
          g.beginPath();
          g.moveTo(l, y);
          g.lineTo(r, y);
          g.stroke();
          g.globalAlpha = 1;
          g.fillStyle = ink;
          g.fillText(fmt(v), l - 6, y);
        }
        g.textAlign = 'left';
        g.fillText(String(spec.unit || ''), l, 10);
        data.forEach(([n, v], i) => {
          let x = l + (i + .17) * d,
            y = Y(v);
          g.fillStyle = color(n, i);
          g.fillRect(x, Math.min(y, z), d * .66, Math.abs(z - y));
          g.fillStyle = ink;
          g.textAlign = 'center';
          g.fillText(fmt(v), x + d * .33, v >= 0 ? y - 8 : y + 9, d - 2);
          g.fillText(String(n), x + d * .33, b + 16, d - 3);
        });
      }
      a.detail.textContent = data.map(([n, v]) => `${n}: ${fmt(v)} ${spec.unit || ''}`).join(' · ');
    }
    return a.watch(draw);
  }
  function pointsCard(spec, source) {
    const a = plotCardBase(spec, source, 260);
    const [lo, hi] = bounds(spec.domain, [0, 1]);
    const palette = spec.palette || colors;
    const series = spec.series || [];
    if (!series.length || series.length > 5) throw Error('Invalid scatter');
    const vals = series.flatMap(s => s[1].map(p => p[1]));
    let overlay = spec.overlay ? compile(spec.overlay) : null;
    if (overlay) for (let i = 0; i <= 200; i++) {
      const v = overlay(lo + (hi - lo) * i / 200);
      if (Number.isFinite(v)) vals.push(v);
    }
    let [ylo, yhi] = spec.range || [Math.min(...vals), Math.max(...vals)];
    if (ylo === yhi) {
      ylo -= 1;
      yhi += 1;
    }
    const samples = series.flatMap(([n, points]) => points.map(([x, y]) => [n, x, y]));
    let sample = 0;
    if (samples.length > 1) {
      addRange(a.controls, 'Inspect sample', 1, samples.length, 1, 1, x => {
        sample = x - 1;
        draw();
      });
    }
    let show = true;
    if (overlay) {
      const b = el('button', '', 'Hide continuous reference');
      b.onclick = () => {
        show = !show;
        b.textContent = show ? 'Hide continuous reference' : 'Show continuous reference';
        draw();
      };
      a.controls.append(b);
    }
    function draw() {
      const {
          g,
          w,
          h,
          ink
        } = a.context(),
        l = 52,
        r = w - 13,
        t = 20,
        b = h - 42,
        X = x => l + (r - l) * (x - lo) / (hi - lo),
        Y = y => b - (b - t) * (y - ylo) / (yhi - ylo);
      g.fillStyle = ink;
      g.strokeStyle = ink;
      for (let i = 0; i < 5; i++) {
        let x = lo + (hi - lo) * i / 4,
          y = ylo + (yhi - ylo) * i / 4;
        g.textAlign = 'center';
        g.fillText(fmt(x), X(x), b + 15);
        g.textAlign = 'right';
        g.fillText(fmt(y), l - 5, Y(y) + 3);
        g.globalAlpha = .12;
        g.beginPath();
        g.moveTo(l, Y(y));
        g.lineTo(r, Y(y));
        g.stroke();
        g.globalAlpha = 1;
      }
      g.textAlign = 'left';
      g.fillText(spec.axes?.[1] || 'y', l, 12);
      g.textAlign = 'center';
      g.fillText(spec.axes?.[0] || 'x', (l + r) / 2, h - 5);
      g.save();
      g.beginPath();
      g.rect(l, t, r - l, b - t);
      g.clip();
      if (overlay && show) {
        g.strokeStyle = palette[0];
        g.lineWidth = 1.6;
        g.beginPath();
        for (let i = 0; i <= 300; i++) {
          let x = lo + (hi - lo) * i / 300,
            y = overlay(x);
          i ? g.lineTo(X(x), Y(y)) : g.moveTo(X(x), Y(y));
        }
        g.stroke();
      }
      series.forEach(([name, pts], i) => {
        g.fillStyle = palette[(i + (overlay ? 1 : 0)) % palette.length];
        for (const [x, y] of pts) {
          g.beginPath();
          g.arc(X(x), Y(y), spec.focus === name ? 5 : 3.7, 0, Math.PI * 2);
          g.fill();
        }
      });
      g.restore();
      const [name, x, y] = samples[sample];
      g.strokeStyle = ink;
      g.beginPath();
      g.arc(X(x), Y(y), 7, 0, Math.PI * 2);
      g.stroke();
      a.detail.textContent = name + " (" + fmt(x) + ", " + fmt(y) + ") · " + (overlay ? 'Curve: continuous reference · ' : '') + series.map(([n, pts]) => `${n}: ${pts.length} points`).join(' · ');
    }
    return a.watch(draw);
  }
  function meshCard(spec, source) {
    const a = plotCardBase(spec, source, 285);
    const f = compile(spec.formula),
      [xmin, xmax] = bounds(spec.x_domain, [-3, 3]),
      [ymin, ymax] = bounds(spec.y_domain, [-3, 3]);
    const N = 18,
      pts = [];
    for (let j = 0; j <= N; j++) for (let i = 0; i <= N; i++) {
      const x = xmin + (xmax - xmin) * i / N,
        y = ymin + (ymax - ymin) * j / N,
        z = f(x, y);
      if (!Number.isFinite(z)) throw Error('Nonfinite mesh');
      pts.push([i / N * 2 - 1, j / N * 2 - 1, z]);
    }
    const zlo = Math.min(...pts.map(p => p[2])),
      zhi = Math.max(...pts.map(p => p[2])),
      zrange = zhi - zlo || 1;
    let az = .7,
      tilt = .48;
    const pal = spec.palette || colors;
    {
      addRange(a.controls, 'Azimuth (degrees)', -180, 180, 1, 40, x => {
        az = x * Math.PI / 180;
        draw();
      });
      addRange(a.controls, 'Elevation (degrees)', 10, 80, 1, 28, x => {
        tilt = x * Math.PI / 180;
        draw();
      });
    }
    function draw() {
      const {
          g,
          w,
          h,
          ink
        } = a.context(),
        scale = Math.min(w * .36, h * .33),
        project = (x, y, z) => {
          let u = Math.cos(az) * x - Math.sin(az) * y,
            v = Math.sin(az) * x + Math.cos(az) * y;
          return [w / 2 + scale * u, h * .52 + scale * (v * Math.sin(tilt) - z * Math.cos(tilt))];
        };
      const norm = p => project(p[0], p[1], (p[2] - zlo) / zrange * 1.6 - .8);
      const faces = [];
      for (let j = 0; j < N; j++) for (let i = 0; i < N; i++) {
        const k = j * (N + 1) + i,
          vs = [pts[k], pts[k + 1], pts[k + N + 2], pts[k + N + 1]];
        const depth = vs.reduce((s, p) => s + (Math.sin(az) * p[0] + Math.cos(az) * p[1]) * Math.cos(tilt) + (p[2] - zlo) / zrange * Math.sin(tilt), 0) / 4;
        faces.push({
          vs,
          depth
        });
      }
      faces.sort((x, y) => x.depth - y.depth);
      for (const {
        vs
      } of faces) {
        const k = (vs.reduce((s, p) => s + p[2], 0) / 4 - zlo) / zrange;
        const color = `hsl(${215 - 145 * k} 62% ${42 + 18 * k}%)`;
        g.fillStyle = color;
        g.strokeStyle = '#e2e8f055';
        g.lineWidth = .45;
        g.beginPath();
        vs.map(norm).forEach(([x, y], i) => i ? g.lineTo(x, y) : g.moveTo(x, y));
        g.closePath();
        g.fill();
        g.stroke();
      }
      g.fillStyle = ink;
      g.textAlign = 'center';
      g.fillText('z = ' + spec.formula, w / 2, 13, w - 12);
      g.textAlign = 'left';
      g.fillText(`x ${fmt(xmin)}…${fmt(xmax)} · y ${fmt(ymin)}…${fmt(ymax)}`, 8, h - 12, w - 16);
      a.detail.textContent = `Height z: ${fmt(zlo)} to ${fmt(zhi)}. Axes independently normalized for display; not equal-scale geometry.`;
    }
    return a.watch(draw);
  }
  function atlas(spec, source) {
    const a = plotCardBase(spec, source, 310);
    const pts = spec.points,
      xs = pts.map(p => p[2]),
      ys = pts.map(p => p[1]);
    const mid = arr => (Math.min(...arr) + Math.max(...arr)) / 2;
    const span = arr => Math.max(...arr) - Math.min(...arr);
    const initial = clamp(Math.log2(210 / Math.max(4, span(xs), span(ys))), 0, 6);
    let zoom = initial,
      cx = mid(xs),
      cy = mid(ys),
      labels = true,
      route = false;
    const level = addRange(a.controls, 'Zoom', 0, 6, .05, zoom, x => {
      zoom = x;
      draw();
    });
    const longitude = addRange(a.controls, 'Longitude', -180, 180, .1, cx, x => {
      cx = x;
      draw();
    });
    const latitude = addRange(a.controls, 'Latitude', -90, 90, .1, cy, x => {
      cy = x;
      draw();
    });
    function button(name, action) {
      const b = el('button', '', name);
      b.onclick = () => {
        action();
        draw();
      };
      a.controls.append(b);
    }
    button("Labels", () => labels = !labels);
    if (pts.length > 1) button("Connect in order", () => route = !route);
    button("World", () => {
      zoom = 0;
      cx = cy = 0;
    });
    button("Fit points", () => {
      zoom = initial;
      cx = mid(xs);
      cy = mid(ys);
    });
    let start;
    a.canvas.style.touchAction = "none";
    a.canvas.onpointerdown = e => {
      a.canvas.setPointerCapture(e.pointerId);
      start = [e.clientX, e.clientY, cx, cy];
    };
    a.canvas.onlostpointercapture = () => start = null;
    a.canvas.onpointermove = e => {
      if (!start) return;
      const k = scale(a.canvas.getBoundingClientRect().width, 310);
      cx = clamp(start[2] - (e.clientX - start[0]) / k, -180, 180);
      cy = clamp(start[3] + (e.clientY - start[1]) / k, -90, 90);
      draw();
    };
    function scale(w, h) {
      return Math.min(w / 360, h / 180) * 2 ** zoom;
    }
    function draw() {
      const {
          w,
          h,
          g
        } = a.context(),
        k = scale(w, h);
      level.value = zoom;
      longitude.value = cx;
      latitude.value = cy;
      const X = x => w / 2 + (x - cx) * k,
        Y = y => h / 2 - (y - cy) * k;
      g.fillStyle = "#0a2941";
      g.fillRect(0, 0, w, h);
      g.fillStyle = "#246357";
      g.strokeStyle = "#74b9ac";
      g.lineWidth = .6;
      g.beginPath();
      for (const ring of land) {
        ring.forEach(([x, y], i) => i ? g.lineTo(X(x), Y(y)) : g.moveTo(X(x), Y(y)));
        g.closePath();
      }
      g.fill();
      g.stroke();
      g.beginPath();
      g.strokeStyle = "#ffffff38";
      const step = zoom > 4 ? 1 : zoom > 2 ? 5 : 30;
      for (let i = -180; i <= 180; i += step) {
        g.moveTo(X(i), Y(90));
        g.lineTo(X(i), Y(-90));
      }
      for (let i = -90; i <= 90; i += step) {
        g.moveTo(X(-180), Y(i));
        g.lineTo(X(180), Y(i));
      }
      g.stroke();
      if (route) {
        g.strokeStyle = "#ffc76d";
        g.lineWidth = 2;
        g.beginPath();
        pts.forEach(([, y, x], i) => i ? g.lineTo(X(x), Y(y)) : g.moveTo(X(x), Y(y)));
        g.stroke();
      }
      pts.forEach(([name, lat, lon], i) => {
        const x = X(lon),
          y = Y(lat);
        g.fillStyle = "#ffcc72";
        g.beginPath();
        g.arc(x, y, 5, 0, Math.PI * 2);
        g.fill();
        if (labels) {
          g.textAlign = x > w / 2 ? 'right' : 'left';
          const tx = x + (x > w / 2 ? -9 : 9),
            ty = y + (i % 2 ? 14 : -6);
          g.lineWidth = 3;
          g.strokeStyle = "#0a2941";
          g.strokeText(name, tx, ty);
          g.fillStyle = "white";
          g.fillText(name, tx, ty);
        }
      });
      a.detail.textContent = "Center " + cy.toFixed(2) + "°, " + cx.toFixed(2) + "° · " + pts.map(([n, y, x]) => n + " (" + y + ", " + x + ")").join(" · ");
    }
    return a.watch(draw);
  }
  function render(spec) {
    const source = el("pre", "localviz-hidden", JSON.stringify(spec, null, 2));
    const renderers = {
      scene: makeScene,
      plot: makeCard,
      rc: makeCard,
      mesh: meshCard,
      bars: barCard,
      points: pointsCard,
      map: atlas
    };
    if (!Object.hasOwn(renderers, spec.viz)) throw Error("Unsupported panel");
    const card = renderers[spec.viz](spec, source);
    const root = document.querySelector('main');
    const reset = el('button', '', 'Restore defaults');
    reset.onclick = () => {
      card._lvObs?.disconnect();
      card._lvDispose?.();
      render(spec);
    };
    card.append(reset);
    root.replaceChildren(card, source);
    card._lvDraw();
  }
  try {
    render(JSON.parse(document.getElementById("artifact").textContent).spec);
  } catch {
    document.querySelector("main").textContent = "Unable to display this visual. The text answer is still available.";
  }
})();
