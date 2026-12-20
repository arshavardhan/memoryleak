import { useEffect, useRef } from 'react';

interface TraceNode {
  x: number;
  y: number;
  r: number;
  kind: 'ok' | 'end' | 'warn' | 'fail' | 'bad' | 'badend';
  name: string;
  status: string;
  lat: string;
  tok: string;
}

const NODES: TraceNode[] = [
  { x: 788, y: 74, r: 0, kind: 'ok', name: 'plan.decompose', status: 'Completed', lat: '412 ms', tok: '1.8k' },
  { x: 904, y: 74, r: 0, kind: 'ok', name: 'plan.assign_tasks', status: 'Completed', lat: '208 ms', tok: '0.9k' },
  { x: 1080, y: 74, r: 0, kind: 'end', name: 'plan.finalize', status: 'Pending', lat: '—', tok: '—' },
  { x: 788, y: 133, r: 1, kind: 'ok', name: 'research.search', status: 'Completed', lat: '1.24 s', tok: '3.1k' },
  { x: 1012, y: 133, r: 1, kind: 'warn', name: 'research.summarize', status: 'Impacted — consumed bad output', lat: '640 ms', tok: '2.2k' },
  { x: 1080, y: 133, r: 1, kind: 'end', name: 'research.report', status: 'Pending', lat: '—', tok: '—' },
  { x: 876, y: 192, r: 2, kind: 'fail', name: 'analysis.compute_metrics', status: 'Failed — tool timeout at step 14', lat: '30.0 s', tok: '4.6k' },
  { x: 1012, y: 192, r: 2, kind: 'bad', name: 'analysis.chart', status: 'Blocked by upstream failure', lat: '—', tok: '—' },
  { x: 1080, y: 192, r: 2, kind: 'badend', name: 'analysis.publish', status: 'Blocked', lat: '—', tok: '—' },
  { x: 788, y: 251, r: 3, kind: 'ok', name: 'validate.schema', status: 'Completed', lat: '96 ms', tok: '0.4k' },
  { x: 904, y: 251, r: 3, kind: 'ok', name: 'validate.facts', status: 'Completed', lat: '880 ms', tok: '2.0k' },
  { x: 1012, y: 251, r: 3, kind: 'ok', name: 'validate.policy', status: 'Completed', lat: '150 ms', tok: '0.6k' },
  { x: 1080, y: 251, r: 3, kind: 'end', name: 'validate.signoff', status: 'Pending', lat: '—', tok: '—' },
];

