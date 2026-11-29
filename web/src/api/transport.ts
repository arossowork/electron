// The single place where the SPA touches the network. In demo mode (`VITE_DEMO=1`, `npm run dev:demo`) requests are
// answered from in-memory fixtures instead (src/demo/). Vite replaces `import.meta.env.VITE_DEMO` at build time, so
// the branch and the dynamically imported demo chunk are dropped from a production build.

export const isDemo: boolean = import.meta.env.VITE_DEMO === "1";

/** `fetch` for the API: the real one, or the demo fixtures. `fetch` is read at call time (tests stub the global). */
export async function netFetch(input: string, init?: RequestInit): Promise<Response> {
  if (import.meta.env.VITE_DEMO === "1") {
    const { demoFetch } = await import("../demo/fetch");
    return demoFetch(input, init);
  }
  return fetch(input, init);
}

/** Demo mode only: a note the viewers add to "not available", set by the demo chunk when generated files are missing. */
export const demoNotice = { assets: "" };
