import { useId, useState } from "react";
import type {
	PlexRouteResult,
	PlexRouteStatus,
	RuntimeSettings,
} from "../lib/api";
import { copyText } from "./PlexConnect";

const HEALTH_LABELS: Record<PlexRouteStatus["health"], string> = {
	untested: "Untested",
	working: "Working",
	fallback: "Fallback (using another connection)",
	unavailable: "Unavailable",
};

/** `draftRoute`: undefined leaves the saved choice alone, null resets it. */
export function PlexRoutes({
	savedRoute,
	draftRoute,
	status,
	results,
	locked,
	disabled,
	onChange,
}: {
	savedRoute: RuntimeSettings["plex_route"];
	draftRoute: RuntimeSettings["plex_route"];
	status: PlexRouteStatus | undefined;
	results: PlexRouteResult[];
	locked: boolean;
	disabled: boolean;
	onChange: (route: RuntimeSettings["plex_route"]) => void;
}) {
	const resetHintId = useId();
	const [copy, setCopy] = useState<{ routeId: string; ok: boolean } | null>(
		null,
	);
	const selectedRoute = draftRoute === undefined ? savedRoute : draftRoute;
	const source = locked ? "Environment" : savedRoute ? "Saved" : "Automatic";

	async function copyRoute(routeId: string) {
		setCopy(null);
		setCopy({ routeId, ok: await copyText(routeId) });
	}

	return (
		<fieldset className="mt-5 text-app-text">
			<legend className="font-semibold">Plex connection</legend>
			<p>Source: {source}</p>
			<p>Health: {HEALTH_LABELS[status?.health ?? "untested"]}</p>
			{status?.last_success_ms != null && (
				<p>Last successful identity check: {status.last_success_ms} ms</p>
			)}
			<p className="mt-2 text-sm text-app-subtle">
				Test Plex to compare connections, then choose one to try first for the
				household. Other connections remain available as a fallback.
			</p>
			{locked && (
				<p className="mt-2 text-sm text-app-subtle">
					The Plex connection is controlled by TASTERR_PLEX_ROUTE.
				</p>
			)}
			{results.length > 0 && (
				<ul className="mt-3 flex flex-col gap-2">
					{results.map(({ label, route_id: routeId, latency_ms: latency }) => (
						<li
							key={label}
							className="rounded border border-app-border bg-app-surface px-3 text-sm"
						>
							{routeId === null ? (
								<p className="flex min-h-11 items-center text-app-subtle">
									{label}: Failed
								</p>
							) : (
								<>
									<div className="flex flex-wrap items-center justify-between gap-x-4">
										<label className="flex min-h-11 items-center gap-3">
											<input
												type="radio"
												name="plex-route"
												checked={selectedRoute === routeId}
												disabled={disabled || locked}
												onChange={() => onChange(routeId)}
											/>
											{label}: {latency} ms
										</label>
										<button
											type="button"
											aria-label={`Copy ID for ${label}`}
											onClick={() => void copyRoute(routeId)}
											className="min-h-11 underline focus-visible:outline-2 focus-visible:outline-app-accent"
										>
											Copy ID
										</button>
									</div>
									{copy?.routeId === routeId &&
										(copy.ok ? (
											<output className="block pb-3 text-status-success">
												Route ID copied.
											</output>
										) : (
											<div className="pb-3">
												<p role="alert" className="text-status-error">
													Could not copy the route ID. Select and copy it below.
												</p>
												<textarea
													readOnly
													rows={2}
													aria-label={`Route ID for ${label}`}
													value={routeId}
													onFocus={(event) => event.currentTarget.select()}
													className="mt-2 w-full rounded border border-app-border bg-app-bg p-2 font-mono focus-visible:outline-2 focus-visible:outline-app-accent"
												/>
											</div>
										))}
								</>
							)}
						</li>
					))}
				</ul>
			)}
			{typeof draftRoute === "string" && (
				<output className="mt-2 block text-sm text-status-warning">
					Save settings to use the selected Plex connection.
				</output>
			)}
			<label className="mt-3 flex min-h-11 items-center gap-3">
				<input
					type="checkbox"
					checked={draftRoute === null}
					disabled={disabled || locked}
					aria-describedby={resetHintId}
					onChange={(event) =>
						onChange(event.target.checked ? null : undefined)
					}
					className="h-5 w-5 accent-app-accent"
				/>
				Reset to Automatic when I save
			</label>
			<p id={resetHintId} className="text-sm text-app-subtle">
				Clears the saved connection and everything learned about Plex
				connections, even if Automatic is already in use.
			</p>
		</fieldset>
	);
}
