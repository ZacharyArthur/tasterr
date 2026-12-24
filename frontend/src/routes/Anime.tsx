import { useQuery, useQueryClient } from "@tanstack/react-query";
import { useEffect, useState } from "react";
import { useLocation, useSearchParams } from "react-router";
import { AnimeGrid } from "../components/AnimeGrid";
import {
	type AnimeInventory,
	type AnimePeriod,
	ApiError,
	getAnimeInventory,
	getAnimeSeason,
} from "../lib/api";
import {
	captureSession,
	isSessionCurrent,
	ME_QUERY_KEY,
	useMe,
} from "../lib/auth";
import { useDebounced } from "../lib/useDebounced";

const quarters = ["winter", "spring", "summer", "fall"];
const formats = [
	["", "All"],
	["tv", "TV"],
	["movie", "Movies"],
	["ona", "ONA"],
	["ova", "OVA"],
	["special", "Specials"],
];
const control =
	"min-h-11 rounded-md border border-app-border bg-app-surface px-1.5 text-sm font-medium sm:px-3 hover:bg-app-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-app-accent disabled:opacity-40";

function quarter({ year, season }: AnimePeriod) {
	return year * 4 + quarters.indexOf(season);
}

function nearest({ seasons, current }: AnimeInventory) {
	const distance = (period: AnimePeriod) =>
		Math.abs(quarter(period) - quarter(current));
	// The inventory is chronological, so ties keep the earlier quarter.
	return seasons.reduce((best, period) =>
		distance(period) < distance(best) ? period : best,
	);
}

function selection({ year, season }: AnimePeriod, format: string) {
	return new URLSearchParams({
		year: String(year),
		season,
		...(format ? { format } : {}),
	});
}

function unauthorized(error: unknown) {
	return error instanceof ApiError && error.status === 401;
}

function useCatalog<T>(key: string, load: () => Promise<T>, refresh = false) {
	const client = useQueryClient();
	const session = captureSession(client);
	return useQuery({
		queryKey: ["anime", session, key],
		// The session cache can clear before the shell switches to Login.
		enabled: Boolean(client.getQueryData(ME_QUERY_KEY)),
		queryFn: async () => {
			try {
				return await load();
			} catch (error) {
				if (unauthorized(error) && isSessionCurrent(client, session))
					void client.invalidateQueries({ queryKey: ME_QUERY_KEY });
				throw error;
			}
		},
		retry: false,
		// Only a fresh calendar navigation retries a failed read on mount.
		retryOnMount: refresh,
		refetchOnMount: refresh ? "always" : (query) => !query.state.error,
		refetchOnWindowFocus: false,
		refetchOnReconnect: false,
		staleTime: 60_000,
	});
}

function useCatalogFailure(
	error: Error | null,
	cached: boolean,
	retry: () => void,
) {
	// Observe the shell's session check, including time paused offline.
	const checking = useMe({ enabled: false }).fetchStatus !== "idle";
	if (!error) return { failure: null, keep: false };
	const keep =
		cached &&
		(unauthorized(error)
			? !checking
			: !(error instanceof ApiError) || error.status >= 500);
	const failure = (
		<div
			role="alert"
			className="flex flex-wrap items-center gap-4 text-app-subtle"
		>
			{checking && !keep
				? "Checking your session…"
				: keep
					? "Refresh failed. Showing cached results."
					: "Couldn’t load the anime catalog."}
			{!checking && (
				<button type="button" className={control} onClick={retry}>
					Retry
				</button>
			)}
		</div>
	);
	return { failure, keep };
}

export function Anime() {
	const [params] = useSearchParams();
	const { key } = useLocation();
	const bare = !params.has("year") || !params.has("season");
	return (
		<main className="mx-auto flex max-w-[112rem] flex-col gap-4 px-4 py-6 sm:gap-6 sm:px-8 sm:py-8">
			<div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
				<h1 className="text-3xl font-bold tracking-tight">Seasonal anime</h1>
				<p className="text-sm text-app-subtle">MyAnimeList via Tenrai</p>
			</div>
			<Calendar key={bare ? key : "selected"} bare={bare} />
		</main>
	);
}

