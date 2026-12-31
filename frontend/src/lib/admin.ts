import {
	type QueryClient,
	skipToken,
	useMutation,
	useQuery,
	useQueryClient,
} from "@tanstack/react-query";
import {
	getIntegrations,
	getLanguages,
	getRegions,
	getServices,
	getSettings,
	type RuntimeSettings,
	type SettingsResponse,
	saveSettings,
	testConnection,
} from "./api";
import { captureSession, isSessionCurrent } from "./auth";

export const SETTINGS_QUERY_KEY = ["admin", "settings"] as const;
const DISCOVERY_REVISION_KEY = ["discovery-settings-revision"] as const;
const plexRouteRevisions = new WeakMap<QueryClient, number>();

function plexRouteRevision(queryClient: QueryClient): number {
	return plexRouteRevisions.get(queryClient) ?? 0;
}

export function useDiscoveryRevision() {
	return useQuery({
		queryKey: DISCOVERY_REVISION_KEY,
		queryFn: skipToken,
		initialData: 0,
		enabled: false,
	}).data;
}

export function useSettings(enabled = true) {
	return useQuery({
		queryKey: SETTINGS_QUERY_KEY,
		queryFn: getSettings,
		enabled,
	});
}

export function useRegions(enabled = true) {
	return useQuery({
		queryKey: ["admin", "regions"],
		queryFn: getRegions,
		enabled,
		staleTime: 24 * 60 * 60 * 1000,
	});
}

export function useLanguages(enabled = true) {
	return useQuery({
		queryKey: ["admin", "languages"],
		queryFn: getLanguages,
		enabled,
		staleTime: 24 * 60 * 60 * 1000,
	});
}

export function useServices(region: string, enabled = true) {
	return useQuery({
		queryKey: ["admin", "services", region],
		queryFn: () => getServices(region),
		enabled: enabled && region.length === 2,
		staleTime: 24 * 60 * 60 * 1000,
	});
}

export function useSaveSettings() {
	const queryClient = useQueryClient();
	return useMutation({
		mutationFn: (settings: RuntimeSettings) => saveSettings(settings),
		onMutate: () => ({
			sessionEpoch: captureSession(queryClient),
			plexStatus:
				queryClient.getQueryData<SettingsResponse>(SETTINGS_QUERY_KEY)
					?.plex_status,
		}),
		onSuccess: async (response, settings, { sessionEpoch, plexStatus }) => {
			if (!isSessionCurrent(queryClient, sessionEpoch)) return;
			const keys = [
				["config"],
				["home"],
				["rails"],
				["title"],
				["search"],
				["admin", "regions"],
				["admin", "services"],
			];
			await Promise.all(
				// A settings read already in flight would overwrite this response.
				[...keys, SETTINGS_QUERY_KEY].map((queryKey) =>
					queryClient.cancelQueries({ queryKey }),
				),
			);
			if (!isSessionCurrent(queryClient, sessionEpoch)) return;
			queryClient.setQueryData<number>(
				DISCOVERY_REVISION_KEY,
				(revision = 0) => revision + 1,
			);
			const current =
				queryClient.getQueryData<SettingsResponse>(SETTINGS_QUERY_KEY);
			// Any submitted route counts: another tab may have changed the stored one.
			const routeChanged =
				settings.plex_route !== undefined ||
				response.settings.plex_route !== current?.settings.plex_route;
			if (routeChanged)
				plexRouteRevisions.set(queryClient, plexRouteRevision(queryClient) + 1);
			// A test that finished during an unrelated save has the newer status.
			const newerStatus = current && current.plex_status !== plexStatus;
			queryClient.setQueryData<SettingsResponse>(
				SETTINGS_QUERY_KEY,
				newerStatus && !routeChanged
					? { ...response, plex_status: current.plex_status }
					: response,
			);
			if (newerStatus && routeChanged) void rereadPlexStatus(queryClient);
			queryClient.setQueryData(["config"], (current: object | undefined) =>
				current
					? {
							...current,
							appearance: response.settings.appearance,
							metadata_language: response.settings.language,
						}
					: current,
			);
			for (const key of keys) {
				void queryClient.invalidateQueries({ queryKey: key });
			}
		},
	});
}

// Only the server knows whether the save cleared the test. Keep edits to the draft.
async function rereadPlexStatus(cache: QueryClient) {
	const queryKey = SETTINGS_QUERY_KEY;
	// Replace stale reads even if the user left Settings while the test ran.
	if (cache.isFetching({ queryKey }) > 0)
		return cache.invalidateQueries({ queryKey, refetchType: "all" });
	const before = cache.getQueryData<SettingsResponse>(queryKey);
	if (!before) return;
	const epoch = captureSession(cache);
	const revision = plexRouteRevision(cache);
	const fresh = await getSettings().catch(() => null);
	if (
		!fresh ||
		!isSessionCurrent(cache, epoch) ||
		plexRouteRevision(cache) !== revision ||
		cache.getQueryData(queryKey) !== before ||
		fresh.settings.plex_route !== before.settings.plex_route
	)
		return;
	const refetching = cache.isFetching({ queryKey }) > 0;
	cache.setQueryData<SettingsResponse>(queryKey, {
		...before,
		plex_status: fresh.plex_status,
	});
	if (refetching)
		return cache.invalidateQueries({ queryKey, refetchType: "all" });
}

export function useConnectionTest() {
	const cache = useQueryClient();
	const cachedRoute = () =>
		cache.getQueryData<SettingsResponse>(SETTINGS_QUERY_KEY)?.settings
			.plex_route;
	return useMutation({
		mutationFn: testConnection,
		onMutate: () => ({
			epoch: captureSession(cache),
			revision: plexRouteRevision(cache),
			route: cachedRoute(),
		}),
		onSuccess: async ({ plex_status }, target, { epoch, revision, route }) => {
			// A route change or reset during the test cleared the status it reports.
			// Saves here bump the revision. Another tab's change arrives in a read.
			const isCurrent = () =>
				isSessionCurrent(cache, epoch) &&
				plexRouteRevision(cache) === revision &&
				cachedRoute() === route;
			if (plex_status && isCurrent()) {
				const queryKey = SETTINGS_QUERY_KEY;
				const refetching = cache.isFetching({ queryKey }) > 0;
				await cache.cancelQueries({ queryKey });
				if (isCurrent()) {
					cache.setQueryData<SettingsResponse>(
						queryKey,
						(current) => current && { ...current, plex_status },
					);
					// The cancelled read may have carried changes from another tab.
					if (refetching) void cache.invalidateQueries({ queryKey });
				}
			}
			if (!isSessionCurrent(cache, epoch)) return;
			if (plex_status && !isCurrent()) void rereadPlexStatus(cache);
			if (target !== "seerr") return;
			void cache.invalidateQueries({ queryKey: ["admin", "integrations"] });
			void cache.invalidateQueries({ queryKey: ["account"] });
		},
	});
}

export function useIntegrations() {
	return useQuery({
		queryKey: ["admin", "integrations"],
		queryFn: getIntegrations,
	});
}
