/** Start MSW only for explicit local mock mode. Production builds never enable it. */
export function mockModeEnabled(env = import.meta.env) {
  return Boolean(env?.DEV) && env?.VITE_USE_MSW === "1";
}

export async function enableMocking() {
  if (!import.meta.env.DEV || import.meta.env.VITE_USE_MSW !== "1") {
    return;
  }
  const { worker } = await import("./browser.js");
  await worker.start({
    onUnhandledRequest: "bypass",
    quiet: false,
  });
}
