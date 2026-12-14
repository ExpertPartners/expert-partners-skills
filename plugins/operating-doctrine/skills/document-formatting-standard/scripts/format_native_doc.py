#!/usr/bin/env python3
"""Format an exact existing simple native Doc through its existing Google adapter."""

import argparse
import base64
import copy
import hashlib
import importlib.util
import io
import json
import math
from pathlib import Path
import re
import shlex
import sys
import time
import unicodedata
import urllib.error
import urllib.parse
import urllib.request

MARKER = "NATIVE_DOC_VERIFIED "
PLAN_MARKER = "NATIVE_DOC_PLAN "
CANDIDATE_MARKER = "NATIVE_DOC_CANDIDATE "
# A verify-only receipt is a readback check, never a save receipt the hook can accept.
SCOPE_CHECK_MARKER = "NATIVE_DOC_SCOPE_CHECKED "
NATIVE_READ = "mcp__Google_Docs__read_doc"
NATIVE_WRITE = "mcp__Google_Docs__update_doc"
NATIVE_META = "mcp__Google_Drive__get_file_metadata"
NATIVE_PDF = "mcp__Google_Drive__download_file_content"
# Docs batchUpdate has payload and execution-time limits, and the existing adapter
# times out after 60 seconds, so large documents are written in bounded chunks.
MAX_BATCH_REQUESTS = 400
MAX_BATCH_BYTES = 1_000_000
RETRY_STATUSES = (429, 500, 502, 503, 504)
RETRY_DELAYS = (2, 5, 15, 30)
REVISION_ATTEMPTS = 3
REVISION_DELAYS = (2, 5)
# Rendered numbered-list glyphs: counters in decimal, letters or roman numerals with
# their punctuation, for example "1.", "1.2.", "a)", "(iv)". Bullet symbols are not text.
GLYPH = re.compile(r"[0-9A-Za-z.()\-]")
MAX_GLYPH = 12
SPILL_ROOT = Path("/tmp/claude-tool-results")
# Hosts keep only part of a long shell record, so a plan larger than this travels in a
# digest-pinned sidecar and the journal keeps a short record that cannot be cut.
PLAN_RECORD_LIMIT = 8000
# Fixed like SPILL_ROOT: plan, CLI verify and the save hook may see different TMPDIRs.
PLAN_SIDECAR_ROOT = Path("/tmp/native-doc-plans")
# json.dumps writes this exact separator before the plan's trailing mutation.
PLAN_MUTATION_SPLIT = ', "mutation": {'
RELEASE_FOLDER = re.compile(r"[0-9a-f]{12}|\d+\.\d+\.\d+")
# Claude's synced plugin directory keeps each plugin copy beside the others and suffixes a
# newer copy, for example operating-doctrine~g2, instead of using version folders.
SYNCED_COPY = re.compile(r"operating-doctrine(?:~g\d+)?")


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True).encode()).hexdigest()


def require(condition, message):
    if not condition:
        raise ValueError(message)


def policy(text):
    section = re.search(r"Document formatting\.(.+?)(?:\r?\n|$)", text)
    require(section, "Live Rulebook Document formatting section missing")
    section = section[1]
    sizes = re.search(
        r"Title (\d+), Heading 1 (\d+), Heading 2 (\d+),(?: Heading 3 (\d+),)? (?:and )?body (\d+)",
        section,
    )
    line = re.search(r"Line spacing is (\d+(?:\.\d+)?)", section)
    body = re.search(r"(\d+) points after each body paragraph", section)
    heading = re.search(r"headings take (\d+) points above and (\d+) points below", section)
    bullet = re.search(
        r"items take (\d+) points after, and the last item in a list takes (\d+)", section
    )
    blue = re.search(r"Brand Blue (#[A-Fa-f0-9]{6})", section)
    require(
        all([sizes, line, body, heading, bullet, blue]) and "Poppins throughout" in section,
        "Live formatting policy is unsupported; update the parser, never guess values",
    )
    named = dict(
        zip(["TITLE", "HEADING_1", "HEADING_2", "HEADING_3", "NORMAL_TEXT"], sizes.groups())
    )
    # Heading 3 is optional in the Rulebook; without a stated size its paragraphs refuse.
    require(
        named["HEADING_3"] is not None or "Heading 3" not in section,
        "Live formatting policy names Heading 3 without a parseable size; never guess values",
    )
    return {
        "sizes": {k: int(v) for k, v in named.items() if v is not None},
        "line": float(line[1]) * 100,
        "body": int(body[1]),
        "above": int(heading[1]),
        "below": int(heading[2]),
        "bullet": int(bullet[1]),
        "last_bullet": int(bullet[2]),
        "blue": blue[1],
    }


def body_of(doc):
    tabs = doc.get("tabs", [])
    require(
        not tabs or (len(tabs) == 1 and not tabs[0].get("childTabs")),
        "Multi-tab documents need their owning layout procedure",
    )
    return doc.get("body") or tabs[0]["documentTab"]["body"]


def walk(content, in_table=False):
    """Yield (paragraph, in_table) in document order, descending into table cells."""
    for x in content:
        if "paragraph" in x:
            yield x, in_table
        elif "table" in x:
            for row in x["table"].get("tableRows", []):
                for cell in row.get("tableCells", []):
                    yield from walk(cell.get("content", []), True)
        else:
            require(
                "sectionBreak" in x,
                "Tables of contents and other special elements need their owning layout procedure",
            )


def table_starts(doc):
    return {p["startIndex"] for p, inside in walk(body_of(doc)["content"]) if inside}


def table_layout(doc):
    """Map each table paragraph start to its top-level table and whether its row is a pinned header."""
    layout = {}
    tables = (x for x in body_of(doc)["content"] if "table" in x)
    for number, item in enumerate(tables):
        for row in item["table"].get("tableRows", []):
            header = bool(row.get("tableRowStyle", {}).get("tableHeader"))
            for cell in row.get("tableCells", []):
                for p, _ in walk(cell.get("content", []), True):
                    layout[p["startIndex"]] = (number, header)
    return layout


HEADING_LEVEL = {"TITLE": 0, "HEADING_1": 1, "HEADING_2": 2, "HEADING_3": 3}


def section_scope(doc, prefixes):
    """Start indexes of the paragraphs inside each heading section whose text starts with a prefix.

    A section runs from its heading to the next heading at the same or a higher level.
    """
    require(
        prefixes and all(isinstance(p, str) and p.strip() for p in prefixes),
        "Scoped formatting needs a nonempty section heading prefix",
    )
    items = [p for p, _ in walk(body_of(doc)["content"])]
    inside = table_starts(doc)
    scope, matched, level = set(), set(), None
    for item in items:
        named = item["paragraph"].get("paragraphStyle", {}).get("namedStyleType", "NORMAL_TEXT")
        rank = HEADING_LEVEL.get(named)
        text = text_of(item).strip()
        if rank is not None and text and item["startIndex"] not in inside:
            hit = next((p for p in prefixes if text.startswith(p.strip())), None)
            if hit and rank > 0 and (level is None or rank <= level):
                matched.add(hit)
                level = rank
            elif hit and rank > 0:
                # A deeper matching heading stays inside the section already open.
                matched.add(hit)
            elif level is not None and rank <= level:
                level = None
        if level is not None:
            scope.add(item["startIndex"])
    missing = [p for p in prefixes if p not in matched]
    require(not missing, f"No heading section starts with: {missing}")
    return scope


def exact_paragraph_scope(doc, selector, check_revision=True):
    """Select one literal NORMAL_TEXT paragraph from this run's fresh native read."""
    require(
        isinstance(selector, dict)
        and set(selector) == {"documentId", "revisionId", "startIndex", "endIndex", "text"}
        and isinstance(selector["text"], str)
        and selector["text"].strip()
        and all(type(selector[k]) is int for k in ("startIndex", "endIndex"))
        and selector["endIndex"] - selector["startIndex"] == utf16(selector["text"]),
        "Exact paragraph needs documentId, revisionId, integer range and literal text",
    )
    require(selector["documentId"] == doc.get("documentId"), "Exact paragraph identity mismatch")
    require(
        isinstance(selector["revisionId"], str)
        and selector["revisionId"]
        and (not check_revision or selector["revisionId"] == doc.get("revisionId")),
        "Exact paragraph revision is stale",
    )
    matches = [
        p
        for p, inside in walk(body_of(doc)["content"])
        if not inside
        and p["startIndex"] == selector["startIndex"]
        and p["endIndex"] == selector["endIndex"]
        and text_of(p) == selector["text"]
        and p["paragraph"].get("paragraphStyle", {}).get("namedStyleType", "NORMAL_TEXT")
        == "NORMAL_TEXT"
    ]
    require(len(matches) == 1, "Exact paragraph text or range mismatch")
    require(not matches[0]["paragraph"].get("bullet"), "Exact paragraph cannot select a list item")
    return {selector["startIndex"]}


def outside_content(doc, scope):
    """Stable bytes outside the selected paragraphs, excluding the changing revision token."""

    def mask(content):
        return [
            {"selectedParagraph": x["startIndex"]}
            if "paragraph" in x and x["startIndex"] in scope
            else dict(
                x,
                table=dict(
                    x["table"],
                    tableRows=[
                        dict(
                            row,
                            tableCells=[
                                dict(cell, content=mask(cell.get("content", [])))
                                for cell in row.get("tableCells", [])
                            ],
                        )
                        for row in x["table"].get("tableRows", [])
                    ],
                ),
            )
            if "table" in x
            else x
            for x in content
        ]

    snapshot = copy.deepcopy(doc)
    snapshot.pop("revisionId", None)
    body = body_of(snapshot)
    scoped_lists = {
        p["paragraph"]["bullet"]["listId"]
        for p, _ in walk(body["content"])
        if p["startIndex"] in scope and p["paragraph"].get("bullet")
    }
    body["content"] = mask(body["content"])
    tab = (snapshot.get("tabs") or [{}])[0].get("documentTab", {})
    # A scoped list item's glyph takes its newline's text style, which Docs stores on the
    # shared list level, as in list_structure.
    for lists in (snapshot.get("lists") or {}, tab.get("lists") or {}):
        for list_id in scoped_lists & lists.keys():
            for level in lists[list_id].get("listProperties", {}).get("nestingLevels", []):
                level.pop("textStyle", None)
    return json.dumps(snapshot, sort_keys=True, ensure_ascii=False).encode()


