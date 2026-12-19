import { useEffect, useRef } from "react";

import globeDots from "@/data/globe-dots.json";

const CITIES: Array<{ name: string; lat: number; lon: number }> = [
  { name: "KAKINADA", lat: 16.9891, lon: 82.2475 },
  { name: "DUBAI", lat: 25.2048, lon: 55.2708 },
  { name: "SINGAPORE", lat: 1.3521, lon: 103.8198 },
];

const ARCS: Array<[number, number]> = [
  [0, 1], // Kakinada <-> Dubai
  [0, 2], // Kakinada <-> Singapore
  [1, 2], // Dubai <-> Singapore
];

function toRad(deg: number): number {
  return (deg * Math.PI) / 180;
}

function project(
  lat: number,
  lon: number,
  rotLon: number,
  rotLat: number,
  radius: number,
  cx: number,
  cy: number
) {
  const phi = toRad(lat);
  const lam = toRad(lon - rotLon);
  const phi0 = toRad(rotLat);

  const cosPhi = Math.cos(phi);
  const sinPhi = Math.sin(phi);
  const cosPhi0 = Math.cos(phi0);
  const sinPhi0 = Math.sin(phi0);

  const z = sinPhi0 * sinPhi + cosPhi0 * cosPhi * Math.cos(lam);
  const x = cx + radius * cosPhi * Math.sin(lam);
  const y = cy - radius * (cosPhi0 * sinPhi - sinPhi0 * cosPhi * Math.cos(lam));
  return { x, y, z };
}

export function Globe() {
  const canvasRef = useRef<HTMLCanvasElement | null>(null);

  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas) return;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;

    const prefersReduced = window.matchMedia(
      "(prefers-reduced-motion: reduce)"
    ).matches;

    let rafId = 0;
    // Start centered roughly around India/Arabian Sea/SE Asia so all 3 cities shine immediately.
    let rotLon = 80;
    const rotLat = 16;

    const draw = () => {
      const dpr = Math.min(window.devicePixelRatio || 1, 2);
      const rect = canvas.getBoundingClientRect();
      const size = Math.max(240, Math.min(rect.width || 440, 520));
      if (canvas.width !== Math.round(size * dpr) || canvas.height !== Math.round(size * dpr)) {
        canvas.width = Math.round(size * dpr);
        canvas.height = Math.round(size * dpr);
      }

      ctx.save();
      ctx.scale(dpr, dpr);
      ctx.clearRect(0, 0, size, size);

      const cx = size / 2;
      const cy = size / 2;
      const radius = size * 0.41;

      // Subtle globe disc & hairline ring
      ctx.beginPath();
      ctx.arc(cx, cy, radius, 0, Math.PI * 2);
      ctx.fillStyle = "#f9faff";
      ctx.fill();
      ctx.strokeStyle = "#d9dbe0";
      ctx.lineWidth = 1;
      ctx.stroke();

      // Faint latitude rings
      ctx.strokeStyle = "rgba(47, 99, 255, 0.08)";
      for (const latLine of [-30, 0, 30]) {
        ctx.beginPath();
        let started = false;
        for (let lon = -180; lon <= 180; lon += 6) {
          const p = project(latLine, lon, rotLon, rotLat, radius, cx, cy);
          if (p.z > 0) {
            if (!started) {
              ctx.moveTo(p.x, p.y);
              started = true;
            } else {
              ctx.lineTo(p.x, p.y);
            }
          } else {
            started = false;
          }
        }
        ctx.stroke();
      }

      // Land dots
      for (const dot of globeDots as Array<[number, number]>) {
        const p = project(dot[0], dot[1], rotLon, rotLat, radius, cx, cy);
        if (p.z <= 0) continue;
        const alpha = 0.18 + p.z * 0.52;
        ctx.fillStyle = `rgba(17, 17, 17, ${alpha.toFixed(2)})`;
        ctx.beginPath();
        ctx.arc(p.x, p.y, 1.55 + p.z * 0.65, 0, Math.PI * 2);
        ctx.fill();
      }

      // Cobalt route arcs connecting Kakinada, Dubai, and Singapore
      for (const [i, j] of ARCS) {
        const a = CITIES[i];
        const b = CITIES[j];
        const pa = project(a.lat, a.lon, rotLon, rotLat, radius, cx, cy);
        const pb = project(b.lat, b.lon, rotLon, rotLat, radius, cx, cy);
        if (pa.z < -0.15 && pb.z < -0.15) continue;

        const mx = (pa.x + pb.x) / 2;
        const my = (pa.y + pb.y) / 2;
        const dist = Math.hypot(pb.x - pa.x, pb.y - pa.y);
        const ctrlX = cx + (mx - cx) * 1.15;
        const ctrlY = cy + (my - cy) * 1.15 - dist * 0.24;

        ctx.beginPath();
        ctx.moveTo(pa.x, pa.y);
        ctx.quadraticCurveTo(ctrlX, ctrlY, pb.x, pb.y);
        ctx.strokeStyle = "rgba(47, 99, 255, 0.85)";
        ctx.lineWidth = 1.6;
        ctx.stroke();
      }

      // City pins & uppercase mono labels
      ctx.font = '600 10px "JetBrains Mono", monospace';
      for (const city of CITIES) {
        const p = project(city.lat, city.lon, rotLon, rotLat, radius, cx, cy);
        if (p.z <= 0.05) continue;

        // Halo
        ctx.beginPath();
        ctx.arc(p.x, p.y, 7, 0, Math.PI * 2);
        ctx.fillStyle = "rgba(47, 99, 255, 0.16)";
        ctx.fill();

        // Pin
        ctx.beginPath();
        ctx.arc(p.x, p.y, 3.5, 0, Math.PI * 2);
        ctx.fillStyle = "#2f63ff";
        ctx.fill();

        // Label
        const labelX = p.x + 9;
        const labelY = p.y + 3;
        ctx.fillStyle = "#111111";
        ctx.fillText(city.name, labelX, labelY);
      }

      ctx.restore();
    };

    const tick = () => {
      rotLon += 0.14;
      draw();
      if (!prefersReduced) {
        rafId = window.requestAnimationFrame(tick);
      }
    };

    draw();
    if (!prefersReduced) {
      rafId = window.requestAnimationFrame(tick);
    }

    const onResize = () => draw();
    window.addEventListener("resize", onResize);
    return () => {
      window.removeEventListener("resize", onResize);
      window.cancelAnimationFrame(rafId);
    };
  }, []);

  return (
    <div className="relative flex items-center justify-center w-full max-w-[460px] mx-auto aspect-square">
      <canvas
        ref={canvasRef}
        className="h-full w-full"
        aria-label="Global network dotted globe showing Kakinada, Dubai, and Singapore"
      />
    </div>
  );
}
