import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { StrictMode } from "react";
import { createRoot } from "react-dom/client";
import { BrowserRouter } from "react-router";
import "./index.css";
import { App } from "./App";
import { reloadBlocked, setUpdateAvailable } from "./components/UpdateNotice";
import { startFrontendUpdates } from "./lib/frontendUpdates";
import { watchMutations } from "./lib/updateWork";

const queryClient = new QueryClient();

if (import.meta.env.PROD) {
	// Capture the original shell before React populates #root.
	watchMutations(queryClient);
	startFrontendUpdates(reloadBlocked, setUpdateAvailable);
}

// biome-ignore lint/style/noNonNullAssertion: #root is statically present in index.html
createRoot(document.getElementById("root")!).render(
	<StrictMode>
		<QueryClientProvider client={queryClient}>
			<BrowserRouter>
				<App />
			</BrowserRouter>
		</QueryClientProvider>
	</StrictMode>,
);
