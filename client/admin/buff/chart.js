// Hand-written SVG time-series chart ported from Server Control LineChart.tsx.
// Strictly uses SVG attributes and CSS classes (no inline style="" attributes for CSP compliance).
const SVG_NS = 'http://www.w3.org/2000/svg';

function svgEl(tag, attrs = {}) {
  const node = document.createElementNS(SVG_NS, tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (v != null) node.setAttribute(k, String(v));
  }
  return node;
}

function el(tag, text, className) {
  const node = document.createElement(tag);
  if (text != null) node.textContent = String(text);
  if (className) node.className = className;
  return node;
}

const clockLabel = (ms, windowMs) => {
  const d = new Date(ms);
  if (windowMs >= 172800000) {
    return d.toLocaleDateString('vi-VN', {day: '2-digit', month: '2-digit'});
  }
  return d.toLocaleTimeString('vi-VN', {hour: '2-digit', minute: '2-digit'});
};

export function renderLineChart(container, {
  label,
  times,
  series,
  windowMs = 3600_000,
  maxGapMs = 120_000,
  format = v => String(Math.round(v)),
  minTop = 4,
  height = 220,
}) {
  container.replaceChildren();
  const chartWrap = el('div', null, 'chart');

  const legend = el('ul', null, 'legend');
  for (const s of series) {
    const li = el('li');
    li.append(el('span', null, `swatch ${s.swatchClass || 'swatch-s1'}`), document.createTextNode(s.label));
    legend.append(li);
  }
  chartWrap.append(legend);

  const plot = el('div', null, 'chart-plot');
  chartWrap.append(plot);
  container.append(chartWrap);

  if (!times || times.length === 0) {
    plot.append(el('p', 'Đang chờ mẫu dữ liệu người chơi đầu tiên…', 'chart-empty'));
    return;
  }

  const width = Math.max(320, Math.floor(plot.clientWidth || container.clientWidth || 640));
  const end = times.at(-1) || Date.now();
  const start = end - windowMs;
  const allVals = series.flatMap(s => s.values.filter(v => v != null));
  const dataMax = Math.max(minTop, ...allVals);
  const top = 2 ** Math.ceil(Math.log2(dataMax));
  const ticks = [0, 0.25, 0.5, 0.75, 1].map(f => f * top);

  const charW = 7;
  const longest = texts => Math.max(0, ...texts.map(t => t.length)) * charW;
  const lastOf = s => s.values.at(-1);
  const direct = width >= 480;
  const pad = {
    top: 12,
    bottom: 24,
    left: longest(ticks.map(format)) + 14,
    right: direct
      ? longest(series.map(s => (lastOf(s) == null ? '' : `${s.label} ${format(lastOf(s))}`))) + 20
      : 14,
  };
  const iw = Math.max(40, width - pad.left - pad.right);
  const ih = height - pad.top - pad.bottom;
  const x = t => pad.left + ((t - start) / Math.max(1, windowMs)) * iw;
  const y = v => pad.top + ih - (Math.min(v, top) / Math.max(1, top)) * ih;

  const svg = svgEl('svg', {width, height, viewBox: `0 0 ${width} ${height}`, role: 'img', 'aria-label': label});

  for (const v of ticks) {
    svg.append(svgEl('line', {class: 'chart-grid', x1: pad.left, x2: pad.left + iw, y1: y(v), y2: y(v)}));
    const txt = svgEl('text', {class: 'chart-axis', x: pad.left - 8, y: y(v), dy: '0.32em', 'text-anchor': 'end'});
    txt.textContent = format(v);
    svg.append(txt);
  }

  const xTicks = iw >= 260
    ? [[start, 'start'], [start + windowMs / 2, 'middle'], [end, 'end']]
    : [[start, 'start'], [end, 'end']];
  for (const [t, anchor] of xTicks) {
    const txt = svgEl('text', {class: 'chart-axis', x: x(t), y: height - 6, 'text-anchor': anchor});
    txt.textContent = clockLabel(t, windowMs);
    svg.append(txt);
  }

  for (const s of series) {
    let d = '';
    let prev = null;
    s.values.forEach((v, i) => {
      const t = times[i];
      if (v == null || t < start) {
        prev = null;
        return;
      }
      const cmd = prev != null && (t - prev) <= maxGapMs ? 'L' : 'M';
      d += `${cmd}${x(t).toFixed(1)},${y(v).toFixed(1)}`;
      prev = t;
    });
    if (d) {
      svg.append(svgEl('path', {
        d,
        fill: 'none',
        stroke: s.stroke,
        'stroke-width': 2,
        'stroke-linejoin': 'round',
      }));
    }
    const lastV = lastOf(s);
    if (lastV != null) {
      svg.append(svgEl('circle', {class: 'chart-dot', cx: x(end), cy: y(lastV), r: 4, fill: s.stroke}));
      if (direct) {
        const lbl = svgEl('text', {class: 'chart-label', x: pad.left + iw + 10, y: y(lastV), dy: '0.32em'});
        lbl.textContent = `${s.label} ${format(lastV)}`;
        svg.append(lbl);
      }
    }
  }

  const crosshair = svgEl('line', {class: 'chart-crosshair', x1: 0, x2: 0, y1: pad.top, y2: pad.top + ih, visibility: 'hidden'});
  svg.append(crosshair);
  const hoverDots = series.map(s => {
    const dot = svgEl('circle', {class: 'chart-dot', cx: 0, cy: 0, r: 4, fill: s.stroke, visibility: 'hidden'});
    svg.append(dot);
    return dot;
  });

  const tip = el('div', null, 'chart-tip tip-left');
  tip.hidden = true;
  plot.append(svg, tip);

  svg.addEventListener('pointermove', event => {
    const px = event.clientX - svg.getBoundingClientRect().left;
    let best = -1;
    for (let i = 0; i < times.length; i++) {
      if (times[i] >= start && (best < 0 || Math.abs(x(times[i]) - px) < Math.abs(x(times[best]) - px))) {
        best = i;
      }
    }
    if (best < 0) {
      crosshair.setAttribute('visibility', 'hidden');
      hoverDots.forEach(d => d.setAttribute('visibility', 'hidden'));
      tip.hidden = true;
      return;
    }
    const hx = x(times[best]);
    crosshair.setAttribute('x1', hx);
    crosshair.setAttribute('x2', hx);
    crosshair.setAttribute('visibility', 'visible');
    tip.classList.toggle('tip-right', hx < width / 2);
    tip.classList.toggle('tip-left', hx >= width / 2);
    tip.replaceChildren(el('p', new Date(times[best]).toLocaleString('vi-VN'), 'mono'));
    series.forEach((s, idx) => {
      const val = s.values[best];
      const dot = hoverDots[idx];
      if (val == null) {
        dot.setAttribute('visibility', 'hidden');
      } else {
        dot.setAttribute('cx', hx);
        dot.setAttribute('cy', y(val));
        dot.setAttribute('visibility', 'visible');
      }
      const line = el('p');
      line.append(
        el('span', null, `swatch ${s.swatchClass || 'swatch-s1'}`),
        document.createTextNode(`${s.label} `),
        el('strong', val == null ? 'N/A' : format(val), 'mono'),
      );
      tip.append(line);
    });
    tip.hidden = false;
  });

  svg.addEventListener('pointerleave', () => {
    crosshair.setAttribute('visibility', 'hidden');
    hoverDots.forEach(d => d.setAttribute('visibility', 'hidden'));
    tip.hidden = true;
  });
}
