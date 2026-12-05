---
name: runway-and-burn
description: Compute burn rate, runway, and revenue sensitivity for Allison's businesses. Use whenever she asks about runway, burn, "how long can we go", cash cushion, sustainability, whether she can afford something, hiring affordability, what happens if revenue drops, or any forward-looking cash question. Trigger for scenario and what-if questions about cash, not just the literal words burn or runway.
# --- skill-map metadata (zone, tier, status required -- ruling 14) ---
tier: plugin
zone: finance
status: live
inherits: operating-doctrine
calls:
  - canonical-categories
  - entity-separation
brand-scope: null
subtitle: "burn, runway, and revenue sensitivity"
---

# Runway and Burn

Inherits the operating-doctrine skill and the Fractional CFO project instructions. Read-only. All computation in code with the work shown.

Shared rules load first. Before any source access or calculation, use the Skill tool to invoke entity-separation, then canonical-categories, and name both as loaded in the report's confidence notes. Listing them under calls does not load them, and the boundary summary below does not replace them. If either cannot be loaded, stop before source access and report that blocker; never apply a remembered or paraphrased version.

Business boundary. One legal entity, Expert Partners LLC, with EP, AGRE and AGI business lines. Use only authorized Mercury, PayPal and business ledger evidence; QuickBooks is the current authoritative business ledger. Never read or touch personal accounts or statements or request personal inputs. Apply entity-separation and canonical-categories before source access and aggregation. Moxie Signature Group is dormant, its website stays live, and it is not a current line or entity. Keep unsupported entity, line, account-role and category assignments unresolved; proposals are report-only, never applied or saved to the map or project memory. Do not write ledger entries, journals, source categories, account mappings or project memory, connect sources, move money or change accounts. The eXp commission/revenue-share payee-of-record remains unanswered for the existing CPA determination; never guess its entity, classification or payee.

Payment processor rule. PayPal is the only payment processor for every business line (HQ Decision Log, November 24, 2026, Stripe and PayPal). Stripe is discontinued. Never connect, authenticate to, configure, build against or recommend Stripe. Helcim was not approved and is not an option. Any Stripe money still moving (a reserve release, a final payout, a refund Allison already authorized) is legacy Stripe wind-down, reported from the Mercury side and labeled that way, never treated as a live revenue source.

## What this produces

For Expert Partners LLC, with supported EP, AGRE and AGI business-line sections: net monthly burn or surplus, months of runway at current trajectory, and a sensitivity table showing how runway moves when revenue moves. Do not imply each line is a separate legal entity or allocate shared cash without evidence.

## Definitions (use these exactly)

Gross burn: supported monthly operating cash outflows through canonical categories, excluding internal transfers and equity draws/distributions. Include supported owner-reimbursement cash outflows once, when the business pays them; clearing a payable does not exclude actual cash from gross burn. Exclude the original personally paid expense from business cash burn because it did not leave a business account. Never add its P&L recognition to the later reimbursement cash outflow.
Net burn: gross burn minus supported monthly operating cash inflows, excluding internal transfers and equity contributions. Negative net burn means the business is cash flow positive; say surplus, not negative burn.
Runway: current available cash divided by net burn, in months. If net burn is a surplus, runway is not the framing; report the monthly surplus and cushion instead.
Available cash: Mercury operating balances. Treasury balances get shown separately with a note on liquidity timing. Tax reserve balances are excluded from available cash and shown separately; spending the tax reserve is not runway.

## Balance evidence and incomplete periods

Transaction classification does not establish bank-account attribution. Track legal entity, business line, accounting treatment and bank account independently. Never assign an unspecified transaction to Operating because it is a business transaction, a PayPal transfer, an owner flow or the only named non-reserve account. Use a dated reported balance or a complete account-linked roll-forward to establish each ending balance. Opening balances are not current balances. If account attribution is missing, current available cash remains unverified; do not infer a spendable cushion or numeric runway from consolidated cash minus reserves. Show supported consolidated movement separately and state the missing account evidence.

A transaction with unresolved purpose still changes cash when its business-account movement is supported, even though it stays excluded from assigned revenue, expense or burn. Keep cash movement and classification exclusions separate. An unresolved deposit into an account with no opening balance is an observed inflow, not that account's ending balance.

