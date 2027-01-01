import { afterEach, expect, test, vi } from "vitest";
import { startFrontendUpdates } from "./lib/frontendUpdates";
import { watchMutations } from "./lib/updateWork";

const render = vi.hoisted(() => vi.fn());
vi.mock("react-dom/client", () => ({
	createRoot: () => ({ render }),
}));
vi.mock("./lib/frontendUpdates", () => ({ startFrontendUpdates: vi.fn() }));
vi.mock("./lib/updateWork", () => ({ watchMutations: vi.fn() }));

afterEach(() => {
	vi.unstubAllEnvs();
	vi.resetModules();
	vi.clearAllMocks();
});

test("development startup skips update detection and mutation tracking", async () => {
	vi.stubEnv("PROD", false);
	await import("./main");
	expect(startFrontendUpdates).not.toHaveBeenCalled();
	expect(watchMutations).not.toHaveBeenCalled();
});

test("production starts tracking and captures the shell once before render", async () => {
	vi.stubEnv("PROD", true);
	await import("./main");
	expect(watchMutations).toHaveBeenCalledOnce();
	expect(startFrontendUpdates).toHaveBeenCalledOnce();
	expect(watchMutations).toHaveBeenCalledBefore(
		vi.mocked(startFrontendUpdates),
	);
	expect(startFrontendUpdates).toHaveBeenCalledBefore(render);
});
