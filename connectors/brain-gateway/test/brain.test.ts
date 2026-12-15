import { withRoots } from "./roots.ts";
import { test } from "node:test";
import assert from "node:assert/strict";
import { generateKeyPairSync } from "node:crypto";
import {
	allowedScopes,
	assertScope,
	BrainError,
	BRAIN_FOLDERS,
	createBrainReads,
	CURRENT_DECISION_LOG,
	MAX_CHARS,
	newestDecisionHeadings,
} from "../src/brain.ts";
import { driveFetch, parseKey, signAssertion } from "../src/google.ts";
import { runTool, TOOLS } from "../src/tools.ts";
import { selectPassages } from "../src/retrieval.ts";

const DOC = "application/vnd.google-apps.document";
const SCOPES = "hq-core,ep-core,ag-core";

test("literal selection keeps whole entries, preamble, every date and exact source offsets", () => {
	const source = "Log\r\nNovember 1, 2026. Earlier naming\r\nOld widget name. See the owning source.\r\nNovember 3, 2026. Current naming\r\nWIDGET is now the official name.\r\nNovember 3, 2026. Qualification\r\nWidget names are internal only.\r\nNovember 2, 2026. Unrelated\r\nOther work.\r\n";
	const selected = selectPassages(source, ["widget"], 1000);
	assert.equal(selected.mode, "selected-sections");
	if (selected.mode !== "selected-sections") throw new Error("Expected selection");
	assert.equal(selected.matchedSections, 3);
	assert.equal(selected.totalSections, 4);
	assert.equal(selected.passages[0].text, "Log\r\n");
	for (const p of selected.passages) assert.equal(p.text, source.slice(p.start, p.end));
	assert.ok(selected.passages.some((p) => p.text.includes("owning source")));
	assert.ok(selected.passages.some((p) => p.text.includes("internal only")));
	assert.ok(!selected.passages.some((p) => p.text.includes("Other work")));
});

test("retrieval is literal OR, retains outer Markdown context and falls back instead of truncating", () => {
	const source = "Preamble\n# First\nWidget a.*b\n## Nested\nQualification.\n# Second\nOther topic\n";
	const selected = selectPassages(source, ["a.*b", "topic"], 1000);
	assert.equal(selected.mode, "selected-sections");
	if (selected.mode !== "selected-sections") throw new Error("Expected selection");
	assert.equal(selected.matchedSections, 2);
	assert.ok(selected.passages[1].text.includes("Qualification"));
	assert.equal(selectPassages(source, ["a.+b"], 1000).mode, "full-read-fallback");
	assert.equal(selectPassages("# First\nImagination.\n# Second\nOther.\n", ["agi"], 1000).mode, "full-read-fallback");
	const allChars = selected.passages.map((p) => p.text).join("\n").length;
	assert.equal(selectPassages(source, ["a.*b", "topic"], allChars).mode, "selected-sections");
	assert.equal(selectPassages(source, ["a.*b", "topic"], allChars - 1).mode, "full-read-fallback");
	assert.equal(selectPassages("A paragraph\nA qualification", ["paragraph"], 1000).mode, "full-read-fallback");
	assert.equal(selectPassages("# Title\nIntro\nNovember 1, 2026. Entry\nWidget\nNovember 2, 2026. Entry\nOther\n", ["widget"], 1000).mode, "full-read-fallback");
});

type F = { id: string; name: string; mimeType: string; modifiedTime: string; version: string };
const file = (id: string, extra: Partial<F> = {}): F => ({ id, name: `n-${id}`, mimeType: DOC, modifiedTime: "2026-11-20T00:00:00Z", version: "1", ...extra });

