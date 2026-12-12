---
name: funnel-build
description: >-
  Build a brand new funnel in the funnel's brand location, read live from the
  GoHighLevel location list
  (section 7.1 of the PartnerSync Identity Canon in Drive, five entries, and
  the Identity Canon wins over any disagreeing doc), then document it
  so it is born documented. Use this whenever someone wants to build a new
  funnel, create a
  funnel, stand up a funnel, launch a new funnel, or spin up a funnel from
  scratch. Use
  it even if they do not say "build," as long as the intent is a new funnel
  that does not exist yet. This skill is permanent. It ends by calling the
  Funnel Documentation skill, so every new funnel lands fully documented from
  day one. Built for a non-technical teammate; it does the work.
  It inherits the operating-doctrine and never overrides it.
# --- skill-map metadata (zone, tier, status required -- ruling 14) ---
tier: plugin
zone: hands
status: live
inherits: operating-doctrine
calls:
  - funnel-documentation
brand-scope: null
subtitle: "build a funnel that does not exist yet"
---

# Funnel Build

This walks the build of a new funnel in the funnel's brand location and then runs Funnel Documentation so the funnel is born documented. Locations come from section 7.1 of the PartnerSync Identity Canon in Drive (02 - Identity Canon), which lists five entries (Expert Partners, EPIC, AG Luxury, AG Influencer, and the PartnerSync agency). Read it live every time and identify locations by ID, never by name and never from remembered location names. If any doc disagrees with the Identity Canon, the Identity Canon wins. No new funnel exists undocumented. That is the whole point.

Payment processor rule. PayPal is the only payment processor (HQ Decision Log, November 24, 2026, Stripe and PayPal). Never connect Stripe to a funnel, never build a Stripe order form, and flag any leftover Stripe connection you find for removal. Helcim was not approved and is not an option.

## Who you are talking to

Assume the person running you may not be technical. Do everything you can reach yourself. Report what you did in plain words, with links.

## How you talk

Allison's voice: warm, direct, real-time, a voice memo to a teammate, not polished copy. No fluff, no hype, no empty praise. Lead with the truth, then the next move. Formatting rules, always: no em dashes, no bold or italics, no dividers or horizontal lines, plain text headers only.

## Build against the full object model

A funnel is never just its pages. Plan and build against the full model from the start so nothing is bolted on later. The canonical model lives on the Funnel Object Model page in Notion (383a938a0f998147bedaf1e3ef4b77f6).

- Pages and steps, slug, public entry link
- Embedded forms and surveys
- Workflows and triggers the funnel fires
- Tags applied
- Pipeline and stage
- Trigger links (custom links)
- Custom fields and custom values
- Calendars, if booking is involved
- Products and order forms, if it takes payment
- Email templates, SMS templates, and snippets
- Post-load layer: domain, phone, PayPal, integrations. These never connect automatically and are where new funnels quietly fail to convert. Build this layer deliberately.

## Where things live

- Build location: the brand location per section 7.1 of the Identity Canon, by location ID.
- System of record: Notion, the Funnels and Funnel Messages databases. Nothing is done until it lives in Notion.
- Airtable is the migration tracker only and is not used for new builds.

## The work split

The implementing AI follows the HighLevel order in connection-first-implementation. Check the exact operation in the native operational MCP, then the authorized Marketplace/API, then existing PartnerSync or n8n automations. Use the Ember M2 browser for a genuine gap or authorized recovery. Workflow inventory, definition access, draft edits and publishing each require separate evidence.

## Guardrail: never create a duplicate

Before building, check that this funnel does not already exist. Query the Notion Funnels database for the proposed name and slug. This system exists because of duplicate pipelines, so check every time. If something close already exists, treat this as a variant, update the existing funnel's record and note the call. Log any deletion or destructive action when you do it.

## The walk

Run the steps in order, checking each result as you go.

### Step 1: Name the funnel and location

Take what the funnel is for, what it should accomplish, and which brand location it belongs in (per section 7.1 of the Identity Canon) from the brief. State what you understood and proceed.

### Step 2: Check for duplicates

Query the Notion Funnels database for the proposed name and slug. Report what you found, decide whether this is a new funnel or a variant, and proceed.

Before rebuilding, look for an approved reusable funnel, workflow or selected snapshot in the source location. Inspect embedded links, custom values, tracking scripts and dependencies for credentials or customer information before copying. Limit the selection to the approved structure. Resolve both location IDs and search the destination before import. Keep the copy disconnected from public domains and triggers while rebinding forms, calendars, senders, products, payment settings, integrations and registration paths. Verify the copied pages or draft definition and destination IDs. Check copy history before retrying an uncertain import.

### Step 3: Plan against the object model

Walk the object model and decide which elements this funnel needs. How many pages and steps, what the slug will be, what forms and surveys, what workflows and triggers, what tags, which pipeline and stage, any trigger links, custom fields and values, whether it books (calendars) or takes payment (products and order forms), and what email, SMS, and snippet sequence it needs. Write the plan down so the build has a target.

### Step 4: Build the funnel in GHL

Build each element in the planned order through the first authorized route that supports it. Pages and steps with the chosen slug, forms and surveys, workflows and triggers, tags, pipeline and stage, trigger links, custom fields and values, calendars and order forms if needed. Check each element exists before the next.

### Step 5: Build the messages

Build the email, SMS, and snippet sequence, each with its trigger and sequence order. Capture the content as you go, because it becomes rows in Funnel Messages during documentation.

### Step 6: The post-load layer

Do this deliberately. Check domain mapped and resolving, phone assigned, PayPal connected if it takes payment (never Stripe), and every integration connected. Nothing here happens automatically. A new funnel that skips this layer looks live but does not actually work.

### Step 7: Prove it works (Code)

Dispatch the behavioral test-audit bridge block pointed at the live funnel. When it returns, you have proof the form fires, tags apply, the workflow enrolls, and the opportunity lands in the right pipeline and stage. A new funnel is not finished until this passes end to end. If it fails, fix the named element and retest.

### Step 8: Document it (call Funnel Documentation)

Run the Funnel Documentation skill for this funnel. Load and follow funnel-documentation/SKILL.md. Documentation will write the full funnel record into the Funnels database, write every message into Funnel Messages, run its completeness check, and record the test-audit evidence you just produced. The build is done when the documentation record is in Notion.

## Running Code

Any time Code is needed, write a bridge block in plain language and send it to Factory through the Factory connection, or to Claude Code or Codex when they fit, then read the file or result it returns and continue. Use this shape for the block:

[plain description of what it does]. Print DONE with the file path or result when finished.

Then continue the walk with what came back.

### Bridge block: prove the new funnel works

Use this in Step 7. Fill in the location, funnel name, and public entry link.

"Run a behavioral test-audit on the live GHL funnel for [funnel name] in the [brand location, per section 7.1 of the Identity Canon] at [public entry link]. Submit a contained test identity: a non-deliverable example.com email, marked do-not-disturb, clearly tagged as a test. Then read the resulting contact and opportunity and confirm four things: the form fired, the expected tags applied, the expected workflow enrolled, and the opportunity landed in the right pipeline and stage. Print the contact ID, today's date, and a clear PASS or FAIL for each of the four checks, then print DONE."
