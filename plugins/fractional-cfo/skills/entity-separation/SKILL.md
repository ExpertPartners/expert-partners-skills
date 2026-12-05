---
name: entity-separation
description: Read-only business classification rules for Expert Partners LLC and its EP, AGRE and AGI business lines. Apply in financial reporting, owner-flow reviews and questions about which business line a transaction belongs to. Uses only authorized Mercury, PayPal and business ledger evidence; never personal accounts or statements. Keeps legal entity, business line, equity flows and unresolved payee questions distinct without changing the books.
# --- skill-map metadata (zone, tier, status required -- ruling 14) ---
tier: plugin
zone: finance
status: live
inherits: operating-doctrine
brand-scope: null
subtitle: "one legal entity, three business lines, read-only"
---

# Entity Separation

Inherits operating-doctrine and the Fractional CFO project instructions. Apply these rules alongside canonical-categories, including when called by another financial skill.

## Business boundary

One legal entity: **Expert Partners LLC**. Three business lines: **EP, AGRE and AGI**. One HQ Finance department serves the business. A business line is not a separate legal entity. Report LLC totals and supported line profitability separately; do not add the line subtotals to the LLC total.

Moxie Signature Group is dormant. Its website stays live, but it is not a current business line or entity for these reports. A historic account or merchant label does not reactivate it.

## Strictly read-only

Allowed business sources: **Mercury, PayPal and the business ledger only**. **QuickBooks is the current authoritative business ledger**. Use existing authorized business access only. Never read or touch personal accounts or statements, request personal inputs, or use a personal financial snapshot. A private whole-life view is outside this skill.

Do not create or change ledger entries, journals, source categories, account mappings, project memory or the category map. Do not connect a source, change an account, move money, migrate data or purchase a system. Return findings and review proposals only. A caller's request to clean up the books does not authorize writes through this skill.

## Entity and line assignment

1. Confirm the business legal entity from authorized business evidence. All Mercury business accounts sit legally under Expert Partners LLC; account names do not create entities.
2. Assign EP, AGRE or AGI only from supported business ledger, product, invoice or documented account-purpose evidence. Keep legal entity and business line as separate fields.
3. PayPal is the business payment processor. Use documented product or invoice mappings, not a new processor connection or a guessed brand assignment.
4. An account name such as real estate or revenue share can help locate evidence, but does not settle the line, legal payee or accounting treatment.
5. The eXp commission/revenue-share payee-of-record is unanswered. Flag it for the **existing CPA determination**. Do not guess the entity, classification or payee, even when a deposit sits in Mercury or a legacy account name suggests an answer.
6. Keep an unsupported entity or line **unresolved**. Exclude unresolved rows from assigned-line totals, show their amounts separately and disclose the resulting coverage gap. Do not apply a proposed assignment or save it as a recurring mapping.

## Owner flows and duplicate prevention

Apply canonical-categories before income or expense aggregation:

- **Mercury-to-Mercury internal transfer**: excluded from income and expense. Match both sides using business evidence; do not count account movement as new revenue or cost.
- **Business-to-owner draw/distribution**: equity, never expense.
- **Owner-to-business contribution**: equity, never revenue.
- **Business expense paid personally**: use **authorized business reimbursement evidence**, not personal statements. Report the supported business expense plus **due to owner**. Missing evidence stays unresolved, not an inferred expense.
- **Reimbursement to owner**: clears the supported payable; **no second expense or revenue**. Link it to the supported original reimbursement item. An unmatched payment stays unresolved rather than being assumed to be a draw or a new expense.

These are report classifications, not instructions to post entries. If QuickBooks miscodes an owner draw as an expense or a contribution as revenue, flag the discrepancy; do not let the existing code override these exclusions or silently change it.

## Business-side review mode

For a requested cleanliness review, use the requested period (trailing 90 days if none is given) and only the allowed authorized business evidence:

1. Review business transactions and supported ledger classifications, matching internal transfers and duplicate processor/ledger observations.
2. Check owner draws, contributions and reimbursements from the business side only. Flag personal-pattern charges on business accounts in **Entity Review** using authorized business evidence only. For example, a grocery charge with no documented business purpose is a suspected personal-pattern charge, not a proven personal expense. A merchant name alone does not prove personal use or business purpose. Keep the charge unresolved pending business-purpose evidence; do not automatically classify it as a draw or expense, request personal inputs or inspect personal accounts.
3. Place unsupported mappings, missing reimbursement evidence, mismatches and the unresolved eXp payee question in **Entity Review**. Include business source, date, amount, evidence, missing fact and the existing Finance/CPA resolution path.
4. Report legal-entity totals, supported EP/AGRE/AGI totals, equity and internal-transfer exclusions, payable settlements and unresolved amounts separately. State source coverage and limitations.
5. Propose corrections for the existing authorized bookkeeping owner. Do not apply them, write the books or persist mappings.

## History

Earlier workflows are retained in git history, not as operational instructions.
