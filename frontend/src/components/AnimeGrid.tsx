import { useQueryClient } from "@tanstack/react-query";
import { useLayoutEffect, useRef, useState } from "react";
import { useLocation, useNavigate } from "react-router";
import { useAnimeAvailability } from "../lib/animeAvailability";
import {
	type AnimeCard,
	type AnimePeriod,
	type AnimeTarget,
	ApiError,
	type Availability,
	matchAnime,
} from "../lib/api";
import { captureSession, isSessionCurrent, ME_QUERY_KEY } from "../lib/auth";
import { availabilityKey } from "../lib/availability";
import { AvailabilityBadge } from "./AvailabilityBadge";

export function AnimeGrid({
	cards,
	period,
}: {
	cards: AnimeCard[];
	period: AnimePeriod;
}) {
	const { grid, statuses } = useAnimeAvailability(cards);
	const location = useLocation();
	const navigate = useNavigate();
	const client = useQueryClient();
	const active = useRef<AbortController | null>(null);
	const [busy, setBusy] = useState<number>();

	// Forward can reopen a detail overlay without unmounting its background grid.
	useLayoutEffect(() => {
		const cancel = () => {
			active.current?.abort();
			setBusy(undefined);
		};
		window.addEventListener("popstate", cancel);
		return () => {
			window.removeEventListener("popstate", cancel);
			active.current?.abort();
		};
	}, []);

	async function open(card: AnimeCard, trigger: HTMLButtonElement) {
		if (busy === card.mal_id) return;
		active.current?.abort();
		setBusy(undefined);

		function show(target: AnimeTarget | null, manual = false) {
			if (!target) {
				const params = new URLSearchParams({ q: card.search_text });
				if (manual) params.set("manual", "1");
				navigate(`/search?${params}`);
				return;
			}
			trigger.focus({ preventScroll: true });
			navigate(`/title/${target.media_type}/${target.id}`, {
				state: { backgroundLocation: location, animeSearch: card.search_text },
			});
		}
		if (card.resolution !== "lookup") return show(card.target);

		const session = captureSession(client);
		const controller = new AbortController();
		active.current = controller;
		setBusy(card.mal_id);
		const timeout = setTimeout(() => {
			controller.abort();
			setBusy(undefined);
			if (isSessionCurrent(client, session)) show(null, true);
		}, 10_000);
		controller.signal.addEventListener("abort", () => clearTimeout(timeout), {
			once: true,
		});
		try {
			const result = await matchAnime(period, card.mal_id, controller.signal);
			if (!controller.signal.aborted && isSessionCurrent(client, session))
				show(result.target);
		} catch (error) {
			if (controller.signal.aborted || !isSessionCurrent(client, session))
				return;
			if (error instanceof ApiError && error.status === 401) {
				void client.invalidateQueries({ queryKey: ME_QUERY_KEY });
				return;
			}
			show(null, !(error instanceof ApiError && error.status === 404));
		} finally {
			clearTimeout(timeout);
			if (active.current === controller) {
				active.current = null;
				setBusy(undefined);
			}
		}
	}

	return (
		<ul
			ref={grid}
			aria-label="Anime by member count"
			className="grid grid-cols-2 gap-x-3 gap-y-7 sm:grid-cols-3 sm:gap-x-5 md:grid-cols-4 lg:grid-cols-5 xl:grid-cols-6 2xl:grid-cols-7"
		>
			{cards.map((card) => {
				const target = card.target;
				const availability = target
					? statuses.get(availabilityKey(target.media_type, target.id))
					: undefined;
				return (
					<li key={card.mal_id} className="min-w-0">
						<button
							type="button"
							data-mal-id={target ? card.mal_id : undefined}
							aria-busy={busy === card.mal_id}
							onClick={(event) => void open(card, event.currentTarget)}
							className="group block w-full scroll-mt-24 rounded-lg text-left focus-visible:outline-3 focus-visible:outline-offset-4 focus-visible:outline-app-accent aria-busy:cursor-progress"
						>
							<Poster card={card} availability={availability} />
							<span className="mt-3 flex flex-wrap items-center gap-x-2 gap-y-1 text-xs font-semibold text-app-subtle">
								<span>{card.format}</span>
								{card.continuing && (
									<span className="rounded bg-app-muted px-1.5 py-0.5">
										Continuing
									</span>
								)}
							</span>
							<span
								className="mt-1 line-clamp-2 text-sm font-semibold leading-snug wrap-anywhere sm:text-base"
								title={card.title}
							>
								{card.title}
							</span>
							<span className="mt-1 block text-xs text-app-subtle tabular-nums sm:text-sm">
								{card.members === null
									? "Members unavailable"
									: `${card.members.toLocaleString("en-US")} ${card.members === 1 ? "member" : "members"}`}
							</span>
							{!target && (
								<span className="mt-1 block text-sm font-medium underline-offset-4 group-hover:underline">
									{busy === card.mal_id ? "Finding title…" : "Find title"}
								</span>
							)}
						</button>
					</li>
				);
			})}
		</ul>
	);
}

function Poster({
	card,
	availability,
}: {
	card: AnimeCard;
	availability?: Availability | null;
}) {
	const [failed, setFailed] = useState(false);
	const unknown =
		availability === null ||
		availability?.known === false ||
		availability?.status === "unknown";
	return (
		<span className="relative block aspect-[2/3] overflow-hidden rounded-lg bg-app-surface shadow-sm">
			{card.poster_url && !failed ? (
				<img
					src={card.poster_url}
					alt=""
					loading="lazy"
					referrerPolicy="no-referrer"
					onError={() => setFailed(true)}
					className="h-full w-full object-cover motion-safe:transition-transform motion-safe:duration-200 motion-safe:group-hover:scale-105"
				/>
			) : (
				<span
					aria-hidden="true"
					className="flex h-full items-center justify-center bg-linear-to-br from-app-muted to-app-panel p-3 text-center text-sm font-semibold text-app-subtle wrap-anywhere"
				>
					<span className="line-clamp-5">{card.title}</span>
				</span>
			)}
			{availability !== undefined &&
				availability?.status !== "not_requested" && (
					<span className="absolute top-2 left-2 flex flex-wrap items-center rounded bg-black/80 text-xs font-medium text-white">
						{card.target?.media_type === "tv" && (
							<span className="px-1.5">Series</span>
						)}
						{unknown ? (
							<span className="px-1.5 py-0.5">Unknown</span>
						) : (
							<AvailabilityBadge availability={availability} />
						)}
					</span>
				)}
			<span className="absolute bottom-2 left-2 rounded bg-black/80 px-2 py-1 text-xs font-semibold text-white tabular-nums">
				<span className="sr-only">MAL score </span>
				{card.mal_score === null ? (
					"Not rated"
				) : (
					<>
						<span aria-hidden="true" className="text-amber-300">
							★{" "}
						</span>
						{card.mal_score.toFixed(2)}
						<span className="font-normal text-neutral-300">/10</span>
					</>
				)}
			</span>
		</span>
	);
}
