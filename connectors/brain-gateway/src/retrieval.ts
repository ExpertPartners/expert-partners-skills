// Deterministic source selection, not an authority resolver. No summaries, ranking or stored index.
export type Passage = { start: number; end: number; heading: string; text: string };

const DATED = /^(?:#{1,6}\s+)?(?:(?:January|February|March|April|May|June|July|August|September|October|November|December) \d{1,2}, 20\d{2}|20\d{2}-\d{2}-\d{2})(?:[.,:]|\s[-–])\s*\S/i;

/**
 * Keep whole dated entries, or whole outermost Markdown sections. An unstructured source is
 * indivisible: guessing paragraph boundaries could separate a rule from its qualifications.
 * Always retain the preamble. All literal matches across the entire source are included.
 */
export function selectPassages(text: string, queries: string[], maxChars: number) {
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
	const dated = lines.filter((m) => DATED.test(m[0].trim()));
	const markdown = lines.filter((m) => /^#{1,6}\s+\S/.test(m[0]));
	const level = markdown.reduce((min, m) => Math.min(min, m[0].match(/^#+/)![0].length), 7);
	// Dated and Markdown framing are not mixed. The outermost Markdown heading must be retained.
	const headings = dated.length ? dated : markdown.filter((m) => m[0].startsWith(`${"#".repeat(level)} `));
	const fallback = (reason: string) => ({ mode: "full-read-fallback" as const, reason });
	if (dated.length && markdown.some((m) => !DATED.test(m[0].trim()))) return fallback("mixed-section-framing");
	if (headings.length < 2) return fallback("unstructured-source");
	const terms = [...new Set(queries.map((q) => q.trim().toLowerCase()))];
	if (!terms.length || terms.some((q) => q.length < 2)) return fallback("invalid-query");
	const matchers = terms.map((q) => {
		const escaped = q.replace(/[.*+?^${}()|[\]\\]/g, "\\$&");
		const left = /^[\p{L}\p{N}_]/u.test(q) ? "(?<![\\p{L}\\p{N}_])" : "";
		const right = /[\p{L}\p{N}_]$/u.test(q) ? "(?![\\p{L}\\p{N}_])" : "";
		return new RegExp(`${left}${escaped}${right}`, "u");
	});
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
