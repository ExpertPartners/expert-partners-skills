// Read-only Business Brain reads. Ported from the Hub reader contract (expert-partners-hub
// src/lib/business-brain.server.ts): scope map, direct-child discovery, membership and version checks
// around every export, complete reads only. Verified tab text may live briefly in isolate memory only.

// Routing metadata only. The live Departments, Workspaces and Brain Folders map owns scope.
import { selectPassages, decisionDate, decisionEvidence } from "./retrieval.ts";

export const BRAIN_FOLDERS = {
	"hq-core": "1Za4sU2YQ3UP2E-ujxVNtvH-2sQ-zndjw",
	"hq-hr": "1t3Lr7CezMDnZY1M0ctZPw8U7ea9i0TaY",
	"hq-employees": "19hYKhOLuAFmhdzkAkSQE2zlqydB74NL1",
	"hq-skills": "1PO-DnL5z3v2W_gPkyu7btZmd8yxEUi-w",
	"hq-finance": "1Nw46FjauvrOILS1-mE8rkxVaS5jqRXaF",
	"hq-operations": "1hmbZa0J-9wF-xAEPyaj9PSh97vr9zFyk",
	"hq-audits": "1YTZ3MD7mQKH8fpswJsYvM0p59u491bBA",
	"hq-outputs": "1ABDlp7H_zvG2PO_XAhPej8Sf6y1YBCJ_",
	"hq-analytics": "1Yp9EEiJENMvztLNWTxVWJ1TdntFaDs2d",
	"hq-partnersync": "1N4bLj6BlDjdn_UCE7YWiUd-RTUAAgJqj",
	"hq-library": "1YADuyGnPhDHoLcJHV873QoipltoNtBwE",
	// AI Experience Director: Creative Taste Profile, Experience Pattern Library, Experience Research, Director Inbox.
	"hq-experience": "14ip9yDbf_IKvsdZExdueflS_E5nT5zJg",
	"ep-core": "1IhLDYB5YBCE_2ea9EHN5enxm8nefxbLm",
	"ep-discovery": "1k2Rnz5i4VesUVDIYhJgJcTn_VcB4M9AH",
	"ep-marketing": "1JYwT0hn96Q4w3eDKtmd3QAWyeLwDQIeI",
	"ep-sales": "1ZtDDguWRQXsSlyI1hEGbYeUNLnzGue4m",
	"ep-client-experience": "11rF1ooU9Ub2j2-czoF0U7T25zR9wYsEa",
	"ep-operations": "1XOWZgfhoFiTK8g29prsmUSv1ahJrqXST",
	"ep-outputs": "1LI5FS-N-CPiyngTvV6vgRoS6LpcoYF01",
	"ep-private": "1f8N4r14ENZZh5hi3TVF_zaChIZulXBvb",
	"ag-core": "1O0kvppsMruWk5wQBtsazk2B346jDWSn0",
	"ag-marketing": "1b4Ou1oZ9YkZkD5TJutWQ0NxsphwiZyep",
	"ag-sales": "1igSMH0uwHkJ6FfXDZiUxCNfo2zARPe5B",
	"ag-listings": "18KuyOhUKwHkSHdWElXgDsOQnyid77Hx9",
	"ag-client-experience": "1o6B9Zb9rmWQncVfZabDgsBGpoEKPFurj",
	"ag-operations": "1NXOwo8Cq5Jb7MTsnzZ5XNRkbybi89RV1",
	"ag-outputs": "14MfoyCMP2011nGdhf2VowNfpCk8Mh1Hh",
	"ag-private": "1jvcBly_KLDJnyTKFADtPjVTSWxfGLL8A",
	"ag-personal-core": "1O0kvppsMruWk5wQBtsazk2B346jDWSn0",
	"ag-personal-marketing": "1b4Ou1oZ9YkZkD5TJutWQ0NxsphwiZyep",
	// Workspace and shelf homes that sit inside another department folder.
	"hq-library-marketing": "1bjwhy6jGjUZBDHtbdXsKRM_q04GTy7PO",
	"ep-events": "1AVq7ONpjLZxrtppVd5qEussIEPnjZuua",
	"ep-epic": "1-2N8vju3aIvohmU7hfTsvnCAy-wtSR6m",
	"ep-authority-engine": "1xyEuB9LZ-64PItecwi6W6jsket9YdJ0i",
	"ep-mortgage-ventures": "1LaTaLpAdDSuGjNLKDop4egKsicmcgcjx",
	"ep-coaching": "1Rs_3NqU_nRCRjg1Jj8BdL_63d9pMAopo",
	"ep-speaking-presentations": "1LzxBsHO3n8YSgXAB1Qe6Ikyv0yclAuI2",
	"ep-acn": "1-OlQOuM1rVQkG8cyAGxTym_O7S4ySnoK",
	"ag-strong-ones": "1QK-anvUQ7wYyperKEMs5SpsjIdyUPeZT",
	"ag-case-studies": "1bBsS9eFbM3iNvwhpVLrkkNBsphn4VkxN",
	"ag-course-development": "18f7KzM9FSwfLCq5j8ao7huFBzSY0CTAH",
	"ag-buyers": "18rDjhZ2CxUMZdY84_5U2ln7Sy3hxPapH",
	"ag-transactions": "1uTtK6tKQv2VIWUgZwv2UhZq9kPiJtxGA",
	"ag-show": "1HsjeTRrieZHxuWNSGiQLehdM3-BT6jCL",
	"ep-case-studies": "1FckwyfX1PylpBGQLXphp8zPntiETpVJd",
	"ag-agi-case-studies": "1NsleA7GXyQRYPe1pQQGqvi47Odr2485A",
	// HQ system folder holding the Repository Map and the GitHub Archive Index. Leaders only, root only.
	"hq-github-archive": "1_AsF7Op2NbdDb8u6wZztQlNGFcJZxNWa",
} as const;
export type BrainScope = keyof typeof BRAIN_FOLDERS;
export const CURRENT_DECISION_LOG = "1ausL1HV3ns3VMZH86jD8zjWnAKSQ3DaUfFzkiwR1qWc";
export const DECISION_LOG_SCOPE: BrainScope = "hq-core";
export const MAX_CHARS = 2_000_000;
/**
 * Spreadsheet tabs are serialized from one complete values response, then paged. The Hub ledger's Source
 * Inventory tab is about 7.3 million characters. Measured in a fresh process, a tab at the character cap made
 * of three-byte characters needs the body bytes plus about four copies of the text at once, so both caps keep
 * that worst case well inside the Worker's 128 MB isolate memory. The byte cap is checked while the body
 * streams, so an oversized tab is refused before it is parsed rather than exhausting memory.
 */