/** Fake Drive: folder listings, per-file versions and exports. Hooks let a test mutate state mid-read. */
function fakeDrive(opts: {
	pages?: F[][];
	bodies?: Record<string, string>;
	versions?: Record<string, string[]>;
	exportInit?: (id: string) => ResponseInit & { headers?: Record<string, string> };
	listingsAfterRead?: F[][];
}) {
	const calls: string[] = [];
	let listCalls = 0;
	const verIdx: Record<string, number> = {};
	const drive = async (path: string) => {
		calls.push(path);
		const url = new URL(path, "https://x");
		if (url.pathname === "/drive/v3/files" && url.searchParams.get("q")) {
			const token = url.searchParams.get("pageToken");
			const pages = opts.pages ?? [[]];
			const idx = token ? Number(token) : 0;
			listCalls++;
			// Listings after the first complete discovery use the post-read set, when given.
			const set = listCalls > pages.length && opts.listingsAfterRead ? opts.listingsAfterRead : pages;
			return new Response(JSON.stringify({ files: set[idx] ?? [], nextPageToken: idx + 1 < set.length ? String(idx + 1) : undefined }), { status: 200 });
		}
		const exp = url.pathname.match(/^\/drive\/v3\/files\/([^/]+)\/export$/);
		const media = url.pathname.match(/^\/drive\/v3\/files\/([^/]+)$/);
		if (exp || (media && url.searchParams.get("alt") === "media")) {
			const id = (exp ?? media)![1];
			const init = opts.exportInit?.(id) ?? {};
			return new Response(opts.bodies?.[id] ?? "", { status: 200, ...init });
		}
		if (media) {
			const id = media[1];
			const list = opts.versions?.[id] ?? ["1"];
			const i = verIdx[id] ?? 0;
			verIdx[id] = i + 1;
			return new Response(JSON.stringify(file(id, { version: list[Math.min(i, list.length - 1)] })), { status: 200 });
		}
		return new Response("nope", { status: 404 });
	};
	return { drive: withRoots(drive, { calls }), calls };
}

test("only allowed scopes resolve, private scopes are refused", () => {
	assert.deepEqual(allowedScopes("hq-core, ep-core ,bogus"), ["hq-core", "ep-core"]);
	assert.deepEqual(allowedScopes(undefined), []);
	assert.equal(assertScope(SCOPES, "hq-core"), "hq-core");
	assert.throws(() => assertScope(SCOPES, "ep-private"), (e: any) => e instanceof BrainError && e.code === "scope_not_allowed");
	assert.throws(() => assertScope(SCOPES, "__proto__"), BrainError);
});

test("an explicit history pointer offers one same-scope discovery route without following it", async () => {
	const folder = file("section", { name: "[XY][V1.0] Handbook, Current", mimeType: "application/vnd.google-apps.folder" });
	const query = "[XY][V1.0] 01 Mission, Current";
	const source = "Mission\r\nSuperseded as the current master on December 6, 2026 by " + query +
		", in Handbook, Current. This file is kept as history and a pointer only.\r\nHistorical text.";
	const doc = file("prior");
	const run = async (before: F[], after = before, text = source, withheld?: string) => {
		const { drive, calls } = fakeDrive({ pages: [[doc, ...before]], listingsAfterRead: [[doc, ...after]], bodies: { prior: text } });
		const env = { ALLOWED_SCOPES: SCOPES, ...(withheld ? { WITHHELD_SOURCES: JSON.stringify([withheld]) } : {}) };
		const result = await runTool("read", { scope: "ep-core", id: doc.id }, env, drive);
		assert.equal(result.ok, true);
		if (!result.ok) throw Error("read failed");
		const page = result.result as { text: string; sourcePointer?: { discover?: unknown } };
		assert.equal(page.text, text);
		assert.equal(calls.filter((path) => path.includes("/export?")).length, 1);
		assert.equal(calls.filter((path) => path.includes("/files?")).length, 2);
		return page.sourcePointer;
	};
	assert.deepEqual((await run([folder]))?.discover, { scope: "ep-core", folder: folder.id, query });
	assert.equal((await run([folder], []))?.discover, undefined);
	assert.equal((await run([folder], [{ ...folder, id: "another" }]))?.discover, undefined);
	assert.equal((await run([folder, { ...folder, id: "second" }]))?.discover, undefined);
	assert.equal((await run([{ ...folder, id: BRAIN_FOLDERS["ag-core"] }]))?.discover, undefined);
	assert.equal((await run([folder], [folder], source, folder.id))?.discover, undefined);
	assert.equal(await run([folder], [folder], "Examples\nThis is a quote:\n" + source), undefined);
	const { drive } = fakeDrive({ pages: [[doc, folder]], bodies: { prior: source } });
	const plain = await createBrainReads(drive).read("ep-core", doc.id);
	assert.equal("sourcePointer" in plain, false);
});

