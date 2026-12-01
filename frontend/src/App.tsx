import { useEffect, useState } from "react";

export function App() {
  const [status, setStatus] = useState("checking…");

  useEffect(() => {
    const controller = new AbortController();
    fetch("/api/health", { signal: controller.signal })
      .then((response) => setStatus(response.ok ? "available" : "unavailable"))
      .catch(() => {
        if (!controller.signal.aborted) setStatus("unavailable");
      });
    return () => controller.abort();
  }, []);

  return (
    <main>
      <h1>tutogen</h1>
      <p>API: {status}</p>
    </main>
  );
}