export function HeroDiagram() {
  const vizRef = useRef<HTMLDivElement | null>(null);
  const canvasRef = useRef<HTMLCanvasElement | null>(null);
  const tipRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    const viz = vizRef.current;
    const cv = canvasRef.current;
    const tip = tipRef.current;
    if (!viz || !cv || !tip) return;

    const ctx = cv.getContext('2d');
    if (!ctx) return;

    const chips = Array.from(viz.querySelectorAll<HTMLDivElement>('.ml-chip'));
    const W = 1100;
    const H = 370;

    const C = {
      green: [61, 220, 106],
      lime: [140, 226, 92],
      teal: [46, 204, 150],
      mint: [96, 240, 140],
      amber: [240, 164, 58],
      orange: [245, 130, 50],
      red: [255, 77, 77],
    };
    const rgba = (c: number[], a: number) => `rgba(${c[0]},${c[1]},${c[2]},${a})`;
    const rand = (a: number, b: number) => a + Math.random() * (b - a);

    const agentY = [49, 123, 196, 270];
    const PORT_X = 145;
    const COL_L = 492;
    const COL_R = 608;
    const COL_CX = 550;
    const MID_Y = 160;
    const rowY = [74, 133, 192, 251];
    const X_NODE = { x: 876, y: 192 };

    const sampleCubic = (
      p0: [number, number],
      p1: [number, number],
      p2: [number, number],
      p3: [number, number],
      n: number,
    ): [number, number][] => {
      const out: [number, number][] = [];
      for (let i = 0; i <= n; i++) {
        const t = i / n;
        const u = 1 - t;
        out.push([
          u * u * u * p0[0] +
            3 * u * u * t * p1[0] +
            3 * u * t * t * p2[0] +
            t * t * t * p3[0],
          u * u * u * p0[1] +
            3 * u * u * t * p1[1] +
            3 * u * t * t * p2[1] +
            t * t * t * p3[1],
        ]);
      }
      return out;
    };

    const sampleLine = (
      x0: number,
      y0: number,
      x1: number,
      y1: number,
      step = 8,
    ): [number, number][] => {
      const n = Math.max(2, Math.round(Math.hypot(x1 - x0, y1 - y0) / step));
      const out: [number, number][] = [];
      for (let i = 0; i <= n; i++) {
        const t = i / n;
        out.push([x0 + (x1 - x0) * t, y0 + (y1 - y0) * t]);
      }
      return out;
    };

    interface Strand {
      pts: [number, number][];
      d: [number, number][];
      side: 'L' | 'R';
      agent: number;
      row: number;
      color: number[];
      base: number;
      w: number;
      phase: number;
      sp: number;
      p: number;
      ps: number;
      fadeIn: number;
      fadeOut?: number;
      fail?: boolean;
      branch?: boolean;
    }

    const strands: Strand[] = [];
    const palettes = [
      [C.green, C.teal, C.mint, C.lime, C.green, C.red],
      [C.green, C.teal, C.lime, C.mint, C.green, C.red],
      [C.amber, C.orange, C.amber, C.red, C.amber, C.green],
      [C.green, C.mint, C.teal, C.lime, C.green, C.amber],
    ];

    agentY.forEach((ay, a) => {
      const n = 7;
      for (let j = 0; j < n; j++) {
        const y0 = ay + rand(-3, 3);
        const y1 = MID_Y + (a - 1.5) * 6 + (j - n / 2) * 0.9;
        const cx1 = rand(260, 330);
        const cx2 = rand(330, 420);
        const ym = MID_Y + (y1 - MID_Y) * 0.12;
        const pts = sampleCubic(
          [PORT_X, y0],
          [cx1, y0 + rand(-8, 8)],
          [cx2, y1 + rand(-6, 6)],
          [COL_L, y1],
          70,
        ).concat(
          sampleCubic(
            [COL_L, y1],
            [COL_L + 30, y1],
            [COL_CX - 30, ym],
            [COL_CX, ym],
            16,
          ).slice(1),
        );
        const main = j === 0;
        strands.push({
          pts,
          d: pts.map((p) => [p[0], p[1]]),
          side: 'L',
          agent: a,
          row: a,
          color: main ? palettes[a][0] : palettes[a][j % palettes[a].length],
          base: main ? 0.95 : rand(0.18, 0.55),
          w: main ? 1.6 : rand(0.7, 1.1),
          phase: rand(0, 6.28),
          sp: rand(0.25, 0.9),
          p: Math.random(),
          ps: rand(0.08, 0.22),
          fadeIn: main ? 0.15 : rand(0.15, 0.55),
        });
      }
    });

    rowY.forEach((ry, r) => {
      for (let j = 0; j < 4; j++) {
        const y0 = MID_Y + (r - 1.5) * 5 + (j - 1.5) * 0.8;
        const yr = ry + (j - 1.5) * 1.1;
        const ym = MID_Y + (y0 - MID_Y) * 0.12;
        const curve = sampleCubic(
          [COL_CX, ym],
          [COL_CX + 30, ym],
          [COL_R - 30, y0],
          [COL_R, y0],
          16,
        ).concat(
          sampleCubic([COL_R, y0], [690, y0], [700, yr], [780, yr], 40).slice(
            1,
          ),
        );
        const endX = r === 2 ? X_NODE.x : 1080;
        const pts = curve.concat(sampleLine(780, yr, endX, yr).slice(1));
        const main = j === 0;
        const col =
          r === 2
            ? main
              ? C.orange
              : [C.amber, C.orange, C.red][j % 3]
            : main
              ? C.green
              : [C.green, C.teal, C.lime, C.mint][j];
        strands.push({
          pts,
          d: pts.map((p) => [p[0], p[1]]),
          side: 'R',
          agent: r,
          row: r,
          color: col,
          base: main ? 0.95 : rand(0.2, 0.5),
          w: main ? 1.6 : rand(0.7, 1),
          phase: rand(0, 6.28),
          sp: rand(0.25, 0.8),
          p: Math.random(),
          ps: rand(0.06, 0.16),
          fadeIn: 0,
          fadeOut: r === 2 ? 0 : 0.25,
        });
      }
    });

    for (let j = 0; j < 3; j++) {
      const yr = X_NODE.y + (j - 1) * 1.1;
      const pts = sampleLine(X_NODE.x, yr, 1080, yr);
      strands.push({
        pts,
        d: pts.map((p) => [p[0], p[1]]),
        side: 'R',
        agent: 2,
        row: 2,
        color: C.red,
        base: j ? rand(0.3, 0.5) : 1,
        w: j ? 0.9 : 1.7,
        phase: rand(0, 6.28),
        sp: rand(0.3, 0.8),
        p: Math.random(),
        ps: rand(0.1, 0.2),
        fadeIn: 0,
        fadeOut: 0.2,
        fail: true,
      });
    }

    const branch1 = sampleCubic(
      [X_NODE.x, X_NODE.y],
      [940, 192],
      [950, 133],
      [1012, 133],
      40,
    );
    strands.push({
      pts: branch1,
      d: branch1.map((p) => [p[0], p[1]]),
      side: 'R',
      agent: 2,
      row: 1,
      color: C.amber,
      base: 0.9,
      w: 1.4,
      phase: 0,
      sp: 0.5,
      p: 0,
      ps: 0.25,
      fadeIn: 0,
      fail: true,
      branch: true,
    });

    const branch2 = sampleLine(1012, 133, 1080, 133);
    strands.push({
      pts: branch2,
      d: branch2.map((p) => [p[0], p[1]]),
      side: 'R',
      agent: 2,
      row: 1,
      color: C.amber,
      base: 0.5,
      w: 1,
      phase: 1,
      sp: 0.5,
      p: 0,
      ps: 0.3,
      fadeIn: 0,
      fail: true,
      branch: true,
    });

    let dpr = 1;
    let scale = 1;
    const mouse = {
      x: -999,
      y: -999,
      sx: -999,
      sy: -999,
      inside: false,
      amp: 0,
      lastX: 0,
      lastY: 0,
    };
    let focus = -1;
    let hoverNode: TraceNode | null = null;
    let pinnedAgent = -1;
    const replay = { t: -1 };
    const REPLAY_DUR = 3.2;

    const resize = () => {
      const r = viz.getBoundingClientRect();
      if (r.width === 0 || r.height === 0) return;
      dpr = Math.min(window.devicePixelRatio || 1, 2);
      cv.width = Math.round(r.width * dpr);
      cv.height = Math.round(r.height * dpr);
      scale = r.width / W;
    };
    window.addEventListener('resize', resize);
    resize();

    const disp = (x: number, y: number) => {
      if (mouse.amp < 0.01) return 0;
      const dx = x - mouse.sx;
      const dy = y - mouse.sy;
      const gx = Math.exp(-(dx * dx) / (2 * 55 * 55));
      if (gx < 0.002) return 0;
      const gy = Math.exp(-(dy * dy) / (2 * 42 * 42));
      return -22 * gx * gy * mouse.amp * (hoverNode ? 0.25 : 1);
    };

    const toLogical = (e: PointerEvent): [number, number] => {
      const r = viz.getBoundingClientRect();
      return [((e.clientX - r.left) / r.width) * W, ((e.clientY - r.top) / r.height) * H];
    };

    const setFocus = (i: number) => {
      focus = i;
      chips.forEach((c) => {
        const idx = Number(c.dataset.i);
        c.classList.toggle('dim', i !== -1 && idx !== i);
      });
    };

    const showTip = (n: TraceNode) => {
      const col =
        n.kind === 'fail' || n.kind === 'bad' || n.kind === 'badend'
          ? '#ff4d4d'
          : n.kind === 'warn'
            ? '#f0a43a'
            : n.kind === 'end'
              ? '#8b96a1'
              : '#3ddc6a';
      tip.innerHTML = `<b>${n.name}</b><div class="st" style="color:${col}"><i></i>${n.status}</div>
        <div class="row"><span>Latency</span><span>${n.lat}</span></div>
        <div class="row"><span>Tokens</span><span>${n.tok}</span></div>
        ${n.kind === 'fail' ? '<div class="row" style="margin-top:6px;color:#ff8a8a"><span>Click to replay the failure</span><span></span></div>' : ''}`;
      const r = viz.getBoundingClientRect();
      const left = Math.min(r.width - 135, Math.max(135, n.x * scale));
      tip.style.left = `${left}px`;
      tip.style.top = `${n.y * scale - 24}px`;
      tip.classList.add('show');
    };
    const hideTip = () => tip.classList.remove('show');
    const startReplay = () => {
      replay.t = 0;
    };

    const onPointerMove = (e: PointerEvent) => {
      const [x, y] = toLogical(e);
      mouse.x = x;
      mouse.y = y;
      mouse.inside = true;
      if (mouse.sx < -900) {
        mouse.sx = x;
        mouse.sy = y;
      }
      hoverNode = null;
      for (const n of NODES) {
        const s = n.kind === 'fail' ? 22 : 14;
        if (Math.abs(x - n.x) < s && Math.abs(y - (n.y + disp(n.x, n.y))) < s) {
          hoverNode = n;
          break;
        }
      }
      cv.style.cursor = hoverNode ? 'pointer' : 'crosshair';
      if (hoverNode) {
        if (focus === -1 || focus === hoverNode.r) setFocus(hoverNode.r);
        showTip(hoverNode);
      } else {
        hideTip();
        if (pinnedAgent === -1 && !(e.target as HTMLElement)?.closest('.ml-chip')) {
          setFocus(-1);
        }
      }
    };

    const onPointerLeave = () => {
      mouse.inside = false;
      hoverNode = null;
      hideTip();
      if (pinnedAgent === -1) setFocus(-1);
    };

    const onCanvasClick = () => {
      if (hoverNode && (hoverNode.kind === 'fail' || hoverNode.r === 2)) {
        startReplay();
      }
    };

    viz.addEventListener('pointermove', onPointerMove);
    viz.addEventListener('pointerleave', onPointerLeave);
    cv.addEventListener('click', onCanvasClick);

    const chipCleanups: Array<() => void> = [];
    chips.forEach((ch) => {
      const i = Number(ch.dataset.i);
      const onEnter = () => setFocus(i);
      const onLeave = () => setFocus(pinnedAgent === -1 ? -1 : pinnedAgent);
      const onClick = () => {
        pinnedAgent = pinnedAgent === i ? -1 : i;
        chips.forEach((c) =>
          c.classList.toggle('on', Number(c.dataset.i) === pinnedAgent),
        );
        if (i === 2 && pinnedAgent === 2) startReplay();
        setFocus(pinnedAgent === -1 ? i : pinnedAgent);
      };
      ch.addEventListener('pointerenter', onEnter);
      ch.addEventListener('pointerleave', onLeave);
      ch.addEventListener('click', onClick);
      chipCleanups.push(() => {
        ch.removeEventListener('pointerenter', onEnter);
        ch.removeEventListener('pointerleave', onLeave);
        ch.removeEventListener('click', onClick);
      });
    });

    const initialTimer = setTimeout(startReplay, 1200);

    // 9 vertical laser-scanner beams inside Execution Recording column (COL_L..COL_R)
    const REC_LINES = 9;
    const recBeams = Array.from({ length: REC_LINES }, (_, i) => ({
      x: COL_L + 8 + (i * (COL_R - COL_L - 16)) / (REC_LINES - 1),
      jitter: (i % 3) * 14,
      phase: i * 0.65,
      scanPos: Math.random(),
      scanSpeed: 0.35 + (i % 4) * 0.11,
      dir: i % 2 === 0 ? 1 : -1,
    }));

    const roundRect = (x: number, y: number, w: number, h: number, r: number) => {
      ctx.beginPath();
      ctx.moveTo(x + r, y);
      ctx.arcTo(x + w, y, x + w, y + h, r);
      ctx.arcTo(x + w, y + h, x, y + h, r);
      ctx.arcTo(x, y + h, x, y, r);
      ctx.arcTo(x, y, x + w, y, r);
      ctx.closePath();
    };

    const strokePts = (pts: [number, number][], i0: number, i1: number) => {
      ctx.beginPath();
      ctx.moveTo(pts[i0][0], pts[i0][1]);
      for (let i = i0 + 1; i <= i1; i++) ctx.lineTo(pts[i][0], pts[i][1]);
      ctx.stroke();
    };

    let last = performance.now();
    let T = 0;
    let rafId = 0;
    let destroyed = false;

    const frame = (now: number) => {
      if (destroyed) return;
      const dt = Math.min(0.05, (now - last) / 1000);
      last = now;
      T += dt;

      const k = 1 - Math.pow(0.0008, dt);
      if (mouse.inside) {
        mouse.sx += (mouse.x - mouse.sx) * k;
        mouse.sy += (mouse.y - mouse.sy) * k;
      }
      const speed =
        Math.hypot(mouse.x - mouse.lastX, mouse.y - mouse.lastY) /
        Math.max(dt, 0.001);
      mouse.lastX = mouse.x;
      mouse.lastY = mouse.y;
      const target = mouse.inside ? Math.min(1, 0.55 + speed / 900) : 0;
      mouse.amp += (target - mouse.amp) * (1 - Math.pow(0.02, dt));

      if (replay.t >= 0) {
        replay.t += dt;
        if (replay.t > REPLAY_DUR + 1.2) replay.t = -1;
      }
      const front =
        replay.t >= 0
          ? PORT_X + (Math.min(replay.t, REPLAY_DUR) / REPLAY_DUR) * (1080 - PORT_X)
          : -1;

      ctx.setTransform(dpr * scale, 0, 0, dpr * scale, 0, 0);
      ctx.clearRect(0, 0, W, H);

      ctx.globalCompositeOperation = 'lighter';

      // --- Execution Recording 9-beam laser chamber ---
      const chamberGrad = ctx.createLinearGradient(COL_L, 0, COL_R, 0);
      chamberGrad.addColorStop(0, rgba(C.green, 0.02));
      chamberGrad.addColorStop(0.5, rgba(C.green, 0.12));
      chamberGrad.addColorStop(1, rgba(C.green, 0.02));
      ctx.fillStyle = chamberGrad;
      ctx.fillRect(COL_L, 16, COL_R - COL_L, 288);

      const cg = ctx.createRadialGradient(COL_CX, MID_Y, 0, COL_CX, MID_Y, 85);
      cg.addColorStop(0, rgba(C.mint, 0.22 + 0.06 * Math.sin(T * 2.4)));
      cg.addColorStop(1, rgba(C.mint, 0));
      ctx.fillStyle = cg;
      ctx.beginPath();
      ctx.ellipse(COL_CX, MID_Y, 85, 64, 0, 0, Math.PI * 2);
      ctx.fill();

      for (const b of recBeams) {
        const topY = 18 + b.jitter;
        const botY = 304 - b.jitter;
        const pulse = 0.28 + 0.52 * (0.5 + 0.5 * Math.sin(T * 2.2 + b.phase));

        const lg = ctx.createLinearGradient(0, topY, 0, botY);
        lg.addColorStop(0, rgba(C.green, 0));
        lg.addColorStop(0.2, rgba(C.green, pulse * 0.65));
        lg.addColorStop(0.5, rgba(C.mint, pulse));
        lg.addColorStop(0.8, rgba(C.green, pulse * 0.65));
        lg.addColorStop(1, rgba(C.green, 0));

        ctx.strokeStyle = lg;
        ctx.lineWidth = 1.4;
        ctx.beginPath();
        ctx.moveTo(b.x, topY);
        ctx.lineTo(b.x, botY);
        ctx.stroke();

        // Moving bright laser droplet / scan pulse
        b.scanPos += b.scanSpeed * dt * b.dir;
        if (b.scanPos > 1.15) b.scanPos = -0.15;
        if (b.scanPos < -0.15) b.scanPos = 1.15;

        const sy = topY + Math.max(0, Math.min(1, b.scanPos)) * (botY - topY);
        const segH = 26;
        const sg = ctx.createLinearGradient(0, sy - segH, 0, sy + segH);
        sg.addColorStop(0, rgba(C.mint, 0));
        sg.addColorStop(0.5, 'rgba(185, 255, 208, 0.95)');
        sg.addColorStop(1, rgba(C.mint, 0));

        ctx.save();
        ctx.shadowColor = rgba(C.mint, 1);
        ctx.shadowBlur = 10;
        ctx.strokeStyle = sg;
        ctx.lineWidth = 2.4;
        ctx.beginPath();
        ctx.moveTo(b.x, Math.max(topY, sy - segH));
        ctx.lineTo(b.x, Math.min(botY, sy + segH));
        ctx.stroke();

        // Bright core dot
        ctx.fillStyle = '#E6FFEE';
        ctx.beginPath();
        ctx.arc(b.x, sy, 2.1, 0, Math.PI * 2);
        ctx.fill();
        ctx.restore();
      }

      for (const s of strands) {
        const pts = s.pts;
        const d = s.d;
        for (let i = 0; i < pts.length; i++) {
          const x = pts[i][0];
          const y = pts[i][1];
          const u = i / (pts.length - 1);
          const pin =
            s.side === 'L'
              ? Math.min(1, u * 6, (1 - u) * 10)
              : Math.min(1, u * 10);
          d[i][0] = x;
          d[i][1] = y + disp(x, y) * pin;
        }
        const flick = 0.55 + 0.45 * Math.sin(T * s.sp + s.phase);
        let a = s.base * (s.w > 1.3 ? 0.75 + 0.25 * flick : flick);
        let dim = 1;
        if (focus !== -1) {
          const mine =
            s.side === 'L'
              ? s.agent === focus
              : s.row === focus || (focus === 2 && Boolean(s.fail));
          dim = mine ? 1.35 : 0.18;
        }
        if (s.branch && focus !== 2 && replay.t < 0) a *= 0.55;
        a = Math.min(1, a * dim);

        const x0 = pts[0][0];
        const x1 = pts[pts.length - 1][0];
        const g = ctx.createLinearGradient(x0, 0, x1, 0);
        g.addColorStop(0, rgba(s.color, s.side === 'L' ? a * 0.15 : a));
        g.addColorStop(Math.max(0.01, s.fadeIn || 0.01), rgba(s.color, a));
        g.addColorStop(s.fadeOut ? 1 - s.fadeOut : 0.99, rgba(s.color, a));
        g.addColorStop(1, rgba(s.color, s.fadeOut ? a * 0.35 : a));
        ctx.strokeStyle = g;
        ctx.lineWidth = s.w;
        strokePts(d, 0, d.length - 1);

        s.p += s.ps * dt * (focus !== -1 && dim > 1 ? 1.8 : 1);
        if (s.p > 1.25) s.p = -0.25;
        const segLen = 0.14;
        const i0 = Math.max(0, Math.floor((s.p - segLen) * (d.length - 1)));
        const i1 = Math.min(d.length - 1, Math.floor(s.p * (d.length - 1)));
        if (i1 > i0 && a > 0.12) {
          ctx.save();
          ctx.shadowColor = rgba(s.color, 1);
          ctx.shadowBlur = 8;
          const pg = ctx.createLinearGradient(d[i0][0], 0, d[i1][0] + 0.01, 0);
          pg.addColorStop(0, rgba(s.color, 0));
          pg.addColorStop(1, rgba(s.color, Math.min(1, a * 1.3)));
          ctx.strokeStyle = pg;
          ctx.lineWidth = s.w + 0.8;
          strokePts(d, i0, i1);
          ctx.restore();
        }

        if (front > 0 && (s.agent === 2 || s.fail) && s.w > 1.2) {
          let iEnd = -1;
          for (let i = 0; i < d.length; i++) {
            if (d[i][0] <= front) iEnd = i;
            else break;
          }
          if (s.fail && front < X_NODE.x) iEnd = -1;
          if (iEnd > 0) {
            ctx.save();
            ctx.shadowColor = rgba(s.fail ? C.red : C.amber, 1);
            ctx.shadowBlur = 14;
            ctx.strokeStyle = rgba(s.fail ? C.red : [255, 200, 120], 0.95);
            ctx.lineWidth = 2.2;
            strokePts(d, 0, iEnd);
            ctx.restore();
          }
        }
      }

      ctx.globalCompositeOperation = 'source-over';
      ctx.strokeStyle = 'rgba(255,255,255,.28)';
      ctx.lineWidth = 1.2;
      [
        [472, 4, 1, 1],
        [628, 4, -1, 1],
        [472, 316, 1, -1],
        [628, 316, -1, -1],
      ].forEach(([x, y, sx, sy]) => {
        ctx.beginPath();
        ctx.moveTo(x, y + 14 * sy);
        ctx.lineTo(x, y);
        ctx.lineTo(x + 14 * sx, y);
        ctx.stroke();
      });

      for (const n of NODES) {
        const y = n.y + disp(n.x, n.y);
        const isHover = hoverNode === n;
        let na = 1;
        if (focus !== -1 && n.r !== focus && !(focus === 2 && n.kind === 'warn')) {
          na = 0.3;
        }
        ctx.globalAlpha = na;
        if (n.kind === 'fail') {
          const hit = front >= X_NODE.x || replay.t < 0;
          const pulse = 0.5 + 0.5 * Math.sin(T * 3.2);
          const s = 34 + (isHover ? 4 : 0);
          ctx.save();
          ctx.shadowColor = rgba(C.red, 1);
          ctx.shadowBlur =
            (hit ? 16 + 14 * pulse : 6) +
            (replay.t > 0 && Math.abs(front - X_NODE.x) < 40 ? 30 : 0);
          roundRect(n.x - s / 2, y - s / 2, s, s, 8);
          ctx.fillStyle = 'rgba(60,12,14,.92)';
          ctx.fill();
          ctx.strokeStyle = rgba(C.red, hit ? 1 : 0.6);
          ctx.lineWidth = 2;
          ctx.stroke();
          ctx.restore();
          ctx.strokeStyle = '#ffd6d6';
          ctx.lineWidth = 2;
          ctx.lineCap = 'round';
          ctx.beginPath();
          ctx.moveTo(n.x - 6, y - 6);
          ctx.lineTo(n.x + 6, y + 6);
          ctx.moveTo(n.x + 6, y - 6);
          ctx.lineTo(n.x - 6, y + 6);
          ctx.stroke();
          ctx.lineCap = 'butt';
          const rp = (T * 0.8) % 1;
          ctx.strokeStyle = rgba(C.red, 0.5 * (1 - rp));
          ctx.lineWidth = 1.2;
          roundRect(
            n.x - s / 2 - rp * 16,
            y - s / 2 - rp * 16,
            s + rp * 32,
            s + rp * 32,
            8 + rp * 6,
          );
          ctx.stroke();
        } else {
          const bad = n.kind === 'bad' || n.kind === 'badend';
          const blocked = bad && (replay.t < 0 || front >= n.x);
          const col = bad
            ? C.red
            : n.kind === 'warn' &&
                (focus === 2 || (replay.t >= 0 && front > 1000))
              ? C.amber
              : C.green;
          const s = 18 + (isHover ? 4 : 0);
          ctx.save();
          ctx.shadowColor = rgba(col, 1);
          ctx.shadowBlur = isHover ? 16 : 7;
          roundRect(n.x - s / 2, y - s / 2, s, s, 4);
          ctx.fillStyle = '#0d1210';
          ctx.fill();
          ctx.strokeStyle = rgba(col, bad && !blocked ? 0.35 : 0.95);
          ctx.lineWidth = 1.5;
          ctx.stroke();
          ctx.restore();
          if (n.kind !== 'end' && n.kind !== 'badend') {
            ctx.fillStyle = rgba(
              col,
              bad && !blocked ? 0.25 : 0.55 + 0.2 * Math.sin(T * 2 + n.x),
            );
            roundRect(n.x - 4.5, y - 4.5, 9, 9, 2);
            ctx.fill();
          }
        }
        ctx.globalAlpha = 1;
      }

      ctx.strokeStyle = 'rgba(255,255,255,.28)';
      ctx.lineWidth = 1;
      ctx.fillStyle = '#b7bfc7';
      ctx.font = '500 15px Inter, system-ui, sans-serif';
      ctx.textAlign = 'center';
      [
        [28, 402, 'Multi-agent execution'],
        [460, 638, 'Execution recording'],
        [706, 1090, 'Trace,  failure and impact'],
      ].forEach(([a, b, t]) => {
        ctx.beginPath();
        ctx.moveTo(a as number, 328);
        ctx.lineTo(a as number, 338);
        ctx.lineTo(b as number, 338);
        ctx.lineTo(b as number, 328);
        ctx.stroke();
        ctx.fillText(t as string, ((a as number) + (b as number)) / 2, 366);
      });

      rafId = requestAnimationFrame(frame);
    };

    rafId = requestAnimationFrame(frame);

    return () => {
      destroyed = true;
      cancelAnimationFrame(rafId);
      clearTimeout(initialTimer);
      window.removeEventListener('resize', resize);
      viz.removeEventListener('pointermove', onPointerMove);
      viz.removeEventListener('pointerleave', onPointerLeave);
      cv.removeEventListener('click', onCanvasClick);
      chipCleanups.forEach((fn) => fn());
    };
  }, []);

  return (
    <div className="w-full">
      <div ref={vizRef} className="ml-viz">
        <canvas ref={canvasRef} />
        <div className="ml-chip" data-i="0" style={{ top: '13.2%' }}>
          <svg viewBox="0 0 24 24" fill="none" strokeWidth="1.6" strokeLinejoin="round">
            <path d="M12 3l9 5-9 5-9-5 9-5z" />
            <path d="M3 12l9 5 9-5" />
            <path d="M3 16l9 5 9-5" />
          </svg>
          Planner
        </div>
        <div className="ml-chip" data-i="1" style={{ top: '33.2%' }}>
          <svg viewBox="0 0 24 24" fill="none" strokeWidth="1.8" strokeLinecap="round">
            <circle cx="10.5" cy="10.5" r="7" />
            <path d="M16 16l5 5" />
          </svg>
          Research
        </div>
        <div className="ml-chip" data-i="2" style={{ top: '53%' }}>
          <svg viewBox="0 0 24 24" fill="none" strokeWidth="1.6">
            <rect x="3" y="14" width="4" height="7" rx="1" />
            <rect x="10" y="9" width="4" height="12" rx="1" />
            <rect x="17" y="4" width="4" height="17" rx="1" />
          </svg>
          Analysis
        </div>
        <div className="ml-chip" data-i="3" style={{ top: '73%' }}>
          <svg viewBox="0 0 24 24" fill="none" strokeWidth="1.6" strokeLinejoin="round">
            <path d="M12 3l8 3v6c0 5-3.5 8-8 9-4.5-1-8-4-8-9V6l8-3z" />
            <path d="M8.5 12l2.5 2.5 4.5-5" />
          </svg>
          Validator
        </div>
        <div ref={tipRef} className="ml-tip" />
      </div>
      <p className="mt-1 text-center text-[12px] text-[#5f6a75]">
        Move your cursor through the lines · hover an agent or a node · click the ✕ to replay the failure
      </p>
    </div>
  );
}