export const SHEET_MAX_CHARS = 10_000_000;
export const SHEET_MAX_BYTES = 24_000_000;
/** Sheets reads retry 429 and 503 at most this many attempts in total, never sooner than the server asks. */
export const SHEET_MAX_ATTEMPTS = 3;
export const SHEET_MAX_RETRY_DELAY_MS = 8_000;
/**
 * Every page of a tab re-proves scope, withholding and version, but rebuilding the whole tab text for each
 * page cost 100 to 200 ms of CPU per page on large tabs and one page was killed for exceeding the CPU limit.
 * The verified text is kept in this isolate's memory only, keyed by file, version, exact tab and text format,
 * so a later page of the same version can skip the rebuild. Size is counted as two bytes per character, the
 * worst case for a JavaScript string, and the budget leaves room for a cold read at the caps alongside it.
 */
export const SHEET_CACHE_MAX_BYTES = 16_000_000;
const SHEET_TEXT_FORMAT = "rows-v1";
export const DEFAULT_PAGE_CHARS = 60_000;
export const MAX_PAGE_CHARS = 200_000;
export const DEFAULT_PAGE_ROWS = 64;
export const MAX_PAGE_ROWS = 256;
// Range reads never parse a whole tab. Shrink a range before parsing an oversized values body.
export const ROW_PAGE_MAX_BYTES = 1_200_000;
/** Subfolders below a scope root are reachable this many levels down, no further. */
export const MAX_NESTED_DEPTH = 4;
const FOLDER_MIME = "application/vnd.google-apps.folder";
const REGISTERED_ROOTS: ReadonlySet<string> = new Set(Object.values(BRAIN_FOLDERS));
// Archived repository snapshots sit in subfolders here; only the current root documents are served.
const ROOT_ONLY_SCOPES: ReadonlySet<BrainScope> = new Set(["hq-github-archive"]);
// These case homes were already readable below Company Core before their direct keys existed.
// Preserve those exact paths, including the legacy AG Core alias, without new profile grants.
const INHERITED_CORE_CASE_HOME: Partial<Record<BrainScope, string>> = {
	"ep-core": BRAIN_FOLDERS["ep-case-studies"],
	"ag-core": BRAIN_FOLDERS["ag-agi-case-studies"],
	"ag-personal-core": BRAIN_FOLDERS["ag-agi-case-studies"],
};

/** Where a row page starts and what earlier pages already wrote. Never grants access; every request is re-authorized. */
export type RowRequest = { start: number; pending: number; emitted: boolean; header: boolean; count: number; maxChars: number; grid?: number; version?: string };
export const sheetHeader = (sheet: string) => `Tab ${sheet}. One line per sheet row, R number then the cells as a JSON array.\n`;

export const SHEET_MIME = "application/vnd.google-apps.spreadsheet";
export const READABLE_MIME = ["application/vnd.google-apps.document", "text/plain", "text/markdown", SHEET_MIME];

/** Only scopes named in the ALLOWED_SCOPES var are reachable. Everything else is refused. */
export function allowedScopes(list: string | undefined): BrainScope[] {
	if (!list) return [];
	return list
		.split(",")
		.map((s) => s.trim())
		.filter((s): s is BrainScope => Object.prototype.hasOwnProperty.call(BRAIN_FOLDERS, s));
}

/** Legacy EP client key resolves before authorization, so it never widens access. */
export function canonicalScope(scope: string): string {
	return scope === "ep-client" ? "ep-client-experience" : scope;
}

export function assertScope(list: string | undefined, scope: string): BrainScope {
	scope = canonicalScope(scope);
	if (!allowedScopes(list).includes(scope as BrainScope)) {
		throw new BrainError("scope_not_allowed", `Scope "${scope}" is not available through this gateway.`);
	}
	return scope as BrainScope;
}

export class BrainError extends Error {
	code: string;
	constructor(code: string, message: string) {
		super(message);
		this.code = code;
	}
}

// Only a mismatch against a completed read is a caller conflict. In-flight drift stays upstream.
export class DecisionSelectionConflict extends BrainError {
	constructor() {
		super("changed_during_read", "Decision source or terms changed. Discard prior pages and start again.");
	}
}

export type DriveFetch = (path: string) => Promise<Response>;

export type PinnedFile = { id: string; parent: string; drive: string };
const PINNED_MIME = ["application/vnd.google-apps.document", "text/plain", "text/markdown"];

export type BrainFile = {
	id: string;
	name: string;
	mimeType: string;
	modifiedTime: string;
	version?: string;
};

// Scan all dated headings, not a fixed offset, tail, modified date or assumed document order.
// Entries sharing the newest date are all returned. Their order does not establish authority.
export function newestDecisionHeadings(text: string) {
	const entries: { date: string; heading: string }[] = [];
	for (const line of text.split(/\r?\n/)) {
		const date = decisionDate(line);
		if (date) entries.push({ date, heading: line.replace(/^#{1,6}\s+/, "").trim() });
	}
	if (!entries.length) throw new BrainError("no_headings", "No dated decision headings were found. Authority is unverified.");
	const newest = entries.reduce((a, b) => (a.date > b.date ? a : b)).date;
	return entries.filter((e) => e.date === newest);
}

async function fullText(response: Response): Promise<string> {
	if (response.status !== 200 || response.headers.has("content-range"))
		throw new BrainError("incomplete_export", "Drive did not return a complete document export.");
	if (!response.body) throw new BrainError("incomplete_export", "Drive returned no document body.");
	const reader = response.body.getReader();
	const decoder = new TextDecoder("utf-8", { fatal: true, ignoreBOM: false });
	let text = "";
	try {
		while (true) {
			const next = await reader.read();
			if (next.done) break;
			text += decoder.decode(next.value, { stream: true });
			if (text.length > MAX_CHARS) throw new BrainError("too_large", "Document exceeds the full-read limit. Nothing is authoritative.");
		}
		text += decoder.decode();
		if (!text.trim() || text.length > MAX_CHARS) throw new BrainError("too_large", "Document is empty or exceeds the full-read limit.");
		if (/json/i.test(response.headers.get("content-type") ?? ""))
			throw new BrainError("envelope", "Expected a full plain-text Drive export, not a JSON envelope.");
		return text;
	} finally {
		await reader.cancel().catch(() => {});
		reader.releaseLock();
	}
}

/** SHA-256 hex of the UTF-8 text, the same bytes for every page of one assembled document. */
export async function contentDigest(text: string): Promise<string> {
	const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text)));
	let hex = "";
	for (const b of digest) hex += b.toString(16).padStart(2, "0");
	return hex;
}