Synthetic example: opening Operating 50,000 and Tax Reserve 10,000, sales inflow 6,000, matched internal reserve transfer 2,000, owner draw 3,000, contribution 5,000, linked reimbursement 400, vendor outflow 1,500 and unresolved-purpose business charge 250 give 65,850 consolidated known-account cash (60,000 + 6,000 - 3,000 + 5,000 - 400 - 1,500 - 250), not a supported 53,850 Operating ending balance when the other transactions lack bank-account attribution. A separate 4,200 unknown-payee deposit with no opening balance stays outside that known-account roll-forward. The matched transfer alone adds 2,000 to the reserve; it does not establish a complete closing balance without complete account evidence.

With only one period, report supported period operating inflow 6,000 and cash burn 1,900, yielding period surplus 4,100, not trailing monthly burn. That is not a reconciled QuickBooks P&L or verified net income. Missing history, ledger, aging or MRR evidence is unavailable, not zero activity or a clean reconciliation. Sensitivity may show explicitly labeled period-only scenarios, but no trailing runway or current cushion is established.

## Steps

1. Pull authorized Mercury business balances under Expert Partners LLC. Tag operating, treasury or tax reserve only from documented business account-purpose evidence. If an account's role is ambiguous, keep it unresolved, show the balance separately and exclude it from assigned available cash. Report the coverage gap and an evidence-based proposal; do not guess, apply a proposal or record a tag in project memory.

2. Compute trailing burn from Mercury transactions: 3-month and 6-month trailing averages of inflows and outflows through canonical categories, transfers excluded. Include supported owner reimbursements in the window of actual payment, even if the original expense was recognized before the window. An unpaid due-to-owner payable adds no historical cash burn; show it separately as a future cash commitment. Deduplicate Mercury and ledger observations of the same payment. An unmatched owner payment remains unresolved, not an assumed reimbursement or draw. Show both windows; if they diverge more than 20 percent, name what changed. Legacy Stripe wind-down inflows (reserve releases, final payouts) are one-time and stay out of the trailing revenue run rate.

3. Cross-check against QuickBooks: trailing P&L expense average versus Mercury outflow average. Keep a supported personally paid expense in P&L once, and its reimbursement in cash burn once at payment. Material divergence usually means timing (annual prepays, credit card float, owner reimbursements) or booking issues; name which. For example, a supported 400 software expense paid personally plus its 400 Mercury reimbursement means P&L expense 400 and cash burn 400, not cash burn 0 or 800. If unpaid, cash burn is 0 and due to owner is 400. If paid in a later period, that later period has cash burn 400 and no second P&L expense.

4. Identify lumpy items: annual renewals, event production spikes, quarterly tax payments. Separate baseline burn from lumpy burn and show both.

5. Compute runway: available cash divided by net burn, using the 3-month trailing figure as primary and 6-month as the check.

6. Sensitivity table: runway at revenue of minus 30 percent, minus 15 percent, current, plus 15 percent, and plus 30 percent, holding expenses flat. Then one line on what expense flex exists (the largest discretionary canonical categories) if revenue drops.

7. PayPal forward signal: current active PayPal subscription MRR (coaching and any other recurring plans) and its 3-month trend, as the leading indicator on the revenue side of the model.

## Report format

Plain text, no bold, no dividers. Structure:

Bottom line: LLC runway or surplus, with supported EP/AGRE/AGI business-line sections.
The numbers: available cash, tax reserve (separate), treasury (separate), gross burn and net burn for the LLC and supported lines; unresolved balances and amounts separately, never add line subtotals to LLC totals.
Sensitivity: the five-scenario table.
What moves it: lumpy items ahead, MRR trend, and the biggest single lever.
Confidence notes: entity-separation and canonical-categories as loaded, as-of dates, and any divergence between the 3-month and 6-month views.
Entity Review: personal-pattern charges on business accounts flagged from authorized business evidence only, with business source, date, amount, missing business-purpose evidence and the existing Finance resolution path. A merchant name is not proof; keep unsupported classifications unresolved, without personal inputs or account access.

## Guardrails

Business lines are not separate entities. Owner draws/distributions and contributions are equity, never expense or revenue. A supported personally paid business expense uses authorized business reimbursement evidence and shows expense plus due to owner; reimbursement clears the payable without a second expense or revenue. Show equity funding and distributions separately from operating burn. Itemize supported owner-reimbursement cash within gross burn, not outside it; distinguish cash settlement timing from P&L recognition. Never count the tax reserve as spendable. Never present a single-point runway number without the sensitivity table. Projections are trailing-average extrapolations, and the report says so; this skill does not predict revenue, it shows what current trajectory implies.
