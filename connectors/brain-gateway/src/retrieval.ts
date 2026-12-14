// Deterministic source selection, not an authority resolver. No summaries, ranking or stored index.
export type Passage = { start: number; end: number; heading: string; text: string };

const DATED = /^(?:#{1,6}\s+)?(?:(?:January|February|March|April|May|June|July|August|September|October|November|December) \d{1,2}, 20\d{2}|20\d{2}-\d{2}-\d{2})(?:[.,:]|\s[-–—|])\s*(?=\S)/i;

/**
 * Keep whole dated entries, or whole outermost Markdown sections. An unstructured source is
 * indivisible: guessing paragraph boundaries could separate a rule from its qualifications.
 * Always retain the preamble. All literal matches across the entire source are included.
 */
function frames(text: string, inspectJoined = false) {
	let fence: string | undefined;
	const lines = [...text.matchAll(/[^\n]*(?:\n|$)/g)].filter((m) => {
		if (!m[0].length) return false;
		const marker = m[0].replace(/\r?\n$/, "").match(/^ {0,3}(`{3,}|~{3,})(.*)$/);
		// Example headings stay inside their enclosing section, along with later qualifications.
		if (fence) {
			if (marker && marker[1]![0] === fence[0] && marker[1]!.length >= fence.length && !marker[2]!.trim()) fence = undefined;
			return false;
		}
		if (marker) {
			fence = marker[1];
			return false;
		}
		return true;
	});
	// An insertion into a word can hide a dated heading and split the original
	// search term. Only report source offsets. Never repair or re-date text here.
	const joined: number[] = [];
	if (inspectJoined) {
		const candidate = new RegExp("(?<=\\p{L})" + DATED.source.slice(1), "giu");
		for (const line of lines) {
			for (const hit of line[0].matchAll(candidate)) {
				if (decisionDate(line[0].slice(hit.index))) joined.push(line.index! + hit.index!);
				if (joined.length > 32) break;
			}
			if (joined.length > 32) break;
		}
	}
	const dated = lines.filter((m) => DATED.test(m[0].trim()));
	const markdown = lines.filter((m) => /^#{1,6}\s+\S/.test(m[0]));
	const level = markdown.reduce((min, m) => Math.min(min, m[0].match(/^#+/)![0].length), 7);
	// Dated and Markdown framing are not mixed. The outermost Markdown heading must be retained.
	const headings = dated.length ? dated : markdown.filter((m) => m[0].startsWith(`${"#".repeat(level)} `));
	return { headings, joined, mixed: dated.length > 0 && markdown.some((m) => !DATED.test(m[0].trim())), dated: dated.length > 0, openFence: !!fence };
}

export function selectPassages(text: string, queries: string[], maxChars: number) {
	const { headings, mixed } = frames(text);
	const fallback = (reason: string) => ({ mode: "full-read-fallback" as const, reason });
	if (mixed) return fallback("mixed-section-framing");
	if (headings.length < 2) return fallback("unstructured-source");
	const terms = [...new Set(queries.map((q) => q.trim().toLowerCase()))];
	if (!terms.length || terms.some((q) => q.length < 2)) return fallback("invalid-query");
	const matchers = literalMatchers(terms);
	const passages: Passage[] = [];
	let matched = 0;
	let chars = 0;
	const add = (start: number, end: number, heading: string) => {
		const value = text.slice(start, end);
		passages.push({ start, end, heading, text: value });
		chars += value.length + (passages.length > 1 ? 1 : 0);
	};
	const first = headings[0]!.index!;
	if (first > 0) add(0, first, "Source preamble");
	for (let i = 0; i < headings.length; i++) {
		const start = headings[i]!.index!;
		const end = headings[i + 1]?.index ?? text.length;
		const value = text.slice(start, end).toLowerCase();
		if (matchers.some((q) => q.test(value))) {
			matched++;
			add(start, end, headings[i]![0].trim());
		}
	}
	if (!matched) return fallback("no-literal-match");
	// Never drop a lower-ranked, older or equally dated match to fit a response.
	if (chars > maxChars) return fallback("matching-sections-exceed-budget");
	return { mode: "selected-sections" as const, matchedSections: matched, totalSections: headings.length, passages };
}

function literalMatchers(terms: string[]) {
	return terms.map((q) => {
		const escaped = q.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
		const left = /^[\p{L}\p{N}_]/u.test(q) ? "(?<![\\p{L}\\p{N}_])" : "";
		const right = /[\p{L}\p{N}_]$/u.test(q) ? "(?![\\p{L}\\p{N}_])" : "";
		return new RegExp(`${left}${escaped}${right}`, "u");
	});
}

const MONTHS = [
	"January", "February", "March", "April", "May", "June",
	"July", "August", "September", "October", "November", "December",
];

export function decisionDate(line: string) {
	const heading = line.trim().replace(/^#{1,6}\s+/, "").trim();
	const match = heading.match(
		/^(January|February|March|April|May|June|July|August|September|October|November|December) (\d{1,2}), (20\d{2})(?:\.|:|,|\s[-–—|])\s*\S/i,
	);
	const iso = heading.match(/^(20\d{2})-(\d{2})-(\d{2})(?:\.|:|,|\s[-–—|])\s*\S/);
	if (!match && !iso) return undefined;
	const month = match ? MONTHS.findIndex((n) => n.toLowerCase() === match[1]!.toLowerCase()) : Number(iso![2]) - 1;
	const day = Number(match ? match[2] : iso![3]);
	const year = Number(match ? match[3] : iso![1]);
	const date = new Date(Date.UTC(year, month, day));
	if (date.getUTCMonth() !== month || date.getUTCDate() !== day) return undefined;
	return date.toISOString().slice(0, 10);
}

// Fold typography for comparison only. Offsets and passages always refer to the original export.
const fold = (s: string) => s.normalize("NFC").replace(/[‘’]/g, "'").replace(/[‐‑–—]/g, "-").replace(/\s+/g, " ").trim().toLowerCase();

export function decisionEvidence(text: string, queries: string[], start: number, budget: number) {
	const { headings, dated, mixed, openFence, joined } = frames(text, true);
	if (!dated || mixed || openFence || joined.length > 32) return { reason: "unverified-framing" } as const;
	const terms = Array.from(new Set(queries.map(fold)));
	const matchers = literalMatchers(terms);
	const prefix = text.slice(0, headings[0]!.index!);
	if (prefix.length > budget / 2) return { reason: "large-preamble" } as const;
	const entries = [];
	for (const [i, m] of headings.entries()) {
		const date = decisionDate(m[0]);
		if (!date) return { reason: "invalid-date" } as const;
		const from = m.index!;
		const end = headings[i + 1]?.index ?? text.length;
		const value = fold(text.slice(from, end));
		const direct = matchers.some((r) => r.test(value));
		const title = fold(m[0].trim().replace(DATED, "")).replace(/[.:]+$/, "");
		entries.push({ date, from, end, value, title, direct });
	}
	// Include both directions of explicit, named replacement chains even when a topic was renamed.
	// No implicit "latest wins" for unrelated decisions or ties. A match is evidence, not a ruling.
	const selected = new Set(entries.filter(e => e.direct));
	const references = entries.filter(e => /\b(?:replac\w*|supersed\w*|amend\w*|revok\w*|rescind\w*|clarif\w*|overrid\w*)\b/.test(e.value));
	const titles = entries.filter(e => e.title.length >= 8);
	for (const e of selected) {
		if (selected.size === entries.length) break;
		if (e.title.length >= 8) for (const r of references) {
			if (r.date >= e.date && !selected.has(r) && r.value.includes(e.title)) selected.add(r);
		}
		if (references.includes(e)) for (const r of titles) {
			if (r.date <= e.date && !selected.has(r) && e.value.includes(r.title)) selected.add(r);
		}
	}
	// The interrupted word can resume after a second ordinary heading. Include
	// one adjacent frame for inspection, without promoting either into a match.
	const boundaryWarnings = joined.map(offset => {
		const following = headings.findIndex(m => m.index! > offset);
		const i = following === -1 ? headings.length : following;
		return { offset, start: headings[i - 1]?.index ?? 0, end: headings[i + 1]?.index ?? text.length };
	});
	const ordered = [...selected].sort((a, b) => b.date.localeCompare(a.date) || a.from - b.from);
	if (start && start >= ordered.length) return { reason: "invalid-position" } as const;
	const passages = [];
	let used = prefix.length;
	for (const e of ordered.slice(start)) {
		// Each page retains indivisible entries. Never clip a qualification or fill up with unrelated text.
		if (used + e.end - e.from > budget || passages.length >= 40) break;
		passages.push({ start: e.from, end: e.end, date: e.date, match: e.direct ? "literal" : "linked", text: text.slice(e.from, e.end) });
		used += e.end - e.from;
	}
	const next = start + passages.length;
	if (ordered.length && !passages.length) return { reason: "entry-over-budget", requiredChars: prefix.length + ordered[start]!.end - ordered[start]!.from } as const;
	return {
		...(boundaryWarnings.length ? {
			boundaryWarnings,
			boundaryNotice: "A date appears inside a word. Source ranges may contain interleaved decisions or split terms. Scanned counts line-start frames. Inspect relevant ranges with read using offset=start, max_chars=end-start, expect_version and expect_content. Do not infer absence or effective authority from those frames.",
		} : {}),
		coverage: ordered.length === 0 ? "no-literal-match" : "decision-evidence",
		verifiedSource: true, dependenciesComplete: false, scanned: entries.length,
		totalMatches: ordered.length, start, nextMatch: next < ordered.length ? next : null,
		newestMatchingDate: ordered[0]?.date ?? null,
		sameDayCount: ordered.filter(e => e.date === ordered[0]?.date).length,
		preamble: prefix, passages,
		notice: ordered.length
			? "Follow nextMatch to null. Compare all applicable entries, including ties, explicit replacements, the live Rulebook and referenced sources. Use aliases for renamed topics. Unresolved conflicts require more evidence."
			: "No literal match in the current log. Check aliases, the Rulebook and its archive pointers. Do not infer absence or current authority.",
	};
}