export async function fileVersion(drive: DriveFetch, id: string): Promise<BrainFile> {
	const params = new URLSearchParams({ fields: "id,name,mimeType,modifiedTime,version", supportsAllDrives: "true" });
	const res = await drive(`/drive/v3/files/${encodeURIComponent(id)}?${params}`);
	if (!res.ok) throw new BrainError("drive_error", `Drive file lookup answered ${res.status}.`);
	const file = (await res.json()) as BrainFile;
	if (!file.id || !file.version) throw new BrainError("drive_error", "Drive returned no file version.");
	return file;
}

function escapeQuery(s: string) {
	return s.replace(/\\/g, "\\\\").replace(/'/g, "\\'");
}

/**
 * Files withheld from every scope, from the WITHHELD_SOURCES secret: a JSON array of Drive file ids.
 * Ids stay out of this public repository. A historical source that still sits in an approved folder is
 * neither listed nor readable, so its title cannot surface. A malformed value refuses every read
 * instead of silently withholding nothing.
 */
export function parseWithheld(json: string | undefined): ReadonlySet<string> {
	if (json === undefined || json.trim() === "") return new Set();
	let ids: unknown;
	try {
		ids = JSON.parse(json);
	} catch {
		throw new BrainError("withheld_invalid", "The withheld source list is unreadable. No source was served.");
	}
	if (!Array.isArray(ids) || ids.some((id) => typeof id !== "string" || !/^[\w-]+$/.test(id)))
		throw new BrainError("withheld_invalid", "The withheld source list is malformed. No source was served.");
	return new Set(ids as string[]);
}

/**
 * Archive folders withheld with everything beneath them, from the WITHHELD_ARCHIVE_ROOTS secret: a JSON
 * array of Drive folder ids. They join the withheld set, so the folder is never listed and no folder
 * below it can be walked, listed or read from. Its parent stays readable, which keeps a folder that mixes
 * current sources with an archive subfolder usable. A malformed value refuses every read.
 */
export function parseArchiveRoots(json: string | undefined): ReadonlySet<string> {
	try {
		return parseWithheld(json);
	} catch {
		throw new BrainError("withheld_invalid", "The withheld archive list is malformed. No source was served.");
	}
}

/** Everything withheld: exact sources plus archive roots and, through the folder walks, their descendants. */
export function withheldSet(sources: string | undefined, archiveRoots: string | undefined): ReadonlySet<string> {
	return new Set([...parseWithheld(sources), ...parseArchiveRoots(archiveRoots)]);
}

/** Pinned files sit outside scope roots, so their whole ancestry is checked for withheld folders, at most this many hops. */
export const MAX_PIN_ANCESTRY = 12;

/** Milliseconds a 429 or 503 asks the client to wait, from Retry-After seconds or an HTTP date. */
export function retryAfterMs(header: string | null, nowMs: number, attempt: number): number {
	if (header !== null && header.trim() !== "") {
		const secs = Number(header.trim());
		if (Number.isFinite(secs) && secs >= 0) return Math.ceil(secs * 1000);
		const at = Date.parse(header);
		if (Number.isFinite(at)) return Math.max(0, at - nowMs);
		return Number.POSITIVE_INFINITY;
	}
	return 1000 * 2 ** (attempt - 1);
}

async function boundedJson(stream: ReadableStream<Uint8Array>, maxBytes = SHEET_MAX_BYTES): Promise<unknown> {
	const reader = stream.getReader();
	const decoder = new TextDecoder("utf-8", { fatal: true, ignoreBOM: false });
	let text = "";
	let size = 0;
	try {
		while (true) {
			const next = await reader.read();
			if (next.done) break;
			size += next.value.byteLength;
			if (size > maxBytes) throw new BrainError("too_large", "Tab exceeds the full-read limit. Nothing is authoritative.");
			text += decoder.decode(next.value, { stream: true });
		}
	} finally {
		await reader.cancel().catch(() => {});
		reader.releaseLock();
	}
	text += decoder.decode();
	try {
		return JSON.parse(text);
	} catch {
		throw new BrainError("incomplete_export", "The spreadsheet tab did not return completely.");
	}
}

/** Least-recently-used tab text for this isolate. Never holds tokens, entitlement results or anything but verified tab text. */
export const sheetCache = (() => {
	const entries = new Map<string, string>();
	let bytes = 0;
	let policyEpoch = "";
	const keyOf = (id: string, version: string, sheet: string) => JSON.stringify([id, version, sheet, SHEET_TEXT_FORMAT]);
	const drop = (key: string) => {
		const text = entries.get(key);
		if (text === undefined) return;
		entries.delete(key);
		bytes -= text.length * 2;
	};
	return {
		policy(epoch: string) {
			if (epoch === policyEpoch) return;
			entries.clear();
			bytes = 0;
			policyEpoch = epoch;
		},
		get(id: string, version: string, sheet: string): string | undefined {
			for (const k of entries.keys()) {
				const [file, cachedVersion] = JSON.parse(k);
				if (file === id && cachedVersion !== version) drop(k);
			}
			const key = keyOf(id, version, sheet);
			const text = entries.get(key);
			if (text === undefined) return undefined;
			entries.delete(key);
			entries.set(key, text);
			return text;
		},
		set(id: string, version: string, sheet: string, text: string) {
			const key = keyOf(id, version, sheet);
			drop(key);
			// Older versions of the same file can never be served again.
			for (const k of entries.keys()) {
				const [file, cachedVersion] = JSON.parse(k);
				if (file === id && cachedVersion !== version) drop(k);
			}
			if (text.length * 2 > SHEET_CACHE_MAX_BYTES) return;
			while (bytes + text.length * 2 > SHEET_CACHE_MAX_BYTES) drop(entries.keys().next().value!);
			entries.set(key, text);
			bytes += text.length * 2;
		},
		forget(id: string) {
			for (const k of [...entries.keys()]) if (JSON.parse(k)[0] === id) drop(k);
		},
		clear() {
			entries.clear();
			bytes = 0;
		},
		stats: () => ({ entries: entries.size, bytes }),
	};
})();

// A history pointer is source evidence, never permission to follow a document link.
// Reuse the two authorized listings. The folder ID never comes from document text.
function historyPointer(scope: BrainScope, text: string, before: BrainFile[], after: BrainFile[]) {
	const line = text.slice(0, 1024).split(/\r?\n/, 2)[1];
	const pointer = line?.match(/^Superseded as the current master on [A-Za-z]+ \d{1,2}, \d{4} by (\[[^\]\r\n]{1,50}\]\[V\d+\.\d+\] [^\r\n]{1,140}), in ([^\r\n]{1,180})\. This file is kept as history and a pointer only\.$/);
	if (!pointer?.[1] || !pointer[2]) return;
	const [, query, label] = pointer;
	const notice = "This source identifies itself as historical. Verify the named replacement and its approval status before relying on it.";
	const unique = (files: BrainFile[]) => {
		const matches = files.filter((f) => f.mimeType === FOLDER_MIME &&
			(f.name === label || f.name.replace(/^\[[^\]]+\]\[V\d+\.\d+\] /, "") === label));
		return matches.length === 1 ? matches[0] : undefined;
	};
	const first = unique(before);
	const last = unique(after);
	if (!first || !last || first.id !== last.id || first.name !== last.name || REGISTERED_ROOTS.has(first.id) ||
		ROOT_ONLY_SCOPES.has(scope) || query.length > 200 || !/^[\w-]+$/.test(first.id)) return { notice };
	return { notice, discover: { scope, folder: first.id, query } };
}

