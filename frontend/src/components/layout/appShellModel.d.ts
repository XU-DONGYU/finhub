export interface NavRouteMeta {
  readonly key: string;
  readonly path: string;
  readonly label: string;
}

export interface NavRouteState extends NavRouteMeta {
  readonly active: boolean;
  readonly ariaCurrent: 'page' | undefined;
}

export const LEGACY_SIDEBAR_KEY: string;
export const MARKET_OVERVIEW_ANCHOR: string;
export const NAV_ROUTE_META: readonly NavRouteMeta[];

export function normalizePathname(pathname: string | null | undefined): string;
export function resolveActiveRoute(pathname: string | null | undefined): string;
export function buildNavState<T extends NavRouteMeta>(
  pathname: string | null | undefined,
  items?: readonly T[],
): Array<T & { active: boolean; ariaCurrent: 'page' | undefined }>;
export function wrapsChildrenInContainer(activeRoute: string): boolean;
export function clearLegacySidebarState(
  storage?: { removeItem: (key: string) => void } | null,
): void;
export function scrollToMarketOverview(
  doc?: Pick<Document, 'getElementById'> | null,
): boolean;