def paragraphs(doc):
    result = [p for p, _ in walk(body_of(doc)["content"])]
    require(
        all("textRun" in e for x in result for e in x["paragraph"].get("elements", [])),
        "Non-text elements need their owning layout procedure",
    )
    return result


def list_structure(doc, drop_first=False):
    """List membership, nesting and level definitions that carry numbering and hierarchy."""
    items = [p for p in paragraphs(doc) if text_of(p).strip()]
    if drop_first:
        items = items[1:]
    membership = [
        (p["paragraph"]["bullet"]["listId"], p["paragraph"]["bullet"].get("nestingLevel", 0))
        if p["paragraph"].get("bullet")
        else None
        for p in items
    ]
    tab = (doc.get("tabs") or [{}])[0].get("documentTab", {})
    lists = doc.get("lists") or tab.get("lists") or {}
    # The formatter restyles glyph text, so level text styles are excluded here.
    levels = {
        list_id: [
            {k: v for k, v in level.items() if k != "textStyle"}
            for level in value.get("listProperties", {}).get("nestingLevels", [])
        ]
        for list_id, value in lists.items()
        if any(m and m[0] == list_id for m in membership)
    }
    return {"membership": membership, "levels": levels}


def text_of(element):
    return "".join(
        x.get("textRun", {}).get("content", "") for x in element["paragraph"].get("elements", [])
    )


def utf16(text):
    return len(text.encode("utf-16-le")) // 2


def source_projection_integrity(text):
    """Validate framing without reproducing the owning consumer's schema."""
    proof = []
    for name, version, many in [
        ("TODAY FAILURE TRACKER", 1, False),
        ("TODAY CHANGE LOG", 1, False),
        ("TODAY HEALTH RECEIPT", 1, False),
        ("HANDOFF REGISTER", 2, False),
        ("HANDOFF INSTANCE", 2, True),
    ]:
        candidates = list(re.finditer(r"^" + re.escape(name) + r" (?:BEGIN|END)[^\n]*", text, re.M))
        if not candidates:
            continue
        begin = name + " BEGIN v" + str(version)
        end = name + " END"
        require(
            all(m[0].strip(" \t\r") in (begin, end) for m in candidates),
            "Malformed source projection delimiter: " + name,
        )
        require(
            len(candidates) % 2 == 0 and (many or len(candidates) == 2),
            "Missing or duplicate source projection boundary: " + name,
        )
        payloads = []
        for left, right in zip(candidates[::2], candidates[1::2]):
            require(
                left[0].strip(" \t\r") == begin and right[0].strip(" \t\r") == end,
                "Unbalanced source projection boundaries: " + name,
            )

            def reject_constant(value):
                raise ValueError("Non-JSON constant in source projection: " + value)

            payload = text[left.end() : right.start()]
            if name.startswith("TODAY "):
                json.loads(payload, parse_constant=reject_constant)
            # Existing Handoff registers are pipe rows and instances are
            # key=value lines. Preserve their grammar, not a second schema.
            payloads.append(hashlib.sha256(payload.encode()).hexdigest())
        proof.append({"name": name, "payload_sha256": payloads})
    return proof


def links_of(doc, drop_first=False):
    # Positions are relative to retained nonempty paragraphs, never run boundaries.
    items = [p for p in paragraphs(doc) if text_of(p).strip()]
    if drop_first:
        items = items[1:]
    result = []
    for index, p in enumerate(items):
        offset = 0
        for run in p["paragraph"].get("elements", []):
            text = run["textRun"]["content"]
            link = run["textRun"].get("textStyle", {}).get("link")
            if link:
                result.extend(
                    (index, offset + j, char, json.dumps(link, sort_keys=True))
                    for j, char in enumerate(text)
                )
            offset += len(text)
    return result


def supported_layout(doc):
    paragraphs(doc)
    containers = [doc] + [t.get("documentTab", {}) for t in doc.get("tabs", [])]
    require(
        not any(
            c.get(k)
            for c in containers
            for k in ("headers", "footers", "footnotes", "inlineObjects", "positionedObjects")
        ),
        "Headers, footers and objects need their owning layout procedure",
    )
    style = doc.get("documentStyle") or next(
        (c["documentStyle"] for c in containers if c.get("documentStyle")), {}
    )
    size = style.get("pageSize", {})
    width, height = size.get("width", {}), size.get("height", {})
    # Letter and A4, in portrait or landscape orientation.
    known = [(612, 792), (595.276, 841.89)]
    require(
        width.get("unit") == height.get("unit") == "PT"
        and any(
            abs(width.get("magnitude", 0) - w) < 1 and abs(height.get("magnitude", 0) - h) < 1
            for w, h in known + [(h, w) for w, h in known]
        ),
        "Unknown or special page layout needs its owning procedure",
    )
    require(
        not any(
            style.get(k)
            for k in (
                "defaultHeaderId",
                "defaultFooterId",
                "firstPageHeaderId",
                "firstPageFooterId",
                "evenPageHeaderId",
                "evenPageFooterId",
            )
        ),
        "Header or footer layout needs its owning procedure",
    )
    for p in paragraphs(doc):
        require(
            not p["paragraph"].get("positionedObjectIds"),
            "Positioned objects need their owning layout procedure",
        )
    body = doc.get("body") or doc.get("tabs", [{}])[0].get("documentTab", {}).get("body", {})
    for element in body.get("content", []):
        columns = (
            element.get("sectionBreak", {}).get("sectionStyle", {}).get("columnProperties", [])
        )
        require(len(columns) <= 1, "Multi-column layout needs its owning procedure")


def read_native(api, document_id):
    doc = api.json(
        "https://docs.googleapis.com/v1/documents/" + document_id + "?includeTabsContent=true"
    )
    require(doc.get("documentId") == document_id, "Native Doc identity mismatch")
    supported_layout(doc)
    return doc


def title_subject(name):
    subject = re.sub(r"^(?:\[[^\]]+\])+\s*", "", name)
    require(subject.strip(), "Document subject missing")
    return subject


def preparation(doc, name):
    items = paragraphs(doc)
    require(
        not any(
            not text_of(p).strip()
            and any(
                e.get("textRun", {}).get("textStyle", {}).get("link")
                for e in p["paragraph"].get("elements", [])
            )
            for p in items
        ),
        "Linked spacer paragraphs must be preserved by their owning procedure",
    )
    nonempty = [x for x in items if text_of(x).strip()]
    require(nonempty, "Empty document has no saved content to verify")
    title = title_subject(name)
    requests = []
    # Delete top-level spacer paragraphs backwards, never the mandatory final newline.
    # Cells keep their required paragraph, and the Docs API refuses deleting the
    # newline that borders a table, so paragraphs next to a table stay.
    top = body_of(doc)["content"]
    keep = set()
    for i, element in enumerate(top):
        if "table" in element:
            for j in (i - 1, i + 1):
                if 0 <= j < len(top) and "paragraph" in top[j]:
                    keep.add(top[j]["startIndex"])
    last = max(x["startIndex"] for x in top if "paragraph" in x)
    for item in reversed([x for x in top if "paragraph" in x]):
        if item["startIndex"] == last or item["startIndex"] in keep:
            continue
        if not text_of(item).strip():
            requests.append(
                {
                    "deleteContentRange": {
                        "range": {"startIndex": item["startIndex"], "endIndex": item["endIndex"]}
                    }
                }
            )
    inside = table_starts(doc)
    has_title = (
        nonempty[0]["startIndex"] not in inside
        and nonempty[0]["paragraph"].get("paragraphStyle", {}).get("namedStyleType") == "TITLE"
    )
    if nonempty[0]["startIndex"] in inside or (
        not has_title and text_of(nonempty[0]).strip() != title
    ):
        requests.append({"insertText": {"location": {"index": 1}, "text": title + "\n"}})
        requests.append(
            {
                "updateTextStyle": {
                    "range": {"startIndex": 1, "endIndex": 1 + utf16(title + "\n")},
                    "textStyle": {},
                    "fields": "link",
                }
            }
        )
    return requests


def style_requests(doc, spec, name, scope=None, exact_paragraph=None):
    items = [x for x in paragraphs(doc) if text_of(x).strip()]
    require(
        not items or items[0]["startIndex"] not in table_starts(doc),
        "The document title must precede any table",
    )
    inside = table_starts(doc)
    require(
        not any(
            x["paragraph"].get("bullet")
            and x["startIndex"] in inside
            and (scope is None or x["startIndex"] in scope)
            for x in items
        ),
        "List items inside table cells need their owning layout procedure",
    )
    if exact_paragraph is not None:
        require(
            scope == exact_paragraph_scope(doc, exact_paragraph, check_revision=False),
            "Exact paragraph scope mismatch",
        )
    elif scope is not None:
        # Only the whole-document run may create or promote the title, so a section scope
        # must leave the document's first line alone. A historical document whose first line
        # was never styled TITLE keeps it as it is; the scoped run neither needs nor fixes it.
        require(
            items and items[0]["startIndex"] not in scope,
            "Scoped formatting must leave the document's first line outside the named sections",
        )
    result = []
    for index, item in enumerate(items):
        if scope is not None and item["startIndex"] not in scope:
            continue
        p = item["paragraph"]
        actual_named = p.get("paragraphStyle", {}).get("namedStyleType", "NORMAL_TEXT")
        require(
            actual_named in spec["sizes"],
            f"Unsupported named heading or special layout: {actual_named} has no live Rulebook size",
        )
        named = "TITLE" if index == 0 and scope is None else actual_named
        require(named in spec["sizes"], "Unsupported named heading or special layout")
        span = {"startIndex": item["startIndex"], "endIndex": item["endIndex"] - 1}
        # A generated list glyph takes the text style of its paragraph's newline.
        text_span = dict(span, endIndex=item["endIndex"]) if "bullet" in p else span
        heading = named != "NORMAL_TEXT"
        after = spec["below"] if heading else spec["body"]
        if "bullet" in p:
            after = (
                spec["bullet"]
                if index + 1 < len(items) and "bullet" in items[index + 1]["paragraph"]
                else spec["last_bullet"]
            )
        ps = {
            "namedStyleType": named,
            "lineSpacing": spec["line"],
            "spaceAbove": {"magnitude": spec["above"] if heading else 0, "unit": "PT"},
            "spaceBelow": {"magnitude": after, "unit": "PT"},
        }
        color = (
            spec["blue"] if named == "HEADING_2" and name.startswith(("[HQ", "[EP")) else "#000000"
        )
        rgb = {
            k: int(color[1 + j * 2 : 3 + j * 2], 16) / 255
            for j, k in enumerate(["red", "green", "blue"])
        }
        ts = {
            "weightedFontFamily": {"fontFamily": "Poppins"},
            "fontSize": {"magnitude": spec["sizes"][named], "unit": "PT"},
            "bold": False,
            "italic": False,
            "foregroundColor": {"color": {"rgbColor": rgb}},
        }
        result.extend(
            [
                {
                    "updateParagraphStyle": {
                        "range": span,
                        "paragraphStyle": ps,
                        "fields": ",".join(ps),
                    }
                },
                {"updateTextStyle": {"range": text_span, "textStyle": ts, "fields": ",".join(ts)}},
            ]
        )
    return result


