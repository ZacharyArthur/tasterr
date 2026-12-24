import { onlineManager, useQueries } from "@tanstack/react-query";
import { useEffect, useMemo, useRef, useState } from "react";
import {
	type AnimeCard,
	type AnimeTarget,
	AVAILABILITY_BATCH_SIZE,
	type AvailabilityMap,
	postAvailability,
} from "./api";
import { animeAvailabilityKey, availabilityKey } from "./availability";

// TanStack owns freshness, pending reads and invalidation per target. Combine
// queries started in the same turn into a single bounded HTTP request.
function batchReader() {
	let batch: AnimeTarget[] = [];
	let pending: Promise<AvailabilityMap> | undefined;
	return async (target: AnimeTarget) => {
		if (!pending || batch.length === AVAILABILITY_BATCH_SIZE) {
			const items: AnimeTarget[] = [];
			batch = items;
			pending = Promise.resolve().then(() => {
				if (batch === items) pending = undefined;
				return postAvailability(items);
			});
		}
		batch.push(target);
		const statuses = await pending;
		return statuses[availabilityKey(target.media_type, target.id)] ?? null;
	};
}

export function useAnimeAvailability(cards: AnimeCard[]) {
	const grid = useRef<HTMLUListElement>(null);
	const [targets, setTargets] = useState<AnimeTarget[]>([]);
	const read = useMemo(batchReader, []);
	useEffect(() => {
		const list = grid.current;
		if (!list) return;
		let observer: IntersectionObserver;
		const observe = () => {
			observer?.disconnect();
			const near = new Set<number>();
			// Percent margins are relative to width even on the vertical axis.
			observer = new IntersectionObserver(
				(entries) => {
					for (const entry of entries) {
						const id = Number(entry.target.getAttribute("data-mal-id"));
						if (entry.isIntersecting) near.add(id);
						else near.delete(id);
					}
					const unique = new Map<string, AnimeTarget>();
					for (const { mal_id, target } of cards) {
						if (target && near.has(mal_id))
							unique.set(availabilityKey(target.media_type, target.id), target);
					}
					setTargets([...unique.values()]);
				},
				{ rootMargin: `${window.innerHeight}px 0px` },
			);
			for (const node of Array.from(list.querySelectorAll("[data-mal-id]")))
				observer.observe(node);
		};
		observe();
		window.addEventListener("resize", observe);
		return () => {
			observer.disconnect();
			window.removeEventListener("resize", observe);
		};
	}, [cards]);

	const results = useQueries({
		queries: targets.map((target) => ({
			queryKey: animeAvailabilityKey(target.media_type, target.id),
			queryFn: () => read(target),
			// Reconnect checks active targets instead of resuming offscreen reads.
			enabled: () => onlineManager.isOnline(),
			retry: false,
			staleTime: 60_000,
		})),
	});
	const statuses = new Map(
		targets.map(
			(target, i) =>
				[
					availabilityKey(target.media_type, target.id),
					results[i].isError ? null : results[i].data,
				] as const,
		),
	);
	return { grid, statuses };
}
