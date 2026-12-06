import Lenis from 'lenis';
import { gsap } from 'gsap';
import { ScrollTrigger } from 'gsap/ScrollTrigger';
import { useGSAP } from '@gsap/react';
import 'lenis/dist/lenis.css';

// Module registration and one shared ticker keep React StrictMode safe.
gsap.registerPlugin(ScrollTrigger, useGSAP);

let lenis = null;
let tick = null;
let unsubscribeScroll = null;

export function initSmoothScroll() {
  if (typeof window === 'undefined') return null;
  if (window.matchMedia('(prefers-reduced-motion: reduce)').matches) return null;
  if (lenis) return lenis;

  lenis = new Lenis({ lerp: 0.1, smoothWheel: true, syncTouch: false });
  const instance = lenis;
  unsubscribeScroll = instance.on('scroll', ScrollTrigger.update);
  tick = (time) => instance.raf(time * 1000);
  gsap.ticker.add(tick);
  gsap.ticker.lagSmoothing(0);
  return instance;
}

export function getLenis() {
  return lenis;
}

export function destroySmoothScroll() {
  if (tick) gsap.ticker.remove(tick);
  unsubscribeScroll?.();
  lenis?.destroy();
  lenis = null;
  tick = null;
  unsubscribeScroll = null;
  gsap.ticker.lagSmoothing(500, 33);
}

if (import.meta.hot) import.meta.hot.dispose(destroySmoothScroll);