def verify_native(doc, spec, name, scope=None, exact_paragraph=None):
    by_start = {x["startIndex"]: x for x in paragraphs(doc)}
    styles = doc.get("namedStyles", {}).get("styles", [])
    if not styles and doc.get("tabs"):
        styles = doc["tabs"][0].get("documentTab", {}).get("namedStyles", {}).get("styles", [])
    for request in style_requests(doc, spec, name, scope, exact_paragraph):
        if "updateParagraphStyle" not in request:
            continue
        expected = request["updateParagraphStyle"]
        item = by_start[expected["range"]["startIndex"]]
        actual = item["paragraph"].get("paragraphStyle", {})
        for key, value in expected["paragraphStyle"].items():
            got = actual.get(key)
            if key in ("spaceAbove", "spaceBelow"):
                # Google elides zero scalar magnitudes, not the unit or positive values.
                got = {
                    "unit": (got or {}).get("unit", "PT"),
                    "magnitude": (got or {}).get("magnitude", 0),
                }
            require(got == value, "Native paragraph style or spacing mismatch")
        named = item["paragraph"].get("paragraphStyle", {}).get("namedStyleType", "NORMAL_TEXT")
        base = {}
        for kind in ["NORMAL_TEXT", named]:
            base.update(
                next(
                    (x.get("textStyle", {}) for x in styles if x.get("namedStyleType") == kind), {}
                )
            )
        color = (
            spec["blue"] if named == "HEADING_2" and name.startswith(("[HQ", "[EP")) else "#000000"
        )
        wanted = [int(color[i : i + 2], 16) / 255 for i in (1, 3, 5)]
        for run in item["paragraph"].get("elements", []):
            if not run.get("textRun", {}).get("content", "").strip():
                continue
            effective = {**base, **run["textRun"].get("textStyle", {})}
            optional = effective.get("foregroundColor", {"color": {"rgbColor": {}}})
            rgb = optional.get("color", {}).get("rgbColor")
            require(
                isinstance(rgb, dict)
                and all(
                    abs(rgb.get(k, 0) - v) < 0.000001
                    for k, v in zip(("red", "green", "blue"), wanted)
                ),
                "Native effective text color mismatch",
            )


def symbol(char):
    """Emoji and pictographs render from fallback fonts, often as one private-use glyph."""
    return ord(char) >= 0x2000 and (
        unicodedata.category(char) in ("So", "Sk", "Cf", "Co", "Cn", "Mn")
        or 0xFE00 <= ord(char) <= 0xFE0F
    )


def verify_pdf(pdf, doc, spec, scope=None):
    # Export is the independent effective-size evidence when native defaults are omitted.
    from pypdf import PdfReader

    actual = []
    pages = PdfReader(io.BytesIO(pdf)).pages
    for page in pages:

        def visit(text, cm, tm, font, size):
            # Font size is in text space. Docs exports 4/3-sized glyphs under a 0.75 CTM.
            # Transform the text-space vertical vector into page points before comparing.
            scale = math.hypot(tm[2] * cm[0] + tm[3] * cm[2], tm[2] * cm[1] + tm[3] * cm[3])
            effective = size * scale * float(page.get("/UserUnit", 1))
            for char in text:
                if not char.isspace() and not symbol(char):
                    actual.append((char, str((font or {}).get("/BaseFont", "")), effective))

        page.extract_text(visitor_text=visit)
    # Ordered segments: running text must match exactly; a table's cells may be
    # extracted line by line across columns, so each table matches as a multiset.
    # A list paragraph may be preceded by its generated glyph, such as "1." or "a)".
    # Pinned header rows (tableHeader) repeat on every page a table continues onto, so a
    # table may render its header text more than once.
    segments = []
    layout = table_layout(doc)
    for index, item in enumerate(x for x in paragraphs(doc) if text_of(x).strip()):
        named = item["paragraph"].get("paragraphStyle", {}).get("namedStyleType", "NORMAL_TEXT")
        # Outside a formatting scope, text must still match but its style is not checked.
        checked = scope is None or item["startIndex"] in scope
        require(
            not checked
            or ((scope is not None or index != 0 or named == "TITLE") and named in spec["sizes"]),
            "Native TITLE or named paragraph style missing",
        )
        size = spec["sizes"][named] if checked else None
        table, header = layout.get(item["startIndex"], (None, False))
        kind = "text" if table is None else ("table", table)
        if not segments or segments[-1][0] != kind:
            segments.append((kind, []))
        segments[-1][1].append(
            (
                [(c, size) for c in text_of(item) if not c.isspace() and not symbol(c)],
                (size or 0) if item["paragraph"].get("bullet") else None,
                header,
            )
        )
    expected = sum(len(chars) for _, items in segments for chars, _, _ in items)
    require(expected, "No rendered text verified")
    glyphs = 0
    position = 0
    for kind, items in segments:
        if kind == "text":
            pairs = []
            for chars, glyph_size, _ in items:
                skip = 0
                if glyph_size is not None:
                    skip = next(
                        (
                            k
                            for k in range(MAX_GLYPH + 1)
                            if all(
                                GLYPH.fullmatch(c) for c, _, _ in actual[position : position + k]
                            )
                            and len(actual) >= position + k + len(chars)
                            and all(r[0] == w for r, (w, _) in zip(actual[position + k :], chars))
                        ),
                        0,
                    )
                    pairs.extend(
                        zip(actual[position : position + skip], [(None, glyph_size)] * skip)
                    )
                    glyphs += skip
                    position += skip
                rendered = actual[position : position + len(chars)]
                require(
                    len(rendered) == len(chars),
                    f"Native PDF text length differs from the saved document ({len(actual)} "
                    f"rendered, {expected} saved characters, {glyphs} list glyph characters)",
                )
                for offset, ((char, _, _), (want, _)) in enumerate(zip(rendered, chars)):
                    require(
                        char == want,
                        f"Native PDF text does not match the saved document at character "
                        f"{position + offset}",
                    )
                pairs.extend(zip(rendered, chars))
                position += len(chars)
        else:
            body = [pair for chars, _, _ in items for pair in chars]
            header = [pair for chars, _, pinned in items if pinned for pair in chars]
            repeats = range(len(pages) if header else 1)
            chars = next(
                (
                    candidate
                    for candidate in (body + header * k for k in repeats)
                    if sorted(c for c, _, _ in actual[position : position + len(candidate)])
                    == sorted(c for c, _ in candidate)
                ),
                None,
            )
            require(
                chars is not None,
                f"Native PDF table text does not match the saved table at character {position}",
            )
            rendered = actual[position : position + len(chars)]
            pairs = zip(
                sorted(rendered, key=lambda x: (x[0], x[2])),
                sorted(chars, key=lambda x: (x[0], x[1] or 0)),
            )
            position += len(chars)
        for (char, font, size), (_, want) in pairs:
            if not want:
                continue
            require(
                ("Poppins" in font or ord(char) >= 0x2000)
                and not re.search("bold|italic|oblique", font, re.I)
                and abs(size - want) < 0.005,
                f"Native PDF effective font or size mismatch for {char!r} ({font or 'unnamed'} "
                f"{size:.2f}pt, expected Poppins {want}pt)",
            )
    require(
        position == len(actual),
        f"Native PDF text length differs from the saved document ({len(actual)} rendered, "
        f"{expected} saved characters, {glyphs} list glyph characters)",
    )


class GoogleError(ValueError):
    pass


class RevisionMismatch(ValueError):
    """Another writer moved the document before the first chunk applied, so nothing landed."""


def is_revision_mismatch(error):
    message = str(error)
    return "HTTP 400" in message and "does not match the latest revision" in message


def google_failure(what, status, raw):
    detail = ""
    try:
        error = json.loads(raw).get("error", {})
        detail = error.get("message", "") if isinstance(error, dict) else str(error)
    except (ValueError, AttributeError):
        detail = (raw or "")[:300]
    return GoogleError(f"{what} failed with HTTP {status}: {detail or 'no error detail'}")


