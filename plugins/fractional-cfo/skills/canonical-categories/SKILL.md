---
name: canonical-categories
description: Read-only translation layer for authorized Mercury, PayPal and business ledger evidence into the QuickBooks canonical business category scheme. Apply before cross-source transaction aggregation, comparison or reporting, and when categories are unmapped or disagree. Enforces business-only source boundaries, equity and reimbursement treatment, duplicate exclusions and unresolved review without modifying the map or books.
disable-model-invocation: false
user-invocable: false
# --- skill-map metadata (zone, tier, status required -- ruling 14) ---
tier: plugin
zone: finance
status: live
inherits: operating-doctrine
calls:
  - entity-separation
brand-scope: null
subtitle: "business-only categories, read-only"
---

# Canonical Categories (Background Skill)

Inherits operating-doctrine and the Fractional CFO project instructions. Apply entity-separation with translation, including when another skill calls this background layer.

## Strictly read-only business scope

One legal entity: **Expert Partners LLC**. Three business lines: **EP, AGRE and AGI**. One HQ Finance department serves the business. Moxie Signature Group is dormant; its website stays live, but it is not a current business line or entity.

Allowed business sources: **Mercury, PayPal and the business ledger only**. **QuickBooks is the current authoritative business ledger** and canonical chart-of-accounts reference. Never read or touch personal accounts or statements, request personal inputs, or use a personal financial snapshot. Authorized business reimbursement evidence is permitted business evidence, not permission to access the owner's accounts.

PayPal is the only business payment processor. Do not connect, authenticate to, configure or build against another processor. Historic mappings already present in the authorized business map can translate historic business ledger rows; they do not authorize another source.

Do not create or change ledger entries, journals, source categories, account mappings, project memory or the category map. Do not connect a source, change an account, move money, migrate data or purchase a system. Return findings and review proposals only. A caller cannot turn this translation layer into a bookkeeping writer.

## The map

Read the existing authorized business `canonical-categories.md` map fresh from project knowledge. QuickBooks remains the canonical chart-of-accounts reference. The map is an input, not a file this skill maintains. If it is absent or incomplete, report the gap and preserve unresolved rows; do not create it or invent mappings. Never require a personal source to complete a row.

## Translation procedure

1. Translate at transaction level before aggregation. Preserve source provenance, legal entity, business line and supported canonical category.
2. Apply the business-side treatment table below before ordinary income/expense mappings. A source label cannot override these rules.
3. One underlying transaction, one reporting event. Match authorized Mercury, PayPal and ledger observations without double counting. A processor payout or internal account movement is not additional revenue on top of the underlying sale.
4. A supported transaction gets one canonical category, with any related balance-sheet effect shown separately. The original personally paid business expense and its later payable settlement are different events, not two expenses.
5. Keep unsupported classifications and line assignments unresolved, outside assigned income/expense totals. Show their amounts and coverage limits separately; do not hide them in other.
6. The eXp commission/revenue-share payee-of-record is unanswered. Flag it for the **existing CPA determination**; do not guess the entity, classification or payee from an account name, deposit or category map.

## Business-side treatment table

| Business event | Reporting treatment | Income/expense totals | Required evidence |
|---|---|---|---|
| Mercury-to-Mercury internal transfer | Internal transfer | Excluded | Matched authorized business transfer evidence |
| Business-to-owner draw/distribution | Equity distribution, never expense | Excluded | Authorized business-side draw/distribution evidence |
| Owner-to-business contribution | Equity contribution, never revenue | Excluded | Authorized business-side contribution evidence |
| Business expense paid personally | Business expense plus due to owner | Expense once | Authorized business reimbursement evidence |
| Reimbursement to owner | Clears due-to-owner payable, no second expense or revenue | Excluded | Authorized business reimbursement evidence linked to the original payable |
| eXp commission/revenue-share with unanswered payee-of-record | Unresolved; existing CPA determination, no guessed entity, classification or payee | Unresolved, excluded pending determination | Existing CPA determination required |
| Unsupported category or missing reimbursement evidence | Unresolved; proposal only | Unresolved, excluded pending evidence | Authorized business evidence required |

The table's income/expense column is for financial-statement totals, not cash-burn exclusions. A supported reimbursement to owner is an actual business operating cash outflow counted once in cash burn when paid, even though it clears a payable and is not a second P&L expense. The original personally paid expense is not a business cash outflow. Match duplicate business-source observations of the payment; never count both the original expense and settlement as cash burn.

Flag personal-pattern charges on business accounts in **Entity Review** using authorized business evidence only. A grocery charge without documented business purpose is suspected, not proven personal use. Keep its classification unresolved pending business-purpose evidence; do not guess from the merchant, automatically classify it as a draw or expense, request personal inputs or inspect personal accounts.

The table classifies reports only; it never authorizes a journal or bookkeeping write.

## Unmapped handling

When a business source category, PayPal plan, product or invoice item has no supported map row:

1. Do not guess, apply a proposal or dump it into other.
2. Put an evidence-based proposal and the missing fact in **Unmapped Categories** at the end of the report.
3. Keep the transaction unresolved and excluded from assigned totals, with its amount and coverage impact visible.
4. Route the proposal to the existing authorized Finance owner for resolution. Do not add it to `canonical-categories.md`, source categories or project memory.

## Conflict rule

QuickBooks wins ordinary financial-statement category conflicts, while Mercury establishes observed cash position. First apply the owner-flow, reimbursement, internal-transfer and unresolved-payee rules above. A miscode in QuickBooks is a discrepancy to flag, not permission to call an equity contribution revenue, a draw expense or a payable settlement another expense.

Flag conflicting or duplicate observations with their business provenance. Match only when evidence supports the same underlying event; otherwise keep the discrepancy unresolved. Explain any differences between cash and financial-statement views without silently substituting one for the other.

## History

Earlier workflows are retained in git history, not as operational instructions.
