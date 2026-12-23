import { useEffect, useRef, type PropsWithChildren } from 'react';

export function AuthenticationPageLayout({ children }: PropsWithChildren) {
  const pageRef = useRef<HTMLElement>(null);

  useEffect(() => {
    const page = pageRef.current;
    if (
      !page ||
      !window.matchMedia('(hover: hover) and (pointer: fine)').matches ||
      window.matchMedia('(prefers-reduced-motion: reduce)').matches
    )
      return;

    const orbits = Array.from(page.querySelectorAll<HTMLElement>('.auth-orbit'));
    const measureOrbits = () =>
      orbits.map((orbit) => {
        const bounds = orbit.getBoundingClientRect();
        return {
          centerX: bounds.left + bounds.width / 2,
          centerY: bounds.top + bounds.height / 2,
          radius: bounds.width / 2,
        };
      });
    let orbitMetrics = measureOrbits();
    const lastScales = new Float32Array(orbits.length).fill(1);
    let frame: number | null = null;

    const resetOrbits = () => {
      orbits.forEach((orbit, index) => {
        if (lastScales[index] === 1) return;
        orbit.style.transform = 'scale(1)';
        lastScales[index] = 1;
      });
    };

    const handlePointerMove = (event: PointerEvent) => {
      if (frame !== null) return;
      const { clientX, clientY } = event;

      frame = window.requestAnimationFrame(() => {
        frame = null;
        orbits.forEach((orbit, index) => {
          const metric = orbitMetrics[index];
          const distanceToRing = Math.abs(
            Math.hypot(clientX - metric.centerX, clientY - metric.centerY) - metric.radius,
          );
          const proximity = Math.max(0, 1 - distanceToRing / 110);
          const nextScale = 1 + proximity * 0.04;
          if (Math.abs(nextScale - lastScales[index]) < 0.001) return;
          orbit.style.transform = `scale(${nextScale})`;
          lastScales[index] = nextScale;
        });
      });
    };

    const refreshMetrics = () => {
      orbitMetrics = measureOrbits();
      resetOrbits();
    };

    page.addEventListener('pointermove', handlePointerMove, { passive: true });
    page.addEventListener('pointerenter', refreshMetrics, { passive: true });
    page.addEventListener('pointerleave', resetOrbits, { passive: true });
    window.addEventListener('resize', refreshMetrics, { passive: true });

    return () => {
      page.removeEventListener('pointermove', handlePointerMove);
      page.removeEventListener('pointerenter', refreshMetrics);
      page.removeEventListener('pointerleave', resetOrbits);
      window.removeEventListener('resize', refreshMetrics);
      if (frame !== null) window.cancelAnimationFrame(frame);
    };
  }, []);

  return (
    <main ref={pageRef} className="auth-page">
      <div className="auth-orbit auth-orbit-one" />
      <div className="auth-orbit auth-orbit-two" />
      <div className="auth-orbit auth-orbit-three" />
      <div className="auth-orbit auth-orbit-four" />
      <div className="auth-orbit auth-orbit-five" />
      <div className="auth-orbit auth-orbit-six" />
      {children}
    </main>
  );
}