class Google:
    def __init__(self, adapter, subject):
        path = Path(adapter).expanduser().resolve(strict=True)
        module = importlib.util.spec_from_file_location("existing_google_adapter", path)
        self.adapter = importlib.util.module_from_spec(module)
        module.loader.exec_module(self.adapter)
        self.subject = subject
        self.sleep = time.sleep

    def fetch(self, url, scope, timeout=300):
        """Untruncated read with the adapter's own delegated token.

        The adapter's tool response is capped for chat use, which truncates the
        Docs JSON of large documents, so complete reads mint a token instead.
        """
        for attempt in range(len(RETRY_DELAYS) + 1):
            token = self.adapter.mint_token(self.subject, self.adapter.SCOPES[scope])
            request = urllib.request.Request(url, headers={"Authorization": "Bearer " + token})
            try:
                with urllib.request.urlopen(request, timeout=timeout) as response:
                    return response.read()
            except urllib.error.HTTPError as error:
                status, raw = error.code, error.read().decode("utf-8", "replace")
            except (urllib.error.URLError, TimeoutError, ConnectionError) as error:
                status, raw = "network", str(error)
            if attempt == len(RETRY_DELAYS) or status not in RETRY_STATUSES + ("network",):
                raise google_failure("Google read " + url.split("?")[0], status, raw)
            self.sleep(RETRY_DELAYS[attempt])

    def request(self, url, method="GET", body=None):
        if method == "GET":
            parsed = urllib.parse.urlsplit(url)
            require(
                parsed.scheme == "https"
                and parsed.hostname in ("docs.googleapis.com", "www.googleapis.com"),
                "Formatter reads only Google Docs and Drive APIs",
            )
            scope = "docs" if parsed.hostname == "docs.googleapis.com" else "drive"
            return self.fetch(url, scope).decode("utf-8", "replace")
        # Writes keep the existing adapter route and its edit guard.
        for attempt in range(len(RETRY_DELAYS) + 1):
            result = self.adapter.google_api(
                {
                    "url": url,
                    "method": method,
                    "body": body,
                    "subject": self.subject,
                    "scopes": ["docs", "drive"],
                }
            )
            if result.get("error"):
                raise GoogleError("Existing Google route refused the write: " + result["error"])
            status = result.get("status")
            if status == 200:
                require(
                    not result.get("truncated"),
                    "Google write response exceeded the adapter limit; reduce MAX_BATCH_REQUESTS",
                )
                return result["response"]
            if attempt == len(RETRY_DELAYS) or status not in RETRY_STATUSES:
                raise google_failure(
                    "Google write " + url.split("?")[0], status, result.get("response")
                )
            self.sleep(RETRY_DELAYS[attempt])

    def json(self, url, method="GET", body=None):
        return json.loads(self.request(url, method, body))

    def pdf(self, document_id):
        return self.fetch(
            f"https://www.googleapis.com/drive/v3/files/{document_id}/export?mimeType=application%2Fpdf",
            "drive",
            timeout=600,
        )


def chunks(requests, max_requests=MAX_BATCH_REQUESTS, max_bytes=MAX_BATCH_BYTES):
    """Split ordered requests into batches under the count and payload limits."""
    batch, size = [], 0
    for request in requests:
        length = len(json.dumps(request))
        require(length <= max_bytes, "A single formatting request exceeds the batch payload limit")
        if batch and (len(batch) >= max_requests or size + length > max_bytes):
            yield batch
            batch, size = [], 0
        batch.append(request)
        size += length
    if batch:
        yield batch


def batch_update(api, document_id, revision, requests, earlier_writes=False):
    """Apply ordered requests in chunks, each guarded by the revision the previous one produced.

    A revision mismatch on the first chunk of the first write raises RevisionMismatch, because
    nothing has landed and the caller can safely re-read and re-plan. Any later failure fails closed.
    """
    url = "https://docs.googleapis.com/v1/documents/" + document_id + ":batchUpdate"
    parts = list(chunks(requests))
    for number, part in enumerate(parts, 1):
        try:
            reply = api.json(
                url, "POST", {"writeControl": {"requiredRevisionId": revision}, "requests": part}
            )
        except ValueError as error:
            applied = number > 1 or earlier_writes
            message = (
                f"Formatting write chunk {number} of {len(parts)} failed"
                + (" after earlier chunks applied" if applied else "")
                + f": {error}"
            )
            if not applied and is_revision_mismatch(error):
                raise RevisionMismatch(message) from error
            raise ValueError(message) from error
        revision = (reply.get("writeControl") or {}).get("requiredRevisionId")
        require(
            number == len(parts) or (isinstance(revision, str) and revision),
            f"Formatting write chunk {number} of {len(parts)} returned no revision for the next chunk",
        )
    return revision


def recheck_receipt(api, receipt):
    doc = read_native(api, receipt["document_id"])
    meta = api.json(
        "https://www.googleapis.com/drive/v3/files/"
        + receipt["document_id"]
        + "?fields=id,name,parents,mimeType,trashed&supportsAllDrives=true"
    )
    require(
        meta.get("id") == receipt["document_id"]
        and doc.get("revisionId") == receipt["revision"]
        and digest(doc) == receipt["native_sha256"]
        and digest([text_of(x) for x in paragraphs(doc)]) == receipt["content_sha256"]
        and meta["name"] == receipt["name"]
        and meta["parents"] == receipt["parents"]
        and not meta.get("trashed")
        and meta["mimeType"] == "application/vnd.google-apps.document",
        "Saved Doc changed after formatting or final readback is unavailable",
    )


