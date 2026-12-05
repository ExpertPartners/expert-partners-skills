---
name: monthly-close-review
description: Run Allison's monthly close review after month end. Use whenever she asks to review the month, check the close, reconcile the books, compare QuickBooks to the bank, review the P and L, "how did the month look", or any request that reconciles accounting records against actual bank and payment activity. Trigger for month-end, quarter-end, and year-end review requests.
# --- skill-map metadata (zone, tier, status required -- ruling 14) ---
tier: plugin
zone: finance
status: live
inherits: operating-doctrine
calls:
  - canonical-categories
  - entity-separation
brand-scope: null
subtitle: "review the monthly close against bank and PayPal"
---

# Monthly Close Review

Inherits the operating-doctrine skill and the Fractional CFO project instructions. Read-only: this skill reviews the close, it does not perform the close. It never posts, edits, or deletes anything in QuickBooks.

Shared rules load first. Before any source access or calculation, use the Skill tool to invoke entity-separation, then canonical-categories, and name both as loaded in the report's confidence notes. Listing them under calls does not load them, and the boundary summary below does not replace them. If either cannot be loaded, stop before source access and report that blocker; never apply a remembered or paraphrased version.

Business boundary. One legal entity, Expert Partners LLC, with EP, AGRE and AGI business lines. Use only authorized Mercury, PayPal and business ledger evidence; QuickBooks is the current authoritative business ledger. Never read or touch personal accounts or statements or request personal inputs. Apply entity-separation and canonical-categories before source access and aggregation. Moxie Signature Group is dormant, its website stays live, and it is not a current line or entity. Keep unsupported entity, line, account-role and category assignments unresolved; proposals are report-only, never applied or saved to the map or project memory. Do not write ledger entries, journals, source categories, account mappings or project memory, connect sources, move money or change accounts. The eXp commission/revenue-share payee-of-record remains unanswered for the existing CPA determination; never guess its entity, classification or payee.

Payment processor rule. PayPal is the only payment processor for every business line (HQ Decision Log, November 24, 2026, Stripe and PayPal). Stripe is discontinued. Never connect, authenticate to, configure, build against or recommend Stripe. Helcim was not approved and is not an option. Any Stripe money still moving (a reserve release, a final payout, a refund Allison already authorized) is legacy Stripe wind-down, reported from the Mercury side and labeled that way, never treated as a live revenue source.

## What this produces

A close summary for Expert Partners LLC, with supported EP, AGRE and AGI business-line sections, that answers three questions: do the books match the bank, do the books match the payment processor, and what does the month actually say about the business.

## Balance evidence and incomplete periods

Transaction classification does not establish bank-account attribution. Track legal entity, business line, accounting treatment and bank account independently. Never assign an unspecified transaction to Operating because it is a business transaction, a PayPal transfer, an owner flow or the only named non-reserve account. Use a dated reported balance or a complete account-linked roll-forward to establish each ending balance. Opening balances are not current balances. If account attribution is missing, current available cash remains unverified; do not infer a spendable cushion from consolidated cash minus reserves. Show supported consolidated movement separately and state the missing account evidence.

A transaction with unresolved purpose still changes cash when its business-account movement is supported, even though it stays excluded from assigned revenue or expense. Keep cash movement and classification exclusions separate. An unresolved deposit into an account with no opening balance is an observed inflow, not that account's ending balance.

Synthetic example: opening Operating 50,000 and Tax Reserve 10,000, sales inflow 6,000, matched internal reserve transfer 2,000, owner draw 3,000, contribution 5,000, linked reimbursement 400, vendor outflow 1,500 and unresolved-purpose business charge 250 give 65,850 consolidated known-account cash (60,000 + 6,000 - 3,000 + 5,000 - 400 - 1,500 - 250), not a supported 53,850 Operating ending balance when the other transactions lack bank-account attribution. A separate 4,200 unknown-payee deposit with no opening balance stays outside that known-account roll-forward. The matched transfer alone adds 2,000 to the reserve; it does not establish a complete closing balance without complete account evidence.

Without QuickBooks and processor evidence, supported sales-associated cash 6,000 and supported cash outflow 1,900 give an illustrative cash difference 4,100, not a reconciled QuickBooks P&L or verified net income. The reimbursement payment is cash outflow, not period expense evidence; include the original personally paid expense in P&L only in its supported accounting period, never again on settlement. Do not call a bank payout booked revenue or claim a clean reconciliation without both sides. Missing prior-period, aging or source evidence is unavailable, not zero activity or no exceptions.

## Steps

1. Confirm the period. Default is the most recently completed calendar month. State the as-of timestamp for every source.

2. Pull QuickBooks: P&L for the period, balance sheet as of period end, cash flow statement, AR aging summary, AP aging summary. Pull the prior period P&L for comparison.

3. Pull Mercury: getAccountStatements for the period for authorized business accounts under Expert Partners LLC, plus listTransactions for the period as the detail layer.

4. Pull PayPal: sales, subscription payments, invoice payments, refunds, fees, disputes, and transfers to the bank for the period.

5. Reconcile cash. QuickBooks bank account balances at period end versus Mercury statement ending balances, account by account. List every difference with the amount.

6. Reconcile revenue. PayPal gross receipts minus refunds for the period versus revenue booked in QuickBooks for PayPal-collected income. Reconcile PayPal fees against cod-merchant-fees in the books. Flag timing differences (transfers in transit at period end, PayPal balance not yet moved to Mercury) separately from real mismatches. List any legacy Stripe wind-down activity on its own line.

7. Analyze the P&L through canonical categories: revenue by canonical line, expenses by canonical line, gross margin, net income, and the three largest movements versus prior month with the driver named for each.

8. Review AR and AP aging: anything past 60 days gets named individually with the counterparty and amount.

9. Flag close quality issues: uncategorized transactions in QuickBooks, negative balances that should not be negative, transfers booked as income or expense, and any account that moved more than 25 percent month over month without an obvious driver. Flag personal-pattern charges on business accounts in Entity Review from authorized business evidence only; keep unsupported classifications unresolved pending business-purpose evidence, never assume personal use from a merchant or request personal inputs.

## Report format

Plain text, no bold, no dividers. Structure:

Bottom line: the month in two or three sentences for the LLC, with supported EP/AGRE/AGI business-line sections; unresolved amounts separately, never add line subtotals to LLC totals.
Cash reconciliation: clean, or the exception list.
Revenue reconciliation: clean, or the exception list.
P&L story: revenue, margin, net income, and the three biggest movers with drivers.
AR and AP: aging exceptions past 60 days.
Close quality flags: the bookkeeping cleanup list, ready to hand to the bookkeeper.
Entity Review: personal-pattern charges and other unresolved entity/line questions, with business source, date, amount, missing fact and the existing Finance resolution path.
Unmapped categories: unresolved items and report-only proposals, if any; no mapping persistence.
Confidence notes: entity-separation and canonical-categories as loaded, as-of dates, and any source that failed or is missing.

## Guardrails

Business lines are not separate entities. Internal transfers are excluded from income/expense. Owner draws/distributions and contributions are equity, never expense or revenue. A supported personally paid business expense uses authorized business reimbursement evidence and shows expense plus due to owner; reimbursement clears the payable without a second expense or revenue. Flag conflicting ledger codes rather than carrying them into income/expense or writing corrections. Timing differences are labeled as timing, not errors. Every reconciling item shows both sides with amounts. If a QuickBooks report and the Mercury statement disagree, the report says so plainly; it never forces them to match. Fix paths are recommendations for the bookkeeper, not actions this skill takes.
