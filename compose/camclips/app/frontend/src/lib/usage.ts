/** How much data the page uses, from the browser's own account of what it fetched. */
import { useEffect, useState } from "react";

export function useUsage(): { rate: number; used: number } {
  const [usage, setUsage] = useState({ rate: 0, used: 0 });
  useEffect(() => {
    let used = 0;
    // Bytes of each of the last seconds: a segment comes once a second, so one second alone would jump.
    const last: number[] = [];
    let now = 0;
    const observer = new PerformanceObserver((list) => {
      for (const entry of list.getEntries()) now += (entry as PerformanceResourceTiming).transferSize || 0;
      performance.clearResourceTimings();
    });
    observer.observe({ type: "resource", buffered: true });
    const timer = window.setInterval(() => {
      used += now;
      last.push(now);
      now = 0;
      if (last.length > 4) last.shift();
      const rate = (last.reduce((a, b) => a + b, 0) * 8) / last.length / 1000;
      setUsage((was) => (was.used === used && was.rate === rate ? was : { rate, used }));
    }, 1000);
    return () => {
      observer.disconnect();
      window.clearInterval(timer);
    };
  }, []);
  return usage;
}