export function createBrainReads(
	drive: DriveFetch,
	now = () => new Date(),
	withheld: ReadonlySet<string> = new Set(),
	sleep: (ms: number) => Promise<void> = (ms) => new Promise((r) => setTimeout(r, ms)),
) {
	/** One idempotent Sheets GET, retried only on 429 or 503 and only within the bounded delay. */
	async function sheetsGet(path: string): Promise<Response> {
		for (let attempt = 1; ; attempt++) {
			const res = await drive(path);
			if (res.status !== 429 && res.status !== 503) return res;
			await res.body?.cancel().catch(() => {});
			const wait = retryAfterMs(res.headers.get("retry-after"), now().getTime(), attempt);
			if (attempt >= SHEET_MAX_ATTEMPTS || wait > SHEET_MAX_RETRY_DELAY_MS)
				throw new BrainError("rate_limited", "Google Sheets is rate limiting this read. Nothing is authoritative. Try again later.");
			await sleep(wait);
		}
	}

	type FolderMeta = { id?: string; mimeType?: string; parents?: string[]; trashed?: boolean; driveId?: string };
	async function folderMeta(id: string): Promise<FolderMeta> {
		const params = new URLSearchParams({ fields: "id,mimeType,parents,trashed,driveId", supportsAllDrives: "true" });
		const res = await drive(`/drive/v3/files/${encodeURIComponent(id)}?${params}`);
		if (res.status === 404) throw new BrainError("not_in_scope", "The folder is not inside this scope.");
		if (!res.ok) throw new BrainError("drive_error", `Drive folder lookup answered ${res.status}.`);
		return (await res.json()) as FolderMeta;
	}

	/**
	 * Proves a subfolder sits under the scope root by walking its parents upward, at most MAX_NESTED_DEPTH
	 * hops. Every hop must be one real folder (not a shortcut), untrashed, not withheld, with exactly one
	 * parent, in the same shared drive as the root. Anything else is refused rather than guessed.
	 */
	async function nestedFolder(scope: BrainScope, folder: string, rootMeta: FolderMeta) {
		const root = BRAIN_FOLDERS[scope];
		if (folder === root) return { id: root, depth: 0 };
		if (ROOT_ONLY_SCOPES.has(scope)) throw new BrainError("not_in_scope", "The folder is not inside this scope.");
		if (withheld.has(folder)) throw new BrainError("not_in_scope", "The folder is not inside this scope.");
		let id = folder;
		for (let depth = 1; depth <= MAX_NESTED_DEPTH; depth++) {
			// Registered roots require their own key except the exact pre-existing Core case paths.
			// Exceptions still prove every parent, Drive, withholding and depth constraint below.
			if (REGISTERED_ROOTS.has(id) && INHERITED_CORE_CASE_HOME[scope] !== id)
				throw new BrainError("not_in_scope", "The folder is not inside this scope.");
			const meta = await folderMeta(id);
			if (meta.id !== id || meta.mimeType !== FOLDER_MIME || meta.trashed !== false || withheld.has(id))
				throw new BrainError("not_in_scope", "The folder is not inside this scope.");
			if (!Array.isArray(meta.parents) || meta.parents.length !== 1 || meta.driveId !== rootMeta.driveId)
				throw new BrainError("not_in_scope", "The folder is not inside this scope.");
			const parent = meta.parents[0]!;
			if (parent === root) return { id: folder, depth: depth };
			if (withheld.has(parent)) throw new BrainError("not_in_scope", "The folder is not inside this scope.");
			id = parent;
		}
		throw new BrainError("not_in_scope", `The folder is more than ${MAX_NESTED_DEPTH} levels below this scope.`);
	}

	/**
	 * Drive answers a children query on a folder the service account cannot see with an empty, complete
	 * listing, exactly like a healthy empty folder. Proving the registered root itself is visible first is
	 * what separates the two, so an access gap is refused instead of reported as an empty brain.
	 */
	async function scopeRoot(scope: BrainScope): Promise<FolderMeta> {
		const id = BRAIN_FOLDERS[scope];
		if (withheld.has(id)) throw new BrainError("not_in_scope", "The folder is not inside this scope.");
		const params = new URLSearchParams({ fields: "id,mimeType,trashed,driveId", supportsAllDrives: "true" });
		const res = await drive(`/drive/v3/files/${encodeURIComponent(id)}?${params}`);
		if (res.status === 403 || res.status === 404) {
			await res.body?.cancel().catch(() => {});
			throw new BrainError("folder_unreadable", "The gateway cannot see this scope's registered folder, so its contents are unknown. This is an access gap, not an empty folder.");
		}
		if (!res.ok) throw new BrainError("drive_error", `Drive folder lookup answered ${res.status}.`);
		const meta = (await res.json()) as FolderMeta;
		if (meta.id !== id || meta.mimeType !== FOLDER_MIME || meta.trashed !== false)
			throw new BrainError("folder_unreadable", "This scope's registered folder is not a live folder the gateway can see. Its contents are unknown.");
		return meta;
	}

	async function discover(scope: BrainScope, query?: string, folder?: string) {
		const rootMeta = await scopeRoot(scope);
		const nested = folder === undefined ? undefined : await nestedFolder(scope, folder, rootMeta);
		const parentId = nested?.id ?? BRAIN_FOLDERS[scope];
		const files: BrainFile[] = [];
		const seen = new Set<string>();
		let pageToken = "";
		do {
			const q =
				`'${parentId}' in parents and trashed=false` +
				(query ? ` and name contains '${escapeQuery(query)}'` : "");
			const params = new URLSearchParams({
				q,
				orderBy: "modifiedTime desc",
				pageSize: "100",
				fields: "nextPageToken,incompleteSearch,files(id,name,mimeType,modifiedTime,version)",
				supportsAllDrives: "true",
				includeItemsFromAllDrives: "true",
				...(pageToken ? { pageToken } : {}),
			});
			const res = await drive(`/drive/v3/files?${params}`);
			if (!res.ok) throw new BrainError("drive_error", `Drive discovery answered ${res.status}.`);
			const body = (await res.json()) as { files?: BrainFile[]; nextPageToken?: string; incompleteSearch?: boolean };
			if (!Array.isArray(body.files) || body.incompleteSearch) throw new BrainError("incomplete_discovery", "Drive discovery was incomplete.");
			if (body.files.some((f) => !f.id || !f.name || !f.mimeType || !f.modifiedTime))
				throw new BrainError("incomplete_discovery", "Drive discovery returned incomplete file metadata.");
			files.push(...body.files);
			pageToken = body.nextPageToken ?? "";
			if (pageToken && seen.has(pageToken)) throw new BrainError("incomplete_discovery", "Drive repeated a discovery page.");
			seen.add(pageToken);
		} while (pageToken);
		const listed = files.filter((f) => !withheld.has(f.id));
		return {
			scope,
			folderId: BRAIN_FOLDERS[scope],
			...(nested ? { folder: nested } : {}),
			files: listed,
			complete: true,
			withheld: files.length - listed.length,
			readAt: now().toISOString(),
		};
	}

	/**
	 * One cheap request for the daily check, which has a request budget: the registered folder itself is
	 * visible to the gateway. A one-item children listing cannot prove that, because it is empty and
	 * successful for an invisible folder too.
	 */
	async function probe(scope: BrainScope) {
		await scopeRoot(scope);
		return { scope, folderId: BRAIN_FOLDERS[scope], reachable: true };
	}

	/**
	 * A spreadsheet reads one whole tab at a time through the Sheets values API, using the same read-only
	 * Drive credential. Without a tab it returns the tab list, so the caller can choose. Rows keep their
	 * sheet row numbers so a cited row can be checked against the source.
	 */
	async function sheetText(id: string, sheet?: string): Promise<string> {
		const meta = await sheetsGet(`/v4/spreadsheets/${encodeURIComponent(id)}?fields=${encodeURIComponent("sheets.properties(title,sheetId,gridProperties(rowCount,columnCount))")}`);
		if (!meta.ok) throw new BrainError("drive_error", `Spreadsheet lookup answered ${meta.status}.`);
		const tabs = ((await meta.json()) as { sheets?: { properties?: { title?: string; sheetId?: number } }[] }).sheets?.map((s) => s.properties?.title ?? "") ?? [];
		if (!tabs.length || tabs.some((t) => !t)) throw new BrainError("incomplete_export", "The spreadsheet returned no complete tab list.");
		if (sheet === undefined) return `Spreadsheet tabs. Pass one exact title as sheet to read that whole tab.\n${tabs.map((t) => `- ${t}`).join("\n")}\n`;
		if (!tabs.includes(sheet)) throw new BrainError("sheet_not_found", "That tab is not in this spreadsheet.");
		const range = `'${sheet.replace(/'/g, "''")}'`;
		const res = await sheetsGet(
			`/v4/spreadsheets/${encodeURIComponent(id)}/values/${encodeURIComponent(range)}?majorDimension=ROWS&valueRenderOption=FORMATTED_VALUE`,
		);
		if (res.status !== 200 || !res.body) throw new BrainError("incomplete_export", "The spreadsheet tab did not return completely.");
		const body = (await boundedJson(res.body)) as { range?: string; values?: unknown[][] };
		const start = Number(body.range?.match(/![A-Z]+(\d+)/)?.[1] ?? "1");
		if (!Number.isInteger(start) || start < 1) throw new BrainError("incomplete_export", "The spreadsheet tab range was unreadable.");
		const values = body.values ?? [];
		const parts = [sheetHeader(sheet)];
		let length = parts[0]!.length;
		for (let i = 0; i < values.length; i++) {
			const row = values[i]!;
			// FORMATTED_VALUE cells are normally strings. Normalize in place instead of allocating
			// another array for every row of a cold read.
			for (let c = 0; c < row.length; c++) if (typeof row[c] !== "string") row[c] = String(row[c] ?? "");
			const line = `R${start + i}\t${JSON.stringify(row)}\n`;
			length += line.length;
			if (length > SHEET_MAX_CHARS) throw new BrainError("too_large", "Tab exceeds the full-read limit. Nothing is authoritative.");
			parts.push(line);
		}
		if (!values.length) parts.push("\n");
		return parts.join("");
	}

	/** Reads one whole document. Verifies direct membership in scope before and after, and that the version did not change. */
	async function readWhole(scope: BrainScope, id: string, folder?: string, sheet?: string, rows?: RowRequest) {
		try {
			return await verifiedWhole(scope, id, folder, sheet, rows);
		} catch (e) {
			// A failed proof, including revoked Drive access, must not leave a reusable entry.
			sheetCache.forget(id);
			throw e;
		}
	}

	async function verifiedWhole(scope: BrainScope, id: string, folder?: string, sheet?: string, rows?: RowRequest) {
		if (withheld.has(id)) throw new BrainError("not_in_scope", "The file is not a readable document in this scope.");
		const inventory = await discover(scope, undefined, folder);
		const found = inventory.files.find((f) => f.id === id);
		if (!found || !READABLE_MIME.includes(found.mimeType))
			throw new BrainError("not_in_scope", "The file is not a readable document in this scope.");
		if (sheet !== undefined && found.mimeType !== SHEET_MIME) throw new BrainError("not_a_spreadsheet", "Only a spreadsheet takes a sheet.");
		const before = await fileVersion(drive, id);
		if (rows?.version !== undefined && rows.version !== before.version)
			throw new BrainError("changed_during_read", "Document changed since the earlier pages. Restart the read with one version.");
		const rowPage = rows ? await sheetRows(id, sheet!, rows) : undefined;
		const tab = !rows && found.mimeType === SHEET_MIME && sheet !== undefined;
		const cached = tab ? sheetCache.get(id, before.version!, sheet) : undefined;
		const text =
			rowPage !== undefined ? rowPage.text : cached !== undefined
				? cached
				: found.mimeType === SHEET_MIME
				? await sheetText(id, sheet)
				: await fullText(
						await drive(
							`/drive/v3/files/${encodeURIComponent(id)}${
								found.mimeType === "application/vnd.google-apps.document" ? "/export?mimeType=text/plain&supportsAllDrives=true" : "?alt=media&supportsAllDrives=true"
							}`,
						),
					);
		const after = await fileVersion(drive, id);
		if (after.version !== before.version) throw new BrainError("changed_during_read", "Document changed during the read. Read again.");
		// Rechecks the whole parent chain too, so a folder moved out of scope mid-read is refused.
		const membership = await discover(scope, undefined, folder).catch((e) => {
			if (e instanceof BrainError && e.code === "not_in_scope") throw new BrainError("left_scope", "Document left the selected scope during the read.");
			throw e;
		});
		if (!membership.files.some((f) => f.id === id)) throw new BrainError("left_scope", "Document left the selected scope during the read.");
		if (tab && cached === undefined) sheetCache.set(id, before.version!, sheet, text);
		const sourcePointer = !rows && found.mimeType === "application/vnd.google-apps.document" && folder === undefined
			? historyPointer(scope, text, inventory.files, membership.files) : undefined;
		return { file: before, text, sourcePointer, readAt: now().toISOString(), folder: inventory.folder, ...(sheet !== undefined ? { sheet } : {}), ...(rowPage ? { rowPage } : {}) };
	}

	/**
	 * Native row ranges. Sheets drops each range's empty tail, which may or may not be the tab's global tail,
	 * so trailing empty rows of a range are carried forward as `pending` (always the rows just before `start`)
	 * and are written only once a later populated row proves they are interior. The final page discards them.
	 * Concatenating every page's text therefore reproduces the whole-tab serializer byte for byte.
	 */
	async function sheetRows(id: string, sheet: string, req: RowRequest) {
		const meta = await sheetsGet(`/v4/spreadsheets/${encodeURIComponent(id)}?fields=${encodeURIComponent("sheets.properties(title,gridProperties(rowCount,columnCount))")}`);
		if (!meta.ok) throw new BrainError("drive_error", `Spreadsheet lookup answered ${meta.status}.`);
		const tabs = (await meta.json()) as { sheets?: { properties?: { title?: string; gridProperties?: { rowCount?: number } } }[] };
		const tab = tabs.sheets?.find((s) => s.properties?.title === sheet)?.properties;
		if (!tab) throw new BrainError("sheet_not_found", "That tab is not in this spreadsheet.");
		const grid = tab.gridProperties?.rowCount;
		if (!Number.isSafeInteger(grid) || grid! < 1) throw new BrainError("incomplete_export", "The spreadsheet returned no valid grid row bound.");
		if (req.grid !== undefined && req.grid !== grid) throw new BrainError("changed_during_read", "The tab's grid changed since the earlier pages. Restart the read.");
		const { start } = req;
		if (start > grid!) throw new BrainError("invalid_row_range", "start_row exceeds the grid row bound.");
		let end = Math.min(grid!, start + req.count - 1);
		let values: unknown[][];
		while (true) {
			const range = `'${sheet.replace(/'/g, "''")}'!${start}:${end}`;
			const res = await sheetsGet(`/v4/spreadsheets/${encodeURIComponent(id)}/values/${encodeURIComponent(range)}?majorDimension=ROWS&valueRenderOption=FORMATTED_VALUE`);
			if (res.status !== 200 || !res.body || res.headers.has("content-range")) throw new BrainError("incomplete_export", "The spreadsheet range did not return completely.");
			try {
				const body = (await boundedJson(res.body, ROW_PAGE_MAX_BYTES)) as { range?: string; values?: unknown[][] };
				values = body.values ?? [];
				const first = Number(body.range?.match(/![A-Z]*(\d+)/)?.[1] ?? start);
				if (first !== start || !Array.isArray(values) || values.length > end - start + 1 || values.some((r) => !Array.isArray(r)))
					throw new BrainError("incomplete_export", "The spreadsheet returned an invalid row range.");
				break;
			} catch (e) {
				if (!(e instanceof BrainError) || e.code !== "too_large") throw e;
				if (end === start) throw new BrainError("row_too_large", `Row R${start} exceeds the bounded row-read budget. Nothing was truncated. Read it with character-offset mode (sheet and expect_version), which returns flagged partial rows.`);
				end = start + Math.floor((end - start) / 2);
			}
		}
		const enc = new TextEncoder();
		const parts: string[] = [];
		let chars = 0;
		let bytes = 0;
		const fits = (line: string) => {
			const b = enc.encode(line).byteLength;
			if (chars + line.length > req.maxChars || bytes + b > req.maxChars) return false;
			parts.push(line);
			chars += line.length;
			bytes += b;
			return true;
		};
		const tooLarge = (row: number) =>
			new BrainError("row_too_large", `Row R${row} does not fit max_chars ${req.maxChars}. Nothing was truncated. Raise max_chars up to ${MAX_PAGE_CHARS}, or read it with character-offset mode, which returns flagged partial rows.`);
		let header = req.header;
		if (!header) {
			if (!fits(sheetHeader(sheet))) throw tooLarge(start);
			header = true;
		}
		let emitted = req.emitted;
		let pending = req.pending;
		let next: number;
		if (values.length) {
			// Rows before start that were held back are interior now, because this range has a populated row.
			while (pending > 0) {
				if (!fits(`R${start - pending}\t[]\n`)) break;
				pending--;
				emitted = true;
			}
			if (pending > 0) {
				if (!parts.length) throw tooLarge(start - pending);
				next = start;
			} else {
				let i = 0;
				for (; i < values.length; i++) {
					const row = values[i]!;
					for (let c = 0; c < row.length; c++) if (typeof row[c] !== "string") row[c] = String(row[c] ?? "");
					if (!fits(`R${start + i}\t${JSON.stringify(row)}\n`)) break;
					emitted = true;
				}
				if (i === 0 && !parts.length) throw tooLarge(start);
				if (i < values.length) next = start + i;
				else {
					next = end + 1;
					pending = end - (start + values.length - 1);
				}
			}
		} else {
			next = end + 1;
			pending += end - start + 1;
		}
		const done = next > grid!;
		// The whole-tab serializer writes one empty line after the header when the tab has no values.
		if (done && !emitted) parts.push("\n");
		return {
			text: parts.join(""),
			start_row: start,
			covered_end_row: next - 1,
			grid_row_count: grid!,
			held_empty_rows: done ? 0 : pending,
			discarded_tail_rows: done ? pending : 0,
			next_row: done ? null : next,
			serializer: SHEET_TEXT_FORMAT,
			state: done ? null : { next, pending, emitted, grid: grid! },
		};
	}

	/** One bounded native row page, with the same scope, withholding and version proofs as read. */
	async function readRows(scope: BrainScope, id: string, sheet: string, req: RowRequest, folder?: string) {
		if (!Number.isSafeInteger(req.start) || req.start < 1 || !Number.isSafeInteger(req.count) || req.count < 1 || req.count > MAX_PAGE_ROWS)
			throw new BrainError("invalid_row_range", `Row mode requires start_row >= 1 and max_rows from 1 to ${MAX_PAGE_ROWS}.`);
		if (!Number.isSafeInteger(req.pending) || req.pending < 0 || req.pending >= req.start) throw new BrainError("invalid_cursor", "The row cursor is invalid.");
		const maxChars = Math.min(Math.max(1, req.maxChars), MAX_PAGE_CHARS);
		const { file, readAt, folder: nested, rowPage } = await readWhole(scope, id, folder, sheet, { ...req, maxChars });
		return { file, scope, ...(nested ? { folder: nested } : {}), sheet, readAt, ...rowPage! };
	}

	/** Whole document verified, returned in pages so large documents fit an MCP reply. */
	async function read(scope: BrainScope, id: string, offset = 0, maxChars = DEFAULT_PAGE_CHARS, folder?: string, sheet?: string, expectVersion?: string, expectContent?: string, queries?: string[], allowDiscovery = false) {
		const { file, text, readAt, folder: nested, sourcePointer } = await readWhole(scope, id, folder, sheet);
		return { file, scope, ...(allowDiscovery && sourcePointer && offset === 0 ? { sourcePointer } : {}), ...(nested ? { folder: nested } : {}), ...(sheet !== undefined ? { sheet } : {}), readAt, ...(await page(text, file, offset, maxChars, sheet, expectVersion, expectContent, queries)) };
	}
	/** Proves the pinned file is still an untrashed readable child of its pinned parent in its pinned drive. Returns its MIME type. */
	async function pinnedMember(pin: PinnedFile, code: "not_in_scope" | "left_scope"): Promise<string> {
		const refuse = () => new BrainError(code, code === "left_scope" ? "Document left the selected scope during the read." : "The file is not a readable document in this scope.");
		const params = new URLSearchParams({ fields: "id,mimeType,driveId,trashed", supportsAllDrives: "true" });
		const res = await drive(`/drive/v3/files/${encodeURIComponent(pin.id)}?${params}`);
		if (res.status === 404) throw refuse();
		if (!res.ok) throw new BrainError("drive_error", `Drive file lookup answered ${res.status}.`);
		const meta = (await res.json()) as { id?: string; mimeType?: string; driveId?: string; trashed?: boolean };
		if (meta.id !== pin.id || meta.driveId !== pin.drive || meta.trashed !== false || !PINNED_MIME.includes(meta.mimeType ?? "")) throw refuse();
		await pinAncestry(pin.parent, refuse);
		let pageToken = "";
		const seen = new Set<string>();
		do {
			const q = new URLSearchParams({
				q: `'${pin.parent}' in parents and trashed=false`,
				pageSize: "1000",
				fields: "nextPageToken,incompleteSearch,files(id)",
				supportsAllDrives: "true",
				includeItemsFromAllDrives: "true",
				...(pageToken ? { pageToken } : {}),
			});
			const list = await drive(`/drive/v3/files?${q}`);
			if (!list.ok) throw new BrainError("drive_error", `Drive discovery answered ${list.status}.`);
			const body = (await list.json()) as { files?: { id?: string }[]; nextPageToken?: string; incompleteSearch?: boolean };
			if (!Array.isArray(body.files) || body.incompleteSearch) throw new BrainError("incomplete_discovery", "Drive discovery was incomplete.");
			if (body.files.some((f) => f.id === pin.id)) return meta.mimeType!;
			pageToken = body.nextPageToken ?? "";
			if (pageToken && seen.has(pageToken)) throw new BrainError("incomplete_discovery", "Drive repeated a discovery page.");
			seen.add(pageToken);
		} while (pageToken);
		throw refuse();
	}

	/** Refuses a pin whose parent folder, or any folder above it up to the drive root, is withheld. */
	async function pinAncestry(parent: string, refuse: () => BrainError) {
		let id = parent;
		for (let hop = 0; hop < MAX_PIN_ANCESTRY; hop++) {
			if (withheld.has(id)) throw refuse();
			const params = new URLSearchParams({ fields: "id,parents", supportsAllDrives: "true" });
			const res = await drive(`/drive/v3/files/${encodeURIComponent(id)}?${params}`);
			if (res.status === 404) throw refuse();
			if (!res.ok) throw new BrainError("drive_error", `Drive folder lookup answered ${res.status}.`);
			const meta = (await res.json()) as { id?: string; parents?: string[] };
			if (meta.id !== id) throw refuse();
			// A shared drive's top folder has no parents. My Drive folders end at a root that is never withheld.
			if (!Array.isArray(meta.parents) || meta.parents.length === 0) return;
			if (meta.parents.length !== 1) throw refuse();
			id = meta.parents[0]!;
		}
		throw refuse();
	}

	/** One pinned exact file outside every scope root, with the same complete-read and same-version rules as read. */
	async function readPinned(exception: string, pin: PinnedFile, offset = 0, maxChars = DEFAULT_PAGE_CHARS, expectVersion?: string, expectContent?: string, queries?: string[]) {
		if (withheld.has(pin.id) || withheld.has(pin.parent)) throw new BrainError("not_in_scope", "The file is not a readable document in this scope.");
		const mimeType = await pinnedMember(pin, "not_in_scope");
		const before = await fileVersion(drive, pin.id);
		const text = await fullText(
			await drive(
				`/drive/v3/files/${encodeURIComponent(pin.id)}${mimeType === "application/vnd.google-apps.document" ? "/export?mimeType=text/plain&supportsAllDrives=true" : "?alt=media&supportsAllDrives=true"}`,
			),
		);
		const after = await fileVersion(drive, pin.id);
		if (after.version !== before.version) throw new BrainError("changed_during_read", "Document changed during the read. Read again.");
		await pinnedMember(pin, "left_scope");
		return { file: before, exception, readAt: now().toISOString(), ...(await page(text, before, offset, maxChars, undefined, expectVersion, expectContent, queries)) };
	}

	async function page(text: string, file: BrainFile, offset: number, maxChars: number, sheet?: string, expectVersion?: string, expectContent?: string, queries?: string[]) {
		// A multi-page read is one authoritative read only when every page saw the same version.
		if (expectVersion !== undefined && file.version !== expectVersion)
			throw new BrainError("changed_during_read", "Document changed since the earlier pages. Read again from offset 0.");
		// Every page re-exports the whole document, and Drive has served different export bodies under one
		// unchanged file.version. The digest of the exact text the offsets index is the real continuity proof.
		const contentSha256 = await contentDigest(text);
		if (expectContent !== undefined && contentSha256 !== expectContent)
			throw new BrainError("changed_during_read", "Document text differs from the earlier pages even though its version did not. Read again from offset 0.");
		const size = Math.min(Math.max(1, maxChars), MAX_PAGE_CHARS);
		let retrieval: object | undefined;
		if (queries !== undefined) {
			if (offset !== 0 || sheet !== undefined)
				throw new BrainError("invalid_retrieval", "Pass queries only for a document at offset 0, without sheet. Omit queries to read every source page.");
			const selection = selectPassages(text, queries, size);
			retrieval = {
				...selection,
				...(selection.mode === "selected-sections" ? { passages: selection.passages.map(({ start, end, heading }) => ({ start, end, heading })) } : {}),
				sourceVerifiedComplete: true,
				dependenciesComplete: false,
				notice: "Literal selection is not a complete task or authority check. Read relevant dependent sources and resolve precedence from current authority. For HQ decision topics use decisions with queries. Omit queries and read every page when completeness is required or relevant evidence is missing.",
			};
			if (selection.mode === "selected-sections") return {
				totalChars: text.length,
				contentSha256,
				offset: 0,
				nextOffset: null,
				coverage: "selected-sections",
				text: selection.passages.map((p) => p.text).join("\n"),
				retrieval,
			};
		}
		const start = Math.min(Math.max(0, offset), text.length);
		let end = Math.min(text.length, start + size);
		let partialRow = false;
		if (sheet !== undefined && end < text.length) {
			// Tab pages end on a row boundary. A single row longer than the page is split and flagged.
			const lastBreak = text.lastIndexOf("\n", end - 1);
			if (lastBreak >= start) end = lastBreak + 1;
			else partialRow = true;
		}
		return {
			totalChars: text.length,
			contentSha256,
			offset: start,
			nextOffset: end < text.length ? end : null,
			...(partialRow ? { partialRow: true } : {}),
			...(retrieval ? { coverage: "full-read-page", retrieval } : {}),
			text: text.slice(start, end),
		};
	}

	async function currentLog() {
		const { file, text, readAt } = await readWhole(DECISION_LOG_SCOPE, CURRENT_DECISION_LOG);
		return { text, base: {
			file, readAt, totalChars: text.length, authority: "current-log-only",
			sourceUrl: "https://docs.google.com/document/d/" + CURRENT_DECISION_LOG + "/edit",
		} };
	}

	async function decisions() {
		const { text, base } = await currentLog();
		return { ...base, newest: newestDecisionHeadings(text) };
	}

	async function decisionLookup(options: {
		queries: string[]; max_chars?: number; start_match?: number; expect_selection?: string;
	}) {
		const { text, base } = await currentLog();
		const file = base.file;
		const start = options.start_match ?? 0;
		if (!file.version || (start && !options.expect_selection))
			throw new BrainError("invalid_retrieval", "Start at zero and pin the returned selectionSha256 on every continuation.");
		const contentSha256 = await contentDigest(text);
		const selectionSha256 = await contentDigest(JSON.stringify([CURRENT_DECISION_LOG, file.version, contentSha256, options.queries]));
		if (options.expect_selection !== undefined && options.expect_selection !== selectionSha256)
			throw new DecisionSelectionConflict();
		const result = decisionEvidence(text, options.queries, start, options.max_chars ?? 12000);
		if ("reason" in result)
			throw new BrainError("invalid_retrieval", "Decision evidence incomplete (" + result.reason +
				(result.requiredChars ? ", required source characters " + result.requiredChars : "") + "). Use a larger bounded page or verified read.");
		return { ...base, contentSha256, selectionSha256, ...result };
	}

	return { discover, probe, read, readRows, readPinned, decisions, decisionLookup };
}