function Calendar({ bare }: { bare: boolean }) {
	const [params, setParams] = useSearchParams();
	const { key } = useLocation();
	const inventory = useCatalog("seasons", getAnimeInventory, bare);
	const [jump, setJump] = useState<string>();
	const seasons = inventory.data?.seasons ?? [];
	const index = seasons.findIndex(
		(p) =>
			String(p.year) === params.get("year") &&
			p.season === params.get("season"),
	);
	const selected = seasons[index];
	const format =
		formats.find(([value]) => value === params.get("format"))?.[0] ?? "";
	const waiting =
		inventory.fetchStatus !== "idle" ||
		(bare && !inventory.isFetchedAfterMount);
	const { data, error } = inventory;

	useEffect(() => {
		if (jump && jump !== key) setJump(undefined);
		if (
			!data?.seasons.length ||
			error ||
			(waiting && (!selected || jump === key))
		)
			return;
		const current = jump === key;
		const next = selection(
			selected && !current ? selected : nearest(data),
			format,
		);
		if (current) setJump(undefined);
		if (next.toString() !== params.toString())
			setParams(next, { replace: !current });
	}, [data, error, selected, waiting, key, jump, params, setParams, format]);

	const { failure, keep } = useCatalogFailure(
		inventory.isFetching ? null : error,
		Boolean(selected) && !bare && jump !== key,
		() => void inventory.refetch(),
	);
	if (failure && !keep) return failure;
	if (!selected) {
		if (data && !waiting && !seasons.length)
			return (
				<p className="text-app-subtle">
					No anime seasons have been published yet.
				</p>
			);
		return <p className="text-app-subtle">Loading seasons…</p>;
	}

	const choose = (period: AnimePeriod) => setParams(selection(period, format));
	const years = [...new Set(seasons.map((p) => p.year))].reverse();
	return (
		<>
			{failure}
			<div className="flex flex-wrap items-center gap-1.5 *:min-w-9 max-sm:*:grow sm:gap-2">
				<button
					type="button"
					className={control}
					aria-label="Previous season"
					disabled={index === 0}
					onClick={() => choose(seasons[index - 1])}
				>
					←
				</button>
				<select
					className={control}
					aria-label="Season"
					value={selected.season}
					onChange={(event) =>
						choose(
							seasons.find(
								(p) =>
									p.year === selected.year && p.season === event.target.value,
							) ?? selected,
						)
					}
				>
					{seasons
						.filter((p) => p.year === selected.year)
						.map(({ season }) => (
							<option key={season} value={season}>
								{season[0].toUpperCase() + season.slice(1)}
							</option>
						))}
				</select>
				<select
					className={control}
					aria-label="Year"
					value={selected.year}
					onChange={(event) => {
						const available = seasons.filter(
							(p) => p.year === Number(event.target.value),
						);
						choose(
							available.find((p) => p.season === selected.season) ??
								available[0],
						);
					}}
				>
					{years.map((year) => (
						<option key={year}>{year}</option>
					))}
				</select>
				<button
					type="button"
					className={control}
					aria-label="Next season"
					disabled={index === seasons.length - 1}
					onClick={() => choose(seasons[index + 1])}
				>
					→
				</button>
				<button
					type="button"
					className={control}
					disabled={jump === key}
					aria-busy={jump === key}
					onClick={() => {
						setJump(key);
						void inventory.refetch();
					}}
				>
					This season
				</button>
			</div>
			<fieldset className="flex flex-wrap gap-1 sm:gap-2">
				<legend className="sr-only">Format</legend>
				{formats.map(([value, label]) => (
					<button
						type="button"
						key={value}
						aria-pressed={value === format}
						className="min-h-11 grow rounded-full bg-app-surface px-2 text-xs font-medium sm:grow-0 sm:px-4 sm:text-sm text-app-subtle transition-colors hover:bg-app-muted focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-app-accent aria-pressed:bg-app-accent aria-pressed:text-white"
						onClick={() => {
							if (value !== format) setParams(selection(selected, value));
						}}
					>
						{label}
					</button>
				))}
			</fieldset>
			<Season period={selected} format={format} refreshing={jump === key} />
		</>
	);
}

function Season({
	period,
	format,
	refreshing,
}: {
	period: AnimePeriod;
	format: string;
	refreshing: boolean;
}) {
	const id = `${period.year}/${period.season}`;
	const settled = useDebounced(id, 500);
	return !refreshing && settled === id ? (
		<Listing period={period} id={id} format={format} />
	) : (
		<Loading />
	);
}

function Loading() {
	return (
		<p className="text-app-subtle" aria-live="polite">
			Loading anime…
		</p>
	);
}

function Listing({
	period,
	id,
	format,
}: {
	period: AnimePeriod;
	id: string;
	format: string;
}) {
	const listing = useCatalog(id, () => getAnimeSeason(period));
	const { key } = useLocation();
	const { failure, keep } = useCatalogFailure(
		listing.error,
		Boolean(listing.data),
		() => void listing.refetch(),
	);
	if (listing.isPending) return <Loading />;
	if (!listing.data || (failure && !keep)) return failure;
	const { entries } = listing.data;

	const cards = entries.filter(
		(card) =>
			!format ||
			card.format.toLowerCase() === format ||
			(format === "special" && card.format === "TV Special"),
	);
	return (
		<>
			{failure}
			{cards.length ? (
				<AnimeGrid key={key} period={period} cards={cards} />
			) : (
				<p className="text-app-subtle">
					{entries.length
						? "No titles in this format for this season."
						: "No anime listed for this season."}
				</p>
			)}
		</>
	);
}