test("discover walks every page and returns complete", async () => {
	const { drive } = fakeDrive({ pages: [[file("a")], [file("b")], [file("c")]] });
	const r = await createBrainReads(drive).discover("hq-core");
	assert.deepEqual(r.files.map((f) => f.id), ["a", "b", "c"]);
	assert.equal(r.complete, true);
	assert.equal(r.folderId, BRAIN_FOLDERS["hq-core"]);
});

test("discover query is escaped into the Drive search", async () => {
	const { drive, calls } = fakeDrive({ pages: [[file("a")]] });
	await createBrainReads(drive).discover("hq-core", "O'Brien\\x");
	const q = new URL(calls[1], "https://x").searchParams.get("q")!;
	assert.match(q, /name contains 'O\\'Brien\\\\x'/);
});

test("incomplete discovery and repeated page tokens fail closed", async () => {
	const incomplete = async () => new Response(JSON.stringify({ files: [file("a")], incompleteSearch: true }), { status: 200 });
	await assert.rejects(createBrainReads(withRoots(incomplete)).discover("hq-core"), /incomplete/);
	const loop = async () => new Response(JSON.stringify({ files: [file("a")], nextPageToken: "same" }), { status: 200 });
	await assert.rejects(createBrainReads(withRoots(loop)).discover("hq-core"), /repeated/);
	const bad = async () => new Response(JSON.stringify({ files: [{ id: "a" }] }), { status: 200 });
	await assert.rejects(createBrainReads(withRoots(bad)).discover("hq-core"), /incomplete/);
});

test("read returns the whole verified document in pages", async () => {
	const text = "x".repeat(250);
	const { drive } = fakeDrive({ pages: [[file("d1")]], bodies: { d1: text } });
	const reads = createBrainReads(drive);
	const first = await reads.read("hq-core", "d1", 0, 100);
	assert.equal(first.totalChars, 250);
	assert.equal(first.text.length, 100);
	assert.equal(first.nextOffset, 100);
	const last = await reads.read("hq-core", "d1", 200, 100);
	assert.equal(last.text.length, 50);
	assert.equal(last.nextOffset, null);
});

test("read queries verify the full source and distinguish selection from complete knowledge", async () => {
	const source = "Log\nNovember 1, 2026. Widget\nOld name.\nNovember 2, 2026. Widget\nNew name. Read the linked operating source.\nNovember 2, 2026. Other\nUnrelated.\n";
	const { drive, calls } = fakeDrive({ pages: [[file("d1")]], bodies: { d1: source } });
	const result = await runTool("read", { scope: "hq-core", id: "d1", queries: ["widget"] }, { ALLOWED_SCOPES: SCOPES }, drive);
	assert.equal(result.ok, true);
	const r = result.result as any;
	assert.equal(r.coverage, "selected-sections");
	assert.equal(r.retrieval.sourceVerifiedComplete, true);
	assert.equal(r.retrieval.dependenciesComplete, false);
	assert.equal(r.totalChars, source.length);
	assert.equal(r.contentSha256.length, 64);
	assert.equal(r.retrieval.matchedSections, 2);
	assert.match(r.text, /Old name/);
	assert.match(r.text, /New name.*linked operating source/);
	assert.doesNotMatch(r.text, /Unrelated/);
	assert.equal("text" in r.retrieval.passages[0], false, "Do not duplicate source text in response metadata");
	assert.equal(calls.filter((p) => p.includes("/export")).length, 1);
	assert.equal(calls.filter((p) => new URL(p, "https://x").searchParams.has("q")).length, 2);
	const pinned = await runTool("read", { scope: "hq-core", id: "d1", queries: ["widget"], expect_content: "0".repeat(64) }, { ALLOWED_SCOPES: SCOPES }, drive);
	assert.equal(pinned.ok, false, "Content pin applies before selection");
});

test("read queries retain qualifications after fenced heading-like examples", async () => {
	for (const fence of ["```", "~~~", "````"]) {
		for (const dated of [false, true]) {
			const heading = dated ? "November 1, 2026. Export rules" : "# Export rules";
			const example = dated ? "November 2, 2026. Example command" : "# Example command";
			const next = dated ? "November 3, 2026. Other" : "# Other";
			const section = `${heading}\nWidget exports are available.\n${fence}sh\n${example}\necho export\n${fence}\nInternal recipients only.\n`;
			const source = `${section}${next}\nUnrelated.\n`;
			const { drive } = fakeDrive({ pages: [[file("d1")]], bodies: { d1: source } });
			const result = await runTool("read", { scope: "hq-core", id: "d1", queries: ["widget"] }, { ALLOWED_SCOPES: SCOPES }, drive);
			assert.equal(result.ok, true);
			const r = result.result as any;
			assert.equal(r.coverage, "selected-sections");
			assert.equal(r.retrieval.matchedSections, 1);
			assert.equal(r.text, section);
		}
	}
});

test("read queries fall back safely and full pages assemble unchanged", async () => {
	const source = "Unstructured widget source with a qualification that must not be separated.";
	const { drive } = fakeDrive({ pages: [[file("d1")]], bodies: { d1: source } });
	const reads = createBrainReads(drive);
	const first = await reads.read("hq-core", "d1", 0, 20, undefined, undefined, undefined, undefined, ["widget"]);
	assert.equal(first.coverage, "full-read-page");
	assert.equal((first.retrieval as any).mode, "full-read-fallback");
	let assembled = first.text;
	let offset = first.nextOffset;
	while (offset !== null) {
		const next = await reads.read("hq-core", "d1", offset, 20, undefined, undefined, first.file.version, first.contentSha256);
		assembled += next.text;
		offset = next.nextOffset;
	}
	assert.equal(assembled, source);
	const ordinary = await reads.read("hq-core", "d1");
	assert.equal("retrieval" in ordinary, false, "Existing calls keep their contract");
});

test("read queries cannot bypass scopes, withholding, changed versions or membership checks", async () => {
	const source = "November 1, 2026. Widget\nOld.\nNovember 2, 2026. Widget\nCurrent.\n";
	for (const [env, principal] of [
		[{ ALLOWED_SCOPES: "ep-core" }, undefined],
		[{ ALLOWED_SCOPES: SCOPES, WITHHELD_SOURCES: '["d1"]' }, undefined],
		[{ ALLOWED_SCOPES: SCOPES }, { kind: "person", email: "unknown@example.com" }],
		[{ ALLOWED_SCOPES: SCOPES }, { kind: "person", email: "don@expertpartners.com" }],
	] as const) {
		const { drive } = fakeDrive({ pages: [[file("d1")]], bodies: { d1: source } });
		const r = await runTool("read", { scope: principal?.email === "don@expertpartners.com" ? "ag-core" : "hq-core", id: "d1", queries: ["widget"] }, env, drive, principal);
		assert.equal(r.ok, false);
		assert.equal(r.status, 403);
	}
	for (const fake of [
		fakeDrive({ pages: [[file("d1")]], bodies: { d1: source }, versions: { d1: ["1", "2"] } }),
		fakeDrive({ pages: [[file("d1")]], bodies: { d1: source }, listingsAfterRead: [[]] }),
		fakeDrive({ pages: [[file("d1")]], bodies: { d1: source }, exportInit: () => ({ headers: { "content-range": "bytes 0-1/99" } }) }),
	]) {
		const r = await runTool("read", { scope: "hq-core", id: "d1", queries: ["widget"] }, { ALLOWED_SCOPES: SCOPES }, fake.drive);
		assert.equal(r.ok, false);
		assert.equal(r.status, 502);
	}
});

test("read rejects queries combined with pagination or spreadsheet arguments before Drive calls", async () => {
	for (const args of [{ offset: 1 }, { sheet: "Tab" }, { start_row: 1 }, { max_rows: 1 }, { cursor: "foreign" }, { queries: [] }, { queries: [" "] }]) {
		const { drive, calls } = fakeDrive({});
		const r = await runTool("read", { scope: "hq-core", id: "d1", queries: ["widget"], ...args }, { ALLOWED_SCOPES: SCOPES }, drive);
		assert.equal(r.status, 400);
		assert.equal(calls.length, 0);
	}
});

test("read refuses files outside the scope, shortcuts and unreadable types", async () => {
	const { drive } = fakeDrive({ pages: [[file("sc", { mimeType: "application/vnd.google-apps.shortcut" }), file("pdf", { mimeType: "application/pdf" })]] });
	const reads = createBrainReads(drive);
	await assert.rejects(reads.read("hq-core", "other"), /not a readable document/);
	await assert.rejects(reads.read("hq-core", "sc"), /not a readable document/);
	await assert.rejects(reads.read("hq-core", "pdf"), /not a readable document/);
});

test("a document that changes during the read is rejected", async () => {
	const { drive } = fakeDrive({ pages: [[file("d1")]], bodies: { d1: "hello" }, versions: { d1: ["1", "2"] } });
	await assert.rejects(createBrainReads(drive).read("hq-core", "d1"), /changed during the read/);
});

test("a document that leaves the scope during the read is rejected", async () => {
	const { drive } = fakeDrive({ pages: [[file("d1")]], bodies: { d1: "hello" }, listingsAfterRead: [[]] });
	// First discovery sees d1, the membership recheck does not.
	let discoveries = 0;
	const wrapped = async (p: string) => {
		if (p.includes("in+parents") || p.includes("in%20parents") || new URL(p, "https://x").searchParams.get("q")) {
			discoveries++;
			if (discoveries >= 2) return new Response(JSON.stringify({ files: [] }), { status: 200 });
		}
		return drive(p);
	};
	await assert.rejects(createBrainReads(wrapped).read("hq-core", "d1"), /left the selected scope/);
});

test("partial, oversized, empty, envelope and invalid UTF-8 exports fail without fallback", async () => {
	const cases: Array<[string, ReturnType<typeof fakeDrive>, RegExp]> = [
		["partial", fakeDrive({ pages: [[file("d1")]], bodies: { d1: "x" }, exportInit: () => ({ headers: { "content-range": "bytes 0-0/9" } }) }), /complete document export/],
		["envelope", fakeDrive({ pages: [[file("d1")]], bodies: { d1: "x" }, exportInit: () => ({ headers: { "content-type": "application/json" } }) }), /not a JSON envelope/],
		["empty", fakeDrive({ pages: [[file("d1")]], bodies: { d1: "   " } }), /empty or exceeds/],
		["large", fakeDrive({ pages: [[file("d1")]], bodies: { d1: "y".repeat(MAX_CHARS + 1) } }), /exceeds the full-read limit/],
	];
	for (const [name, f, re] of cases) await assert.rejects(createBrainReads(f.drive).read("hq-core", "d1"), re, name);
	const bad = {
		drive: async (p: string) => {
			const u = new URL(p, "https://x");
			if (u.searchParams.get("q")) return new Response(JSON.stringify({ files: [file("d1")] }), { status: 200 });
			if (u.pathname.endsWith("/export")) return new Response(new Uint8Array([0xff, 0xfe, 0xfd]), { status: 200 });
			return new Response(JSON.stringify(file("d1")), { status: 200 });
		},
	};
	await assert.rejects(createBrainReads(withRoots(bad.drive)).read("hq-core", "d1"));
});

test("the largest allowed log (about 1.4M characters) reads whole and pages to the end", async () => {
	const big = "z".repeat(1_400_000);
	const { drive } = fakeDrive({ pages: [[file("d1")]], bodies: { d1: big } });
	const reads = createBrainReads(drive);
	let offset: number | null = 0;
	let total = 0;
	while (offset !== null) {
		const page = await reads.read("hq-core", "d1", offset, 200_000);
		total += page.text.length;
		offset = page.nextOffset;
	}
	assert.equal(total, 1_400_000);
});

test("newest decision headings scan the whole text, handle mixed order and same-day ties", () => {
	const text = [
		"2026-11-08. Act by default",
		"# November 20, 2026. Default action rule",
		"November 9, 2026. Older",
		"2026-11-20. Second decision the same day",
		"Plain paragraph that mentions November 21, 2026 mid sentence",
	].join("\n");
	const r = newestDecisionHeadings(text);
	assert.deepEqual(r.map((e) => e.date), ["2026-11-20", "2026-11-20"]);
	assert.throws(() => newestDecisionHeadings("no dated headings here"), /Authority is unverified/);
});

test("decisions reads the current log id from hq-core", async () => {
	const { drive } = fakeDrive({
		pages: [[file(CURRENT_DECISION_LOG)]],
		bodies: { [CURRENT_DECISION_LOG]: "2026-11-20. Newest\n2026-11-08. Older" },
	});
	const r = await createBrainReads(drive).decisions();
	assert.equal(r.newest.length, 1);
	assert.equal(r.authority, "current-log-only");
});

test("tool registry is read-only and exposes exactly four tools", () => {
	assert.deepEqual(TOOLS.map((t) => t.name).sort(), ["decisions", "discover", "list_scopes", "read"]);
	assert.ok(!TOOLS.some((t) => /write|create|update|delete|share|trash|save/i.test(t.name)));
});

test("runTool enforces scope, validates arguments and hides provider detail", async () => {
	const env = { ALLOWED_SCOPES: SCOPES };
	const { drive } = fakeDrive({ pages: [[file("d1")]], bodies: { d1: "hi" } });
	const ok = await runTool("list_scopes", {}, env, drive);
	assert.ok(ok.ok && (ok.result as any).scopes.length === 3);
	const priv = await runTool("discover", { scope: "ep-private" }, env, drive);
	assert.equal(priv.ok, false);
	assert.equal(priv.status, 403);
	const badArgs = await runTool("read", { scope: "hq-core", id: "../etc/passwd" }, env, drive);
	assert.equal(badArgs.status, 400);
	const unknown = await runTool("save_file", {}, env, drive);
	assert.equal(unknown.status, 404);
	const boom = await runTool("discover", { scope: "hq-core" }, env, async () => {
		throw new Error("secret-token-abc https://internal");
	});
	assert.equal(boom.ok, false);
	assert.doesNotMatch(JSON.stringify(boom), /secret-token|internal/);
	const readOk = await runTool("read", { scope: "hq-core", id: "d1" }, env, drive);
	assert.ok(readOk.ok);
	const dec = await runTool("decisions", {}, { ALLOWED_SCOPES: "ep-core" }, drive);
	assert.equal(dec.status, 403);
});

test("the Drive client only reaches GET on the Drive v3 files API", async () => {
	const { privateKey } = generateKeyPairSync("rsa", { modulusLength: 2048 });
	const key = JSON.stringify({ client_email: "sa@example.iam.gserviceaccount.com", private_key: privateKey.export({ type: "pkcs8", format: "pem" }).toString() });
	const seen: Array<{ url: string; method?: string }> = [];
	const fetchImpl = (async (url: string, init?: RequestInit) => {
		seen.push({ url, method: init?.method });
		if (url.includes("oauth2.googleapis.com")) return new Response(JSON.stringify({ access_token: "t", expires_in: 3600 }), { status: 200 });
		return new Response("{}", { status: 200 });
	}) as typeof fetch;
	const drive = driveFetch(key, fetchImpl);
	await drive("/drive/v3/files?q=x");
	await assert.rejects(drive("/drive/v3/about"), /Only the Drive v3 files API/);
	await assert.rejects(drive("/gmail/v1/users/me/messages"), /Only the Drive v3 files API/);
	assert.ok(seen.filter((s) => s.url.includes("googleapis.com/drive")).every((s) => s.method === "GET"));
});

test("the service account assertion asks only for drive.readonly", async () => {
	const { privateKey } = generateKeyPairSync("rsa", { modulusLength: 2048 });
	const k = parseKey(JSON.stringify({ client_email: "sa@x", private_key: privateKey.export({ type: "pkcs8", format: "pem" }).toString() }));
	const jwt = await signAssertion(k, 1_000_000);
	const [, claims] = jwt.split(".");
	const body = JSON.parse(Buffer.from(claims, "base64url").toString());
	assert.equal(body.scope, "https://www.googleapis.com/auth/drive.readonly");
	assert.equal(body.iss, "sa@x");
	assert.equal(body.sub, undefined, "no delegated subject, so no domain-wide delegation");
	assert.throws(() => parseKey(undefined), /not set/);
	assert.throws(() => parseKey("{}"), /not a service account key/);
});

test("a withheld source is neither listed nor readable, by id or by name query", async () => {
	const legacy = file("legacy1", { name: "n-legacy-historical" });
	const env = { ALLOWED_SCOPES: SCOPES, WITHHELD_SOURCES: JSON.stringify(["legacy1"]) };
	const { drive, calls } = fakeDrive({ pages: [[file("d1"), legacy]], bodies: { d1: "hi", legacy1: "old" } });
	const listed = await runTool("discover", { scope: "ep-core" }, env, drive);
	assert.ok(listed.ok);
	assert.deepEqual((listed.result as any).files.map((f: F) => f.id), ["d1"]);
	assert.equal((listed.result as any).withheld, 1);
	assert.doesNotMatch(JSON.stringify(listed), /legacy-historical/);
	const byName = await runTool("discover", { scope: "ep-core", query: "legacy" }, env, drive);
	assert.doesNotMatch(JSON.stringify(byName), /legacy1|legacy-historical/);
	const before = calls.length;
	const read = await runTool("read", { scope: "ep-core", id: "legacy1" }, env, drive);
	assert.equal(read.ok, false);
	assert.equal(read.status, 403);
	assert.equal(calls.length, before, "a withheld read makes no Drive call");
	assert.doesNotMatch(JSON.stringify(read), /old|legacy-historical/);
	const other = await runTool("read", { scope: "ep-core", id: "d1" }, env, drive);
	assert.ok(other.ok);
});

test("a malformed withheld list fails closed instead of serving everything", async () => {
	const { drive } = fakeDrive({ pages: [[file("d1")]], bodies: { d1: "hi" } });
	for (const bad of ["not json", "{\"a\":1}", "[\"ok\", 5]", "[\"../x\"]"]) {
		const r = await runTool("discover", { scope: "ep-core" }, { ALLOWED_SCOPES: SCOPES, WITHHELD_SOURCES: bad }, drive);
		assert.equal(r.ok, false);
		assert.equal(r.status, 502);
	}
	const unset = await runTool("discover", { scope: "ep-core" }, { ALLOWED_SCOPES: SCOPES }, drive);
	assert.ok(unset.ok && (unset.result as any).withheld === 0);
});


const topic = "Decision Log\r\n2026-01-01. Project routing rule\r\nOsprey uses red.\r\nOctober 5, 2026 | Coastal route\r\nReplaces Project routing rule. Use blue.\r\n2026-10-05, Conditions\r\nOsprey stays red inland.\r\n2026-11-11. Decoy\r\nOspreys nest.\r\n";
function topicSource(value = topic, version = "1") {
	return fakeDrive({ pages: [[file(CURRENT_DECISION_LOG)]], bodies: { [CURRENT_DECISION_LOG]: value }, versions: { [CURRENT_DECISION_LOG]: [version] } });
}
function lookup(args: object, value = topic, version = "1") {
	return runTool("decisions", args, { ALLOWED_SCOPES: SCOPES }, topicSource(value, version).drive, { kind: "person", email: "don@expertpartners.com" });
}

test("decision lookup scans the current log, follows renamed replacements and preserves ties and offsets", async () => {
	const r = await lookup({queries: ["osprey"]});
	assert.ok(r.ok);
	const e = r.result as any;
	assert.equal(e.file.id, CURRENT_DECISION_LOG);
	assert.equal(e.scanned, 4);
	assert.equal(e.totalMatches, 3);
	assert.equal(e.newestMatchingDate, "2026-10-05");
	assert.equal(e.sameDayCount, 2);
	assert.equal(e.nextMatch, null);
	assert.equal(e.passages[0].match, "linked");
	assert.equal(e.dependenciesComplete, false);
	assert.equal(e.preamble, "Decision Log\r\n");
	for (const p of e.passages) assert.equal(p.text, topic.slice(p.start, p.end));
	assert.match(e.contentSha256, /^[a-f0-9]{64}$/);
	assert.deepEqual(e.passages.map((p: any) => p.date), ["2026-10-05", "2026-10-05", "2026-01-01"]);
});

test("evidence pages bind query, version and exact export, without dropping matches", async () => {
	const a = { queries: ["osprey"], max_chars: 128 };
	const r = await lookup(a);
	assert.ok(r.ok);
	const e = r.result as any;
	assert.ok(e.nextMatch > 0);
	const b = { ...a, start_match: e.nextMatch, expect_selection: e.selectionSha256 };
	const next = await lookup(b);
	assert.ok(next.ok);
	assert.equal(e.passages.length + (next.result as any).passages.length, 3);
	assert.equal((await lookup({ ...b, expect_selection: undefined })).status, 400);
});

test("only decision selection conflicts return 409, with no mixed data", async () => {
	const args = { queries: ["osprey"], max_chars: 128 };
	const first = await lookup(args);
	assert.ok(first.ok);
	const { nextMatch, selectionSha256 } = first.result as { nextMatch: number; selectionSha256: string };
	assert.ok(nextMatch > 0);
	const page = { ...args, start_match: nextMatch, expect_selection: selectionSha256 };
	for (const failure of [
		await lookup({ ...page, queries: ["decoy"] }),
		await lookup(page, topic + "x"),
		await lookup(page, topic, "2"),
	]) {
		assert.deepEqual(failure, {
			ok: false, status: 409, detail: "changed_during_read",
			error: "Decision source or terms changed. Discard prior pages and start again.",
		});
	}

	// A pin on the request must not turn a mid-read change or failed export into a caller error.
	const id = CURRENT_DECISION_LOG;
	const source = { pages: [[file(id)]], bodies: { [id]: topic } };
	const upstream = (drive: ReturnType<typeof fakeDrive>["drive"]) =>
		runTool("decisions", page, { ALLOWED_SCOPES: SCOPES }, drive);
	const drift = await upstream(fakeDrive({ ...source, versions: { [id]: ["1", "2"] } }).drive);
	assert.ok(!drift.ok);
	assert.equal(drift.detail, "changed_during_read");
	assert.equal(drift.status, 502);
	const outage = await upstream(fakeDrive({ ...source, exportInit: () => ({ status: 503 }) }).drive);
	assert.ok(!outage.ok);
	assert.equal(outage.detail, "incomplete_export");
	assert.equal(outage.status, 502);
});

test("a missing topic returns no unrelated text, malformed or oversize evidence fails closed", async () => {
	const r = await lookup({queries:["unknown"]});
	assert.ok(r.ok);
	assert.equal((r.result as any).coverage, "no-literal-match");
	assert.ok(!JSON.stringify(r).includes("Osprey"));
	for (const source of ["not a log", topic+"2026-02-31. Bad date", topic+"~~~\n", topic+"2026-12-01. Osprey\n"+"x".repeat(200)]) {
		const f = await lookup({queries:["osprey"],max_chars:128},source);
		assert.equal(f.ok,false);
	}
});

test("long sources retain a late entry and avoid sending the unrelated body", async () => {
	const t = topic+"x".repeat(1480000)+"\nDecember 13, 2026. Owner’s choice\nOsprey now uses yellow.\n";
	const r = await lookup({queries:["owner's choice"]}, t);
	assert.ok(r.ok);
	assert.ok(JSON.stringify(r).length<2000);
	assert.match((r.result as any).passages[0].text,/yellow/);
	assert.equal((r.result as any).totalChars,t.length);
});

test("decisions deny out of scope and withdrawn membership without exposing passages", async () => {
	const q = {queries:["osprey"]};
	const bad = topicSource();
	const deny = await runTool("decisions", q, {ALLOWED_SCOPES:"ep-core"},bad.drive);
	assert.equal(deny.status,403);
	assert.equal(bad.calls.length,0);
	const revoked = fakeDrive({ pages:[[file(CURRENT_DECISION_LOG)]], bodies:{[CURRENT_DECISION_LOG]:topic},listingsAfterRead:[[]] });
	const r = await runTool("decisions", q, {ALLOWED_SCOPES:SCOPES},revoked.drive);
	assert.equal(r.ok,false);
	assert.ok(!JSON.stringify(r).includes("Osprey"));
});

test("interleaved dates expose bounded source ranges even when an interrupted word cannot match", async () => {
	const src = [
		"Decision Log", "November 23, 2026. Lookup", "Open the handNovember 24, 2026. Embedded scope",
		"Preserve this decision.", "2026-11-25. Second heading", "book.", "2026-11-26. Other",
		"See November 23, 2026. Real citation.", "~~~", "testNovember 24, 2026. Example", "~~~", "",
	].join("\r\n");
	const result = await lookup({ queries: ["handbook"] }, src);
	assert.ok(result.ok);
	const e = result.result as any;
	assert.equal(e.scanned, 3);
	assert.equal(e.totalMatches, 0);
	assert.deepEqual(e.boundaryWarnings, [{
		offset: src.indexOf("November 24"), start: src.indexOf("November 23"), end: src.indexOf("2026-11-26"),
	}]);
	assert.match(e.boundaryNotice, /interleaved/);
	const found = await lookup({ queries: ["embedded scope"] }, src);
	assert.ok(found.ok);
	const direct = found.result as any;
	assert.deepEqual(direct.boundaryWarnings, e.boundaryWarnings);
	assert.equal(direct.passages[0].text, src.slice(src.indexOf("November 23"), src.indexOf("2026-11-25")));
	assert.equal(direct.contentSha256, e.contentSha256);
	const clean = await lookup({ queries: ["osprey"] });
	assert.ok(clean.ok);
	assert.equal((clean.result as any).boundaryWarnings, undefined);
});