def native_hook():
    """Use the existing journal decoder and mutation classification, not another runtime."""
    path = Path(__file__).resolve().parents[3] / "hooks/native_save.py"
    spec = importlib.util.spec_from_file_location("formatter_native_journal", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


JOURNAL_FORMATTER = None


def native_formatter(path):
    """This formatter, or the same file from another installed release of this plugin.

    Each release installs under its own version folder, or as a suffixed synced plugin copy,
    so a plan run before an upgrade names the earlier folder. Any other location is not
    canonical planning evidence.
    """
    own = JOURNAL_FORMATTER or Path(__file__).resolve()
    candidate = Path(path).resolve()
    if candidate == own:
        return True
    plugin = own.parents[4]
    try:
        theirs, mine = candidate.relative_to(plugin).parts, own.relative_to(plugin).parts
    except ValueError:
        return False
    return theirs[1:] == mine[1:] and any(
        pattern.fullmatch(mine[0]) is not None and pattern.fullmatch(theirs[0]) is not None
        for pattern in (RELEASE_FOLDER, SYNCED_COPY)
    )


def native_command(command, transcript, phase=None, released=False):
    """Only the exact canonical, six-pair native invocation can emit a plan.

    `released` widens the path check to earlier installed releases for reading journal
    evidence. Approving a command to run always requires this exact formatter.
    """
    try:
        quote, escaped = None, False
        for character in command:
            if character in "\r\n":
                return None
            if escaped:
                escaped = False
            elif character == "\\" and quote != "'":
                escaped = True
            elif quote:
                if character == quote:
                    quote = None
                elif quote == '"' and character in "$`":
                    return None
            elif character in ("'", '"'):
                quote = character
            elif character in ";&|<>$`()":
                return None
        parts = shlex.split(command)
        if (
            len(parts) != 14
            or not re.fullmatch(
                r"(?:(?:/usr/bin|/usr/local/bin|/opt/homebrew/bin)/)?python3(?:\.\d+)?",
                parts[0],
            )
            or not (
                native_formatter(parts[1])
                if released
                else Path(parts[1]).resolve() == (JOURNAL_FORMATTER or Path(__file__).resolve())
            )
            or set(parts[2::2])
            != {
                "--native-transcript",
                "--phase",
                "--document-id",
                "--rulebook-id",
                "--name",
                "--parent-id",
            }
        ):
            return None
        args = dict(zip(parts[2::2], parts[3::2]))
        if (
            Path(args["--native-transcript"]).resolve() != Path(transcript).resolve()
            or args["--phase"] not in ("plan", "verify")
            or (phase is not None and args["--phase"] != phase)
        ):
            return None
        return args
    except (TypeError, ValueError, OSError):
        return None


def native_events(transcript):
    """Pair actual host journal calls once; do not evaluate scripts or caller snapshots."""
    hook = native_hook()
    messages = hook.records(transcript)
    require(messages, "Native journal has no supported conversation evidence")
    calls, completed, events = {}, set(), []
    for index, message in enumerate(messages):
        for block in message.get("content", []):
            if block.get("type") == "tool_use":
                key = block["id"]
                require(key not in calls, "Native journal repeats a tool call identity")
                calls[key] = {
                    "id": key,
                    "at": index,
                    "name": block["name"],
                    "args": hook.operation(block["input"]),
                }
            elif block.get("type") == "tool_result":
                key = block.get("tool_use_id")
                if key not in calls or key in completed:
                    require(
                        not spill_notice(hook.text_content(block.get("content"))),
                        "Unbound or replayed native spill notice",
                    )
                    continue
                completed.add(key)
                call = calls[key]
                text = hook.text_content(block.get("content"))
                failed = bool(block.get("is_error"))
                blocked = failed and text.startswith("PreToolUse:") and "hook error:" in text
                definite = hook.definitive_failure(call["name"], text)
                shell_ok = call["name"] not in ("Bash", "Execute") or hook.shell_success(
                    call["name"], text
                )
                event = {
                    **call,
                    "end": index,
                    "text": text,
                    "raw": block.get("content"),
                    "data": hook.tool_payload(block.get("content")),
                    "success": not failed and not definite and shell_ok,
                    "definitive_failure": blocked or definite,
                }
                if call["name"] == NATIVE_READ and spill_notice(text):
                    # Preserve pairing here, but open only evidence selected by a consumer.
                    event["spill_transcript"] = str(transcript)
                elif call["name"] == NATIVE_PDF and not failed and pdf_spill_notice(text):
                    event["spill_transcript"] = str(transcript)
                events.append(event)
    for key, call in calls.items():
        if key not in completed:
            events.append(
                {
                    **call,
                    "end": None,
                    "text": "",
                    "raw": None,
                    "data": {},
                    "success": None,
                    "definitive_failure": False,
                }
            )
    return sorted(events, key=lambda e: e["at"])


def spill_notice(text):
    return "exceeds maximum allowed tokens" in text and "Output has been saved to " in text


def native_envelope(data):
    """Only unwrap the observed single-key content envelope, never document text."""
    if isinstance(data, dict) and set(data) == {"content"} and isinstance(data["content"], dict):
        return data["content"]
    return data


def native_spill(event, transcript):
    """Follow only the paired host notice into that journal session's read_doc spill."""
    # Hosts end the sentence after the path ("...txt.") or quote it, so the path
    # stops at ".txt" instead of at the next whitespace.
    paths = re.findall(
        r"Output has been saved to [`'\"]?(/[^\s`'\"]+?\.txt)(?=[\s`'\".,;:)]|$)", event["text"]
    )
    require(len(paths) == 1, "Ambiguous native spill notice")
    path = Path(paths[0])
    expected = SPILL_ROOT / Path(transcript).stem
    checks = {
        "folder": path.parent == expected,
        "name": bool(re.fullmatch(r"mcp-Google_Docs-read_doc-\d+-[A-Za-z0-9_-]+\.txt", path.name)),
        "resolved": path.resolve().parent == expected.resolve(),
        "symlink": not path.is_symlink(),
    }
    failed = [key for key, ok in checks.items() if not ok]
    require(
        not failed,
        "Native spill path is not bound to this journal session and tool"
        f" (failed: {', '.join(failed)}; spill {path.parent.name}/{path.name},"
        f" journal {Path(transcript).stem})",
    )
    try:
        data = json.loads(path.read_text())
    except (OSError, ValueError) as error:
        raise ValueError("Native spill is missing or malformed JSON") from error
    # A spill holds the same MCP result an inline read returns, so it goes through
    # the same envelope parser (content blocks, structuredContent, result, status).
    data = native_hook().tool_payload(data)
    require(data, "Native spill is missing or malformed JSON")
    event["spill"] = str(path)
    return native_envelope(data)


def native_document(event, document_id, layout=True, expected_revision=None):
    """Observed read_doc returns inline JSON with the full raw Docs API tab shape."""
    require(
        event["name"] == NATIVE_READ and event["success"] is True,
        "A successful native read_doc is required",
    )
    require(event["args"].get("documentId") == document_id, "Native read requested the wrong Doc")
    require(
        set(event["args"]) <= {"documentId", "commentsIncluded"},
        "Unsupported partial native Doc request",
    )
    doc = (
        native_spill(event, event["spill_transcript"])
        if event.get("spill_transcript")
        else native_envelope(event["data"])
    )
    require(
        isinstance(doc, dict) and doc.get("documentId") == document_id,
        "Native Doc identity mismatch",
    )
    require(
        not doc.get("truncated") and doc.get("nextOffset") is None,
        "Native Doc response is incomplete",
    )
    require(
        isinstance(doc.get("revisionId"), str) and doc["revisionId"],
        "Native Doc revision is missing",
    )
    require(
        expected_revision is None or doc["revisionId"] == expected_revision,
        "Native spill revision mismatch with observed write",
    )
    require(isinstance(doc.get("title"), str) and doc["title"], "Native Doc title is missing")
    require(isinstance(doc.get("tabs"), list) and doc["tabs"], "Full native Doc tabs are missing")
    # read_doc has no fields or tab selector. Missing boundaries are never a full read.
    if layout:
        supported_layout(doc)
    for tab in doc["tabs"]:
        items = tab["documentTab"]["body"]["content"]
        require(isinstance(items, list) and items, "Native Doc body is missing")
        boundary = 0
        for item in items:
            require(
                item.get("startIndex", 0) == boundary, "Native Doc has a missing content boundary"
            )
            end = item.get("endIndex")
            require(isinstance(end, int) and end > boundary, "Native Doc boundary is invalid")
            if "paragraph" in item:
                require(
                    utf16(text_of(item)) == end - boundary,
                    "Native Doc paragraph content is incomplete",
                )
            boundary = end
    if layout:
        require(bool(paragraphs(doc)), "Native Doc has no paragraph content")
    return doc


def native_authority_text(doc):
    """Read authority text without imposing the target document's layout procedure."""

    def text(value):
        if isinstance(value, list):
            return "".join(text(v) for v in value)
        if not isinstance(value, dict):
            return ""
        if "textRun" in value:
            return value["textRun"].get("content", "")
        return "".join(text(v) for v in value.values())

    return text(doc["tabs"])


def native_metadata(event, document_id):
    """Normalize the observed Drive text-block result and existing native API shape."""
    require(
        event.get("name") == NATIVE_META
        and event.get("success") is True
        and event.get("args", {}).get("fileId") == document_id,
        "UNSUPPORTED native metadata response binding; save remains unverified",
    )
    meta = native_envelope(event.get("data"))
    require(isinstance(meta, dict), "Malformed native metadata JSON")
    meta = dict(meta)
    for actual, alias in (("name", "title"), ("parents", "parentId")):
        if alias in meta:
            value = [meta[alias]] if actual == "parents" else meta[alias]
            require(
                actual not in meta or meta[actual] == value, "Ambiguous native metadata aliases"
            )
            meta[actual] = value
    require(
        meta.get("id") == document_id
        and isinstance(meta.get("name"), str)
        and isinstance(meta.get("parents"), list)
        and all(isinstance(p, str) and p for p in meta["parents"]),
        "Native metadata identity or parent mismatch",
    )
    return meta


# Observed Claude Drive download result: a text block naming the PDF the host spilled
# into the journal session's tool-results folder, with no inline bytes.
PDF_SPILL_NOTICE = re.compile(
    r"\[Resource from Google_Drive at googledrive://file/(?P<file>[A-Za-z0-9_-]+)\] "
    r"Binary content \(application/pdf, [0-9.]+ ?[KMG]?B\) saved to (?P<path>/\S+\.pdf)"
)


def pdf_spill_notice(text):
    return bool(PDF_SPILL_NOTICE.search(text or ""))


def native_pdf_spill(event, document_id):
    """Follow only the paired Drive notice into this journal session's PDF spill."""
    matches = list(PDF_SPILL_NOTICE.finditer(event["text"]))
    require(len(matches) == 1, "Ambiguous native PDF spill notice")
    match = matches[0]
    require(match["file"] == document_id, "Native PDF spill identity mismatch")
    path = Path(match["path"])
    expected = SPILL_ROOT / Path(event["spill_transcript"]).stem
    checks = {
        "folder": path.parent == expected,
        "name": bool(re.fullmatch(r"mcp-Google_Drive-blob-\d+-[A-Za-z0-9_-]+\.pdf", path.name)),
        "resolved": path.resolve().parent == expected.resolve(),
        "symlink": not path.is_symlink(),
    }
    failed = [key for key, ok in checks.items() if not ok]
    require(
        not failed,
        "Native PDF spill path is not bound to this journal session and tool"
        f" (failed: {', '.join(failed)}; spill {path.parent.name}/{path.name},"
        f" journal {Path(event['spill_transcript']).stem})",
    )
    try:
        pdf = path.read_bytes()
    except OSError as error:
        raise ValueError("Native PDF spill is missing") from error
    require(pdf.startswith(b"%PDF-"), "Native PDF bytes are not a PDF")
    require(b"%%EOF" in pdf[-2048:], "Native PDF spill is incomplete")
    event["spill"] = str(path)
    return pdf


def native_pdf(event, document_id):
    """Bind inline PDF bytes or the paired spilled PDF; URLs and other shapes refuse."""
    require(
        event.get("name") == NATIVE_PDF
        and event.get("success") is True
        and event.get("args", {}).get("fileId") == document_id,
        "UNSUPPORTED native PDF response binding; save remains unverified",
    )
    require(
        event["args"].get("exportMimeType", "application/pdf") == "application/pdf",
        "UNSUPPORTED native PDF response binding; save remains unverified",
    )
    if event.get("spill_transcript"):
        return native_pdf_spill(event, document_id)
    data = native_envelope(event.get("data"))
    require(
        isinstance(data, dict)
        and data.get("fileId") == document_id
        and data.get("mimeType") == "application/pdf"
        and isinstance(data.get("base64"), str)
        and not data.get("truncated"),
        "UNSUPPORTED native PDF byte envelope; save remains unverified",
    )
    try:
        pdf = base64.b64decode(data["base64"], validate=True)
    except ValueError as error:
        raise ValueError("Malformed native PDF base64") from error
    require(pdf.startswith(b"%PDF-"), "Native PDF bytes are not a PDF")
    return pdf


def native_write_revision(event):
    """Only the current cycle's actual style write may pin its immediately saved read."""
    data = native_envelope(event["data"])
    require(isinstance(data, dict), "Malformed native style write response")
    require(
        "documentId" not in data or data["documentId"] == event["args"]["documentId"],
        "Native style write response identity mismatch",
    )
    control = data.get("writeControl", {})
    require(isinstance(control, dict), "Malformed native write control")
    revision = (
        data.get("revisionId")
        or control.get("requiredRevisionId")
        or control.get("targetRevisionId")
    )
    require(
        revision is None or (isinstance(revision, str) and revision),
        "Malformed native style write revision",
    )
    return revision


def native_identity(meta, document_id, name, parent):
    require(
        meta.get("id") == document_id
        and meta.get("name") == name
        and parent in meta.get("parents", [])
        and meta.get("trashed") is False
        and meta.get("mimeType") == "application/vnd.google-apps.document",
        "Exact native Doc name, home or active identity mismatch",
    )


def native_core_plan(doc, authority, name):
    """Pure supported Docs planning. It never writes, exports or imports Mac credentials."""
    supported_layout(doc)
    spec = policy(native_authority_text(authority))
    projection = source_projection_integrity("".join(text_of(p) for p in paragraphs(doc)))
    style_requests(doc, spec, name)  # Refuse unsupported styles before preparation.
    prepare = preparation(doc, name)
    return {
        "stage": "prepare" if prepare else "style",
        "requests": prepare or style_requests(doc, spec, name),
        "source_projections": projection,
    }


def native_preserved(before, after, name, allow_title_insert=False):
    before_text = [text_of(p) for p in paragraphs(before) if text_of(p).strip()]
    after_text = [text_of(p) for p in paragraphs(after) if text_of(p).strip()]
    insert_request = {"insertText": {"location": {"index": 1}, "text": title_subject(name) + "\n"}}
    inserted = (
        allow_title_insert
        and insert_request in preparation(before, name)
        and after_text == [title_subject(name) + "\n"] + before_text
    )
    require(after_text == before_text or inserted, "Native formatting changed existing wording")
    require(
        links_of(after, drop_first=inserted) == links_of(before),
        "Native formatting changed existing links",
    )
    require(
        list_structure(after, drop_first=inserted) == list_structure(before),
        "Native formatting changed list numbering or nesting",
    )
    require(
        source_projection_integrity("".join(text_of(p) for p in paragraphs(before)))
        == source_projection_integrity("".join(text_of(p) for p in paragraphs(after))),
        "Native formatting changed source projections",
    )


def native_latest(events, name, key, value, after=-1, before=None):
    candidates = [
        e
        for e in events
        if e["name"] == name
        and e["args"].get(key) == value
        and e["success"] is True
        and e["at"] > after
        and (before is None or e["end"] < before)
    ]
    require(candidates, "Required fresh native tool evidence is missing")
    return max(candidates, key=lambda e: e["at"])


def native_mutations(events, transcript, document_id, after=-1):
    hook = native_hook()
    result = []
    for event in events:
        if event["at"] <= after or event["definitive_failure"]:
            continue
        if event["name"] in ("Bash", "Execute") and native_command(
            event["args"].get("command", ""), transcript, released=True
        ):
            continue  # The native planner/verifier has no external write route.
        if not hook.is_write(event["name"], event["args"]):
            continue
        targets = hook.request_ids(event["name"], event["args"])
        if not targets or document_id in targets:
            result.append(event)
    return result


def plan_sidecar_dir(transcript):
    """One planner directory per journal, named by that journal's resolved path."""
    key = hashlib.sha256(str(Path(transcript).resolve()).encode()).hexdigest()[:16]
    return PLAN_SIDECAR_ROOT / key


def native_plan_output(plan, transcript):
    """Emit a record short enough to survive the host's shell output cap."""
    if len(json.dumps(plan)) <= PLAN_RECORD_LIMIT:
        return plan
    mutation = json.dumps(plan["mutation"])
    pinned = hashlib.sha256(mutation.encode()).hexdigest()
    directory = plan_sidecar_dir(transcript)
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / (pinned + ".json")
    path.write_text(mutation)
    record = {key: value for key, value in plan.items() if key != "mutation"}
    record["mutation_path"] = str(path)
    record["mutation_sha256"] = pinned
    return record


def native_plan_sidecar(record, events, transcript, document_id, name):
    """Bind a long plan's mutation by its pinned digest, from its file or from its own reads."""
    pinned = record.get("mutation_sha256")
    require(
        isinstance(pinned, str) and len(pinned) == 64,
        "Native plan record lacks its pinned mutation digest",
    )
    plan = {k: v for k, v in record.items() if k not in ("mutation_path", "mutation_sha256")}
    # The recorded path is never opened: only this journal's own digest-named file is trusted.
    path = plan_sidecar_dir(transcript) / (pinned + ".json")
    try:
        raw = path.read_text()
    except OSError:
        raw = None
    if raw is not None and hashlib.sha256(raw.encode()).hexdigest() == pinned:
        plan["mutation"] = json.loads(raw)
        return plan
    # A recycled or differently rooted temp folder must not strand the journal.
    mutation = native_replanned_mutation(events, plan, document_id, name)
    require(
        hashlib.sha256(json.dumps(mutation).encode()).hexdigest() == pinned,
        "A rebuilt native plan does not match its pinned mutation digest",
    )
    plan["mutation"] = mutation
    plan["mutation_rebuilt"] = True
    return plan


def native_plan_prefix(payload):
    """A host cut lands inside the trailing mutation, leaving the identity prefix readable."""
    head, separator, _ = payload.partition(PLAN_MUTATION_SPLIT)
    if not separator:
        return None
    try:
        plan = json.loads(head + "}")
    except ValueError:
        return None
    return plan if isinstance(plan, dict) else None


def native_replanned_mutation(events, plan, document_id, name):
    """Rebuild a cut plan's mutation from the reads it named, never from the observed write."""
    source = next((e for e in events if e["id"] == plan.get("source_read_id")), None)
    authority_event = next((e for e in events if e["id"] == plan.get("authority_read_id")), None)
    require(
        source is not None and authority_event is not None,
        "A truncated native plan record lacks the reads it was planned from",
    )
    doc = native_document(source, document_id)
    authority = native_document(authority_event, plan.get("rulebook_id"), layout=False)
    require(
        digest(doc) == plan.get("source_native_sha256")
        and digest(authority) == plan.get("rulebook_native_sha256"),
        "A truncated native plan record disagrees with the reads it names",
    )
    core = native_core_plan(doc, authority, name)
    require(
        core["stage"] == plan.get("stage")
        and core["source_projections"] == plan.get("source_projections"),
        "A truncated native plan record cannot be rebuilt from its own reads",
    )
    return {
        "documentId": document_id,
        "requests": core["requests"],
        "writeControl": {"requiredRevisionId": doc["revisionId"]},
    }


def native_plan_payload(payload, events, transcript, document_id, name):
    """One emitted plan, following its sidecar or rebuilding a host-truncated record.

    Failures are kept on the record instead of raised, so a closed formatting cycle whose
    mutation can no longer be resolved never blocks later plans; only a cycle that still
    needs the mutation raises, through native_plan_mutation.
    """
    try:
        plan = json.loads(payload)
    except ValueError:
        plan = native_plan_prefix(payload)
        if plan is None:
            return {
                "record_error": "UNSUPPORTED native journal: the host truncated a "
                "NATIVE_DOC_PLAN record past its planned identity, so this document needs "
                "a fresh journal"
            }
        try:
            plan["mutation"] = native_replanned_mutation(events, plan, document_id, name)
        except ValueError as error:
            plan["record_error"] = str(error)
            return plan
        plan["mutation_rebuilt"] = True
        return plan
    if isinstance(plan, dict) and "mutation_sha256" in plan:
        try:
            return native_plan_sidecar(plan, events, transcript, document_id, name)
        except ValueError as error:
            plan["record_error"] = str(error)
    return plan


def native_plan_mutation(plan):
    """The planned mutation of a cycle that still needs it, or the reason it is unusable."""
    require(not plan.get("record_error"), plan.get("record_error", ""))
    return plan.get("mutation")


def native_plan_records(events, transcript, document_id, rulebook_id, name, parent):
    result = []
    for event in events:
        if event["name"] not in ("Bash", "Execute") or event["success"] is not True:
            continue
        args = native_command(event["args"].get("command", ""), transcript, "plan", released=True)
        if not args or any(
            args[k] != v
            for k, v in {
                "--document-id": document_id,
                "--rulebook-id": rulebook_id,
                "--name": name,
                "--parent-id": parent,
            }.items()
        ):
            continue
        lines = [
            line[len(PLAN_MARKER) :]
            for line in event["text"].splitlines()
            if line.startswith(PLAN_MARKER)
        ]
        if len(lines) == 1:
            plan = native_plan_payload(lines[0], events, transcript, document_id, name)
            require(isinstance(plan, dict), "Native plan is malformed")
            result.append((event, plan))
    return result


def native_completed_cycle(events, transcript, document_id, rulebook_id, name, parent):
    """A paired canonical verification closes one formatting cycle, not the whole chat."""
    boundary = -1
    for event in events:
        if event["name"] not in ("Bash", "Execute") or event["success"] is not True:
            continue
        args = native_command(event["args"].get("command", ""), transcript, "verify", released=True)
        if not args or any(
            args[key] != value
            for key, value in {
                "--document-id": document_id,
                "--rulebook-id": rulebook_id,
                "--name": name,
                "--parent-id": parent,
            }.items()
        ):
            continue
        lines = [
            line[len(CANDIDATE_MARKER) :]
            for line in event["text"].splitlines()
            if line.startswith(CANDIDATE_MARKER)
        ]
        if len(lines) != 1:
            continue
        try:
            receipt = json.loads(lines[0])
        except ValueError:
            continue  # A host-truncated candidate record closes no formatting cycle.
        require(isinstance(receipt, dict), "Native candidate is malformed")
        if (
            receipt.get("verified") is True
            and receipt.get("transport") == "native_journal"
            and receipt.get("document_id") == document_id
            and receipt.get("name") == name
            and receipt.get("url") == f"https://docs.google.com/document/d/{document_id}/edit"
            and parent in receipt.get("parents", [])
            and receipt.get("native_transcript") == str(Path(transcript).resolve())
            and all(
                isinstance(receipt.get(key), str) and receipt[key]
                for key in ("revision", "native_sha256", "content_sha256", "pdf_sha256")
            )
        ):
            boundary = event["end"]
    return boundary


def native_title_insertion(events, plans, baseline_id, name):
    expected = {"insertText": {"location": {"index": 1}, "text": title_subject(name) + "\n"}}
    inserted = 0
    for plan_event, plan in plans:
        if plan.get("baseline_read_id") != baseline_id or plan.get("stage") != "prepare":
            continue
        mutation = native_plan_mutation(plan) or {}
        if expected in mutation.get("requests", []):
            matches = [
                e
                for e in events
                if e["name"] == NATIVE_WRITE
                and e["success"] is True
                and e["at"] > plan_event["end"]
                and e["args"] == mutation
            ]
            require(len(matches) == 1, "Planned native title insertion lacks one actual mutation")
            inserted += 1
    require(inserted <= 1, "Native formatting planned duplicate title insertion")
    return inserted == 1


def native_rulebook_unchanged(events, plan, authority, rulebook_id):
    """Bind the legacy full-read digest, then compare content, not opaque revision tokens."""
    event = next((e for e in events if e["id"] == plan.get("authority_read_id")), None)
    require(event is not None, "Native plan authority read is missing")
    planned = native_document(event, rulebook_id, layout=False)
    require(
        digest(planned) == plan.get("rulebook_native_sha256"),
        "Native plan Rulebook digest disagrees with its authority read",
    )
    planned_content = copy.deepcopy(planned)
    current_content = copy.deepcopy(authority)
    planned_content.pop("revisionId", None)
    current_content.pop("revisionId", None)
    return digest(planned_content) == digest(current_content)


def native_baseline(events, transcript, source, authority, document_id, rulebook_id, name, parent):
    boundary = native_completed_cycle(events, transcript, document_id, rulebook_id, name, parent)
    prior_plans = [
        (event, plan)
        for event, plan in native_plan_records(
            events, transcript, document_id, rulebook_id, name, parent
        )
        if event["at"] > boundary
    ]
    own = JOURNAL_FORMATTER or Path(__file__).resolve()
    while (
        prior_plans
        and Path(shlex.split(prior_plans[-1][0]["args"]["command"])[1]).resolve() != own
        and not native_mutations(events, transcript, document_id, prior_plans[-1][0]["at"])
    ):
        # An earlier release's plan that never got its write was abandoned at the upgrade.
        prior_plans.pop()
    if not prior_plans:
        require(source["at"] > boundary, "The new native save cycle needs a fresh source read")
        return source["id"]
    prior_event, prior = prior_plans[-1]
    prior_mutation = native_plan_mutation(prior)
    writes = native_mutations(events, transcript, document_id, prior_event["at"])
    require(
        len(writes) == 1
        and writes[0]["name"] == NATIVE_WRITE
        and writes[0]["success"] is True
        and writes[0]["at"] > prior_event["end"]
        and writes[0]["args"] == prior_mutation,
        "An unfinished native formatting cycle has an unexpected, missing or pending write",
    )
    require(
        native_rulebook_unchanged(events, prior, authority, rulebook_id)
        and not native_mutations(events, transcript, rulebook_id, prior_event["at"]),
        "Native Rulebook changed during the unfinished formatting cycle",
    )
    baseline_id = prior.get("baseline_read_id")
    original = next((e for e in events if e["id"] == baseline_id), None)
    require(original is not None, "Native plan baseline is missing")
    native_preserved(
        native_document(original, document_id),
        native_document(source, document_id),
        name,
        allow_title_insert=native_title_insertion(events, prior_plans, baseline_id, name),
    )
    return baseline_id


def native_plan(transcript, document_id, rulebook_id, name, parent):
    require(
        document_id != rulebook_id,
        "The native journal never formats its own authority; format the Rulebook with the "
        "Mac adapter transport and --section-prefix for each changed section",
    )
    events = native_events(transcript)
    source = native_latest(events, NATIVE_READ, "documentId", document_id)
    authority_event = native_latest(events, NATIVE_READ, "documentId", rulebook_id)
    doc = native_document(source, document_id)
    authority = native_document(authority_event, rulebook_id, layout=False)
    baseline = native_baseline(
        events, transcript, source, authority, document_id, rulebook_id, name, parent
    )
    meta = native_metadata(native_latest(events, NATIVE_META, "fileId", document_id), document_id)
    native_identity(meta, document_id, name, parent)
    require(
        not any(
            e["end"] is None or e["end"] >= source["at"]
            for e in native_mutations(events, transcript, document_id)
        ),
        "A later or overlapping native write invalidated the source read",
    )
    core = native_core_plan(doc, authority, name)
    return {
        "verified": False,
        "transport": "native_journal",
        "stage": core["stage"],
        "document_id": document_id,
        "name": name,
        "parents": meta["parents"],
        "source_read_id": source["id"],
        "baseline_read_id": baseline,
        "authority_read_id": authority_event["id"],
        "rulebook_id": rulebook_id,
        "source_native_sha256": digest(doc),
        "rulebook_native_sha256": digest(authority),
        "source_projections": core["source_projections"],
        "mutation": {
            "documentId": document_id,
            "requests": core["requests"],
            "writeControl": {"requiredRevisionId": doc["revisionId"]},
        },
    }


def native_verify(transcript, document_id, rulebook_id, name, parent, expected_transcript=None):
    if expected_transcript is not None:
        require(
            Path(transcript).resolve() == Path(expected_transcript).resolve(),
            "Native journal differs from the actual host event",
        )
    events = native_events(transcript)
    plans = native_plan_records(events, transcript, document_id, rulebook_id, name, parent)
    require(plans, "No canonical native style plan exists")
    plan_event, plan = plans[-1]
    mutation = native_plan_mutation(plan)
    require(plan.get("stage") == "style", "No canonical native style plan exists")
    writes = native_mutations(events, transcript, document_id, plan_event["at"])
    require(
        len(writes) == 1
        and writes[0]["name"] == NATIVE_WRITE
        and writes[0]["success"] is True
        and writes[0]["at"] > plan_event["end"]
        and writes[0]["args"] == mutation,
        "Native style write is missing, changed or superseded",
    )
    write = writes[0]
    before = next((e for e in events if e["id"] == plan.get("baseline_read_id")), None)
    require(before is not None, "Native source baseline is missing")
    baseline = native_document(before, document_id)
    exported = native_latest(events, NATIVE_PDF, "fileId", document_id, write["end"])
    source = native_latest(
        events, NATIVE_READ, "documentId", document_id, write["end"], before=exported["at"]
    )
    saved = native_document(source, document_id, expected_revision=native_write_revision(write))
    authority_event = native_latest(events, NATIVE_READ, "documentId", rulebook_id, write["end"])
    authority = native_document(authority_event, rulebook_id, layout=False)
    require(
        native_rulebook_unchanged(events, plan, authority, rulebook_id),
        "Native Rulebook changed during formatting",
    )
    native_preserved(
        baseline,
        saved,
        name,
        allow_title_insert=native_title_insertion(
            events, plans, plan.get("baseline_read_id"), name
        ),
    )
    spec = policy(native_authority_text(authority))
    verify_native(saved, spec, name)
    meta = native_metadata(
        native_latest(events, NATIVE_META, "fileId", document_id, exported["end"]), document_id
    )
    native_identity(meta, document_id, name, parent)
    require(
        meta["parents"] == plan.get("parents"), "Native owning parents changed during formatting"
    )
    pdf = native_pdf(exported, document_id)
    terminal_event = native_latest(events, NATIVE_READ, "documentId", document_id, exported["end"])
    terminal = native_document(terminal_event, document_id)
    require(
        terminal["revisionId"] == saved["revisionId"] and digest(terminal) == digest(saved),
        "Native Doc changed across PDF export",
    )
    verify_pdf(pdf, saved, spec)
    return {
        "verified": True,
        "transport": "native_journal",
        "host_bound": expected_transcript is not None,
        "native_transcript": str(Path(transcript).resolve()),
        "document_id": document_id,
        "name": name,
        "url": f"https://docs.google.com/document/d/{document_id}/edit",
        "parents": meta["parents"],
        "revision": saved["revisionId"],
        "native_sha256": digest(saved),
        "content_sha256": digest([text_of(p) for p in paragraphs(saved)]),
        "rulebook_revision": authority["revisionId"],
        "rendered_font_sizes": True,
        "pdf_sha256": hashlib.sha256(pdf).hexdigest(),
        "source_projections": plan["source_projections"],
        "plan_tool_use_id": plan_event["id"],
        "write_tool_use_id": write["id"],
        "terminal_read_tool_use_id": terminal_event["id"],
    }


def format_doc(api, document_id, rulebook_id, name, parent, sections=None, exact_paragraph=None):
    require(
        re.fullmatch(r"[A-Za-z0-9_-]+", document_id)
        and re.fullmatch(r"[A-Za-z0-9_-]+", rulebook_id),
        "Invalid native file identity",
    )
    require(
        isinstance(name, str) and name.strip() == name and name and "\n" not in name,
        "Resolve the current canonical document name before formatting",
    )
    # The Rulebook may format itself only section by section, against the policy pinned by
    # this run's version-checked read, so a style write can never change the rules it applies.
    self_authority = document_id == rulebook_id
    require(
        not (sections and exact_paragraph is not None),
        "Choose heading sections or one exact paragraph",
    )
    require(
        not self_authority or sections or exact_paragraph,
        "The Rulebook formats itself only in scoped sections: name each changed section "
        "with --section-prefix; a whole-document restyle never runs on its own authority",
    )
    base = "https://www.googleapis.com/drive/v3/files/"
    fields = "?fields=id,name,mimeType,parents,trashed,version&supportsAllDrives=true"
    meta = api.json(base + document_id + fields)
    require(
        meta["id"] == document_id
        and meta["name"] == name
        and parent in meta.get("parents", [])
        and not meta.get("trashed")
        and meta["mimeType"] == "application/vnd.google-apps.document",
        "Exact saved name, native type or owning parent mismatch",
    )
    authority = api.json(base + rulebook_id + fields)
    spec = policy(api.request(base + rulebook_id + "/export?mimeType=text%2Fplain"))
    require(
        authority["version"] == api.json(base + rulebook_id + fields)["version"],
        "Rulebook changed during read",
    )
    for attempt in range(1, REVISION_ATTEMPTS + 1):
        doc = read_native(api, document_id)
        if self_authority:
            require(
                api.json(base + document_id + fields)["version"] == authority["version"]
                and policy(native_authority_text(doc)) == spec,
                "Rulebook changed between its pinned policy read and the formatting plan",
            )
        projection_proof = source_projection_integrity("".join(text_of(x) for x in paragraphs(doc)))
        # A scoped run styles only the named sections and never inserts or deletes, so every
        # paragraph keeps its index and paragraphs outside the scope must stay byte-identical.
        scope = (
            exact_paragraph_scope(doc, exact_paragraph)
            if exact_paragraph is not None
            else section_scope(doc, sections)
            if sections
            else None
        )
        # Refuse unsupported layouts before any write, preserving an exact body paragraph.
        styles = style_requests(doc, spec, name, scope, exact_paragraph)
        require(styles or scope is None, "Formatting scope holds no text")
        before_links = links_of(doc)
        before_lists = list_structure(doc)
        before = [text_of(x) for x in paragraphs(doc) if text_of(x).strip()]
        outside = [x for x in paragraphs(doc) if scope is not None and x["startIndex"] not in scope]
        outside_bytes = outside_content(doc, scope) if scope is not None else None
        requests = preparation(doc, name) if scope is None else []
        inserted_title = any(
            request.get("insertText", {}).get("text") == title_subject(name) + "\n"
            and request["insertText"].get("location", {}).get("index") == 1
            for request in requests
        )
        try:
            batch_update(api, document_id, doc["revisionId"], requests or styles)
            break
        except RevisionMismatch as error:
            require(
                exact_paragraph is None,
                "Exact paragraph revision changed; no formatting was applied",
            )
            require(
                not self_authority,
                "Rulebook changed under its own formatting run; no formatting was applied",
            )
            if attempt == REVISION_ATTEMPTS:
                raise ValueError(
                    f"Document kept changing under other writers: the first formatting chunk "
                    f"hit a newer revision on all {REVISION_ATTEMPTS} attempts, re-reading and "
                    f"re-planning each time. No formatting was applied. Last cause: {error}"
                ) from error
            api.sleep(REVISION_DELAYS[attempt - 1])
    if requests:
        doc = read_native(api, document_id)
        batch_update(
            api,
            document_id,
            doc["revisionId"],
            style_requests(doc, spec, name),
            earlier_writes=True,
        )
    saved = read_native(api, document_id)
    require(
        source_projection_integrity("".join(text_of(x) for x in paragraphs(saved)))
        == projection_proof,
        "Formatting changed source projections",
    )
    after = [text_of(x) for x in paragraphs(saved) if text_of(x).strip()]
    require(
        after == ([title_subject(name) + "\n"] + before if inserted_title else before),
        "Formatting changed existing wording",
    )
    require(
        links_of(saved, drop_first=inserted_title) == before_links,
        "Formatting changed existing hyperlinks",
    )
    require(
        list_structure(saved, drop_first=inserted_title) == before_lists,
        "Formatting changed list numbering or nesting",
    )
    if scope is not None:
        require(
            (
                exact_paragraph_scope(saved, exact_paragraph, check_revision=False)
                if exact_paragraph is not None
                else section_scope(saved, sections)
            )
            == scope
            and [x for x in paragraphs(saved) if x["startIndex"] not in scope] == outside,
            "Scoped formatting changed paragraphs outside its sections",
        )
        require(
            outside_bytes is None or outside_content(saved, scope) == outside_bytes,
            "Scoped formatting changed outside content bytes",
        )
    require(
        not self_authority or policy(native_authority_text(saved)) == spec,
        "Formatting changed its own authority policy",
    )
    verify_native(saved, spec, name, scope, exact_paragraph)
    verify_pdf(api.pdf(document_id), saved, spec, scope)
    require(
        saved["revisionId"] == read_native(api, document_id)["revisionId"],
        "Document changed during PDF verification",
    )
    final = api.json(base + document_id + fields)
    require(
        final["id"] == document_id
        and final["name"] == name
        and final["parents"] == meta["parents"]
        and not final.get("trashed")
        and final["mimeType"] == "application/vnd.google-apps.document",
        "Saved identity or parent changed",
    )
    return {
        "verified": True,
        "document_id": document_id,
        "name": final["name"],
        "url": f"https://docs.google.com/document/d/{document_id}/edit",
        "revision": saved["revisionId"],
        "native_sha256": digest(saved),
        "content_sha256": digest([text_of(x) for x in paragraphs(saved)]),
        "parents": final["parents"],
        "rulebook_version": authority["version"],
        "rendered_font_sizes": True,
        "source_projections": projection_proof,
        **({"self_authority": True} if self_authority else {}),
        **(
            {
                "scope": {
                    **(
                        {"exact_paragraph": exact_paragraph}
                        if exact_paragraph is not None
                        else {"section_prefixes": list(sections)}
                    ),
                    "paragraphs": len(scope),
                }
            }
            if scope is not None
            else {}
        ),
    }


class ReadOnly:
    """An API view that refuses every write, so a verify-only run cannot change any Doc."""

    def __init__(self, api):
        self.api = api

    def request(self, url, method="GET", body=None):
        require(method == "GET" and body is None, "Verify-only run refused a write")
        return self.api.request(url)

    def json(self, url, method="GET", body=None):
        require(method == "GET" and body is None, "Verify-only run refused a write")
        return self.api.json(url)

    def pdf(self, document_id):
        return self.api.pdf(document_id)


def verify_scope(api, document_id, rulebook_id, name, parent, sections=None, exact_paragraph=None):
    """Check a named scope against the live Rulebook through native and PDF readback only.

    It shares format_doc's identity, authority, scope and verification steps but sends no
    style or content request, so a failed check leaves the Doc exactly as it was.
    """
    api = ReadOnly(api)
    require(
        re.fullmatch(r"[A-Za-z0-9_-]+", document_id)
        and re.fullmatch(r"[A-Za-z0-9_-]+", rulebook_id),
        "Invalid native file identity",
    )
    require(
        isinstance(name, str) and name.strip() == name and name and "\n" not in name,
        "Resolve the current canonical document name before verifying",
    )
    require(
        not (sections and exact_paragraph is not None),
        "Choose heading sections or one exact paragraph",
    )
    require(
        sections or exact_paragraph is not None,
        "Verify-only checks a named scope: pass --section-prefix or --exact-paragraph; "
        "it never widens to the whole document",
    )
    self_authority = document_id == rulebook_id
    base = "https://www.googleapis.com/drive/v3/files/"
    fields = "?fields=id,name,mimeType,parents,trashed,version&supportsAllDrives=true"
    meta = api.json(base + document_id + fields)
    require(
        meta["id"] == document_id
        and meta["name"] == name
        and parent in meta.get("parents", [])
        and not meta.get("trashed")
        and meta["mimeType"] == "application/vnd.google-apps.document",
        "Exact saved name, native type or owning parent mismatch",
    )
    authority = api.json(base + rulebook_id + fields)
    spec = policy(api.request(base + rulebook_id + "/export?mimeType=text%2Fplain"))
    require(
        authority["version"] == api.json(base + rulebook_id + fields)["version"],
        "Rulebook changed during read",
    )
    doc = read_native(api, document_id)
    if self_authority:
        require(
            api.json(base + document_id + fields)["version"] == authority["version"]
            and policy(native_authority_text(doc)) == spec,
            "Rulebook changed between its pinned policy read and the verification",
        )
    projection_proof = source_projection_integrity("".join(text_of(x) for x in paragraphs(doc)))
    scope = (
        exact_paragraph_scope(doc, exact_paragraph)
        if exact_paragraph is not None
        else section_scope(doc, sections)
    )
    # Planning styles refuses unsupported layouts and empty scopes; nothing is sent.
    require(
        style_requests(doc, spec, name, scope, exact_paragraph), "Verification scope holds no text"
    )
    outside = [x for x in paragraphs(doc) if x["startIndex"] not in scope]
    outside_bytes = outside_content(doc, scope)
    verify_native(doc, spec, name, scope, exact_paragraph)
    verify_pdf(api.pdf(document_id), doc, spec, scope)
    saved = read_native(api, document_id)
    require(
        saved["revisionId"] == doc["revisionId"] and digest(saved) == digest(doc),
        "Document changed during verification",
    )
    require(
        (
            exact_paragraph_scope(saved, exact_paragraph, check_revision=False)
            if exact_paragraph is not None
            else section_scope(saved, sections)
        )
        == scope
        and [x for x in paragraphs(saved) if x["startIndex"] not in scope] == outside
        and outside_content(saved, scope) == outside_bytes,
        "Paragraphs outside the verified scope changed during verification",
    )
    require(
        source_projection_integrity("".join(text_of(x) for x in paragraphs(saved)))
        == projection_proof,
        "Source projections changed during verification",
    )
    require(
        not self_authority or policy(native_authority_text(saved)) == spec,
        "Authority policy changed during verification",
    )
    final = api.json(base + document_id + fields)
    require(
        final["id"] == document_id
        and final["name"] == name
        and final["parents"] == meta["parents"]
        and not final.get("trashed")
        and final["mimeType"] == "application/vnd.google-apps.document",
        "Saved identity or parent changed",
    )
    require(
        authority["version"] == api.json(base + rulebook_id + fields)["version"],
        "Rulebook changed during verification",
    )
    return {
        "verified": True,
        "verify_only": True,
        "writes": 0,
        "document_id": document_id,
        "name": final["name"],
        "url": f"https://docs.google.com/document/d/{document_id}/edit",
        "revision": saved["revisionId"],
        "native_sha256": digest(saved),
        "content_sha256": digest([text_of(x) for x in paragraphs(saved)]),
        "parents": final["parents"],
        "rulebook_version": authority["version"],
        "rendered_font_sizes": True,
        "source_projections": projection_proof,
        **({"self_authority": True} if self_authority else {}),
        "scope": {
            **(
                {"exact_paragraph": exact_paragraph}
                if exact_paragraph is not None
                else {"section_prefixes": list(sections)}
            ),
            "paragraphs": len(scope),
        },
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    for flag in ["document-id", "rulebook-id", "name", "parent-id"]:
        parser.add_argument("--" + flag, required=True)
    transport = parser.add_mutually_exclusive_group(required=True)
    transport.add_argument("--adapter")
    transport.add_argument("--native-transcript")
    parser.add_argument("--subject")
    parser.add_argument("--phase", choices=["plan", "verify"])
    parser.add_argument("--section-prefix", action="append")
    parser.add_argument("--exact-paragraph", type=json.loads)
    parser.add_argument(
        "--verify-only",
        action="store_true",
        help="Check a named scope through native and PDF readback without any write",
    )
    args = parser.parse_args()
    if args.verify_only and (
        not args.adapter or not (args.section_prefix or args.exact_paragraph is not None)
    ):
        parser.error(
            "Verify-only uses the Mac adapter transport with --section-prefix or --exact-paragraph"
        )
    if (args.section_prefix or args.exact_paragraph is not None) and not args.adapter:
        parser.error("Scoped section formatting uses the Mac adapter transport")
    if args.adapter and (not args.subject or args.phase):
        parser.error("Mac adapter transport requires subject and does not use phase")
    if args.native_transcript and (not args.phase or args.subject):
        parser.error("Native journal transport requires phase and does not use subject")
    # Check verification dependency before any write.
    import pypdf  # noqa: F401

    try:
        if args.native_transcript:
            if args.phase == "plan":
                print(
                    PLAN_MARKER
                    + json.dumps(
                        native_plan_output(
                            native_plan(
                                args.native_transcript,
                                args.document_id,
                                args.rulebook_id,
                                args.name,
                                args.parent_id,
                            ),
                            args.native_transcript,
                        )
                    )
                )
            else:
                receipt = native_verify(
                    args.native_transcript,
                    args.document_id,
                    args.rulebook_id,
                    args.name,
                    args.parent_id,
                )
                print(CANDIDATE_MARKER + json.dumps(receipt))
                print(f"[{receipt['name']}]({receipt['url']})")
            return 0
        if args.verify_only:
            receipt = verify_scope(
                Google(args.adapter, args.subject),
                args.document_id,
                args.rulebook_id,
                args.name,
                args.parent_id,
                args.section_prefix,
                args.exact_paragraph,
            )
            print(SCOPE_CHECK_MARKER + json.dumps(receipt))
            print(f"[{receipt['name']}]({receipt['url']})")
            return 0
        receipt = format_doc(
            Google(args.adapter, args.subject),
            args.document_id,
            args.rulebook_id,
            args.name,
            args.parent_id,
            args.section_prefix,
            args.exact_paragraph,
        )
        print(MARKER + json.dumps(receipt))
        print(f"[{receipt['name']}]({receipt['url']})")
    except Exception as error:
        if args.native_transcript and str(error).startswith("UNSUPPORTED native "):
            print(str(error), file=sys.stderr)
            return 1
        if args.verify_only:
            print(
                f"Scoped verification failed: {error or type(error).__name__}. "
                "Nothing was written; the Doc is unchanged.",
                file=sys.stderr,
            )
            return 1
        print(
            f"Native formatting/readback failed: {error or type(error).__name__}. "
            "No verified save receipt. Fix this cause before retrying the same document.",
            file=sys.stderr,
        )
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
