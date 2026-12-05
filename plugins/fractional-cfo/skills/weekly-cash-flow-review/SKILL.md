---
name: weekly-cash-flow-review
description: Run Allison's weekly cash flow review across Mercury and PayPal. Use whenever she asks for a cash flow review, weekly money check, "where's my cash", "how did this week look", what came in and went out, or any request to review recent business cash movement. Also use when she asks about anomalies, large transactions, or week-over-week comparison. Trigger even without the word "weekly" when the intent is reviewing recent cash activity.
# --- skill-map metadata (zone, tier, status required -- ruling 14) ---
tier: plugin
zone: finance
status: live
inherits: operating-doctrine
calls:
  - canonical-categories
  - entity-separation
brand-scope: null
subtitle: "weekly business cash in and out, by line"
---

# Weekly Cash Flow Review

Inherits the operating-doctrine skill and the Fractional CFO project instructions. Read-only. All math in code, never eyeballed.

Shared rules load first. Before any source access or calculation, use the Skill tool to invoke entity-separation, then canonical-categories, and name both as loaded in the report's confidence notes. Listing them under calls does not load them, and the boundary summary below does not replace them. If either cannot be loaded, stop before source access and report that blocker; never apply a remembered or paraphrased version.

Business boundary. One legal entity, Expert Partners LLC, with EP, AGRE and AGI business lines. Use only authorized Mercury, PayPal and business ledger evidence; QuickBooks is the current authoritative business ledger. Never read or touch personal accounts or statements or request personal inputs. Apply entity-separation and canonical-categories before source access and aggregation. Moxie Signature Group is dormant, its website stays live, and it is not a current line or entity. Keep unsupported entity, line, account-role and category assignments unresolved; proposals are report-only, never applied or saved to the map or project memory. Do not write ledger entries, journals, source categories, account mappings or project memory, connect sources, move money or change accounts. The eXp commission/revenue-share payee-of-record remains unanswered for the existing CPA determination; never guess its entity, classification or payee.

Payment processor rule. PayPal is the only payment processor for every business line (HQ Decision Log, November 24, 2026, Stripe and PayPal). Stripe is discontinued. Never connect, authenticate to, configure, build against or recommend Stripe. Helcim was not approved and is not an option. Any Stripe money still moving (a reserve release, a final payout, a refund Allison already authorized) is legacy Stripe wind-down, reported from the Mercury side and labeled that way, never treated as a live revenue source.

## What this produces

One report: bottom line first, then inflows, outflows, anomalies, and week-over-week movement for Expert Partners LLC, with supported EP, AGRE and AGI business-line sections.

## Steps

1. State the window. Default is the last 7 full days; extend to 14 if she asks or if the prior review is more than a week old. State the as-of timestamp.

2. Pull Mercury. Use listTransactions for authorized business accounts under Expert Partners LLC for the window, with auto-pagination until complete. Pull current balances via getAccounts.

3. Pull PayPal. Read transactions (sales, subscription payments, invoice payments, refunds, fees and transfers to the bank) and open disputes for the window through the PayPal connector. Note PayPal balance transfers that have been initiated but not yet landed in Mercury.

4. Translate. Map supported transactions through canonical-categories before aggregating. Keep unmapped items unresolved in the Unmapped Categories section, with proposals only and no map changes.

5. Compute in an analysis artifact: LLC cash movement, supported EP/AGRE/AGI line inflows and outflows, ending balances per business account, top 5 largest transactions each direction, and week-over-week delta against the prior period. Show internal transfers, equity flows and supported payable settlements separately from income/expense; exclude them from income/expense totals without hiding their cash effect. Show unresolved amounts separately.

6. Flag anomalies:
   - Any single transaction over 2,500 dollars not seen in the prior 8 weeks
   - Any recurring charge that changed amount by more than 15 percent
   - Any new counterparty receiving money
   - Duplicate-looking charges (same counterparty, same amount, within 3 days)
   - Any dispute or refund, individually listed
   - Internal transfers that do not net to zero
   - Personal-pattern charges on business accounts, flagged in Entity Review from authorized business evidence only; keep unsupported classifications unresolved pending business-purpose evidence, never assume personal use from a merchant or request personal inputs
   - Any Stripe deposit or debit in Mercury, listed as legacy Stripe wind-down

7. Reconcile PayPal to Mercury at the transfer level: every PayPal transfer to the bank in the window should appear as a Mercury deposit. List any transfer older than 3 business days that has not landed.

## Report format

Plain text, no bold, no dividers. Structure:

Bottom line: one or two sentences on cash position and the single most important thing this week.
Expert Partners LLC: inflows, outflows, net, ending cash, notable items.
EP, AGRE and AGI business lines: supported line inflows, outflows, net and notable items, inside the LLC report; never add line subtotals to LLC totals.
Anomalies and flags: the list from step 6, with the evidence.
Entity Review: personal-pattern charges and other unresolved entity/line questions, with business source, date, amount, missing fact and the existing Finance resolution path.
PayPal transfer reconciliation: clean or listed exceptions.
Unmapped categories: unresolved items and report-only proposals, if any; no mapping persistence.
Week over week: the delta and what drove it.
Confidence notes: entity-separation and canonical-categories as loaded, as-of dates, and any source that failed or is missing.

## Guardrails

Business lines are not separate entities. Never count internal transfers as inflow or outflow. Owner draws/distributions and contributions are equity, never expense or revenue. A supported personally paid business expense uses authorized business reimbursement evidence and shows expense plus due to owner; reimbursement clears the payable without a second expense or revenue. Every figure carries source and as-of date. If Mercury or PayPal fails mid-pull, report what completed and name what is missing rather than estimating. Never reach for Stripe as a substitute source.
