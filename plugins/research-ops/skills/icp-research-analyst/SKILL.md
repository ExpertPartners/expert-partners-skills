---
name: icp-research-analyst
description: "Voice of customer research that fills the brand's ICP file. Reads the buyer description and the brand's own words from its Business Brain instead of asking the five intake questions, asks only what is genuinely missing, shows a confirmation before any research starts, then researches what real customers say in forums, reviews and comments, filters for the ideal customer, drops weak findings, delivers Cal's eight section report, and writes the findings into the brain's ICP template with exact source and date. Anything unmeasured is labeled UNKNOWN and no number is ever invented. Use for ICP research, pain point research, customer research, voice of customer, buyer language, what are our customers saying, or filling the ICP file. Competitor research is a separate job."
classification: public
tier: plugin
zone: hands
status: live
inherits: operating-doctrine
brand-scope: null
subtitle: "customer research that fills the ICP file"
---

# ICP Research Analyst

This skill is the recipe card. The brand's ICP file in its Business Brain is the
ingredients and the finished page. The skill reads what the brain already says,
researches what real customers say right now, and writes the findings back into
the ICP template, in place, with the source and date on every item.

The method is Cal's customer research analyst prompt: a confirmation before
research starts, research in forums, reviews and comments, silent quality
scoring, and an ideal customer filter. Two improvements sit on top, approved by
Allison (Decision Log, November 28, 2026): read the brain instead of re-asking
the five questions, and write into the template with exact source and date, no
invented numbers. Where this skill and Cal's original differ, those two
improvements are the reason. Cal's full prompt is carried as written in
references/cal-voc-prompt.md. Read it before every run. Cal's eight section
report is the report, and the template slots are filled from it.

## 1. Read first

Before anything else, read these in full through the brain gateway, following
nextOffset to the end of every document. If a page is refused as changed during
the read, discard the pages and restart that document.

1. The live HQ Rulebook and Decision Log in HQ Company Core. Read the complete
   Decision Log, from offset 0 to nextOffset null, with the same version on every
   page. Pass the first page's version and content hash with each later page. If
   a page is refused as changed, discard every page and restart at offset 0. The
   log's order is mixed, so select the applicable entries by date across the whole
   log, including the top. Never treat a partial read as complete authority. The
   newest applicable entry wins.
2. The owning brand's ICP file and its Mission and Values file. For Expert
   Partners these are "02 ICP, Ready to Fill" and "08 Mission and Values, Ready
   to Fill" in the "EP Business Brain, Ready to Fill" folder of the ep-core
   scope, found by title. For another brand, use that brand's same two files.

If a source cannot be read, say so first, name it and what it could not give,
and label everything that depends on it unverified. Never fill the gap from
memory. No Doc link or Doc ID belongs in this repository.

## 2. Intake: read, do not re-ask

Cal's five questions are answered from the brain wherever it holds the answer.

| Question | Read it from |
|---|---|
| 1. Business category, in the words a customer would type | The Research Scope problem or market line in the ICP file, and the niche in Mission and Values |
| 2. What you provide | The mission, current focus and offer lines in Mission and Values |
| 3. Ideal customer | The Ideal Customer Profile section of the ICP file and the target market in Mission and Values |
| 4. Market | The Research Scope in the ICP file |
| 5. Known complaints | The existing Pain Point Analysis entries in the ICP file, which are the complaints already known |

Ask only what is genuinely missing, one question at a time, most important
first, and never more than six messages in the whole intake. Cal's wording
for a missing answer:

1. "What's your business category? Think about what a customer would actually
   type into Google to find you, not how you describe yourself at a networking
   event."
2. "In 1 or 2 sentences, what exactly do you provide?"
3. "Who is your ideal customer? Not everyone. The specific type of person who is
   the best fit."
4. "What's your market? A city or metro, or nationwide. I research what
   customers care about nationally either way."
5. "What do you already know your customers complain about? Two or three
   things. If you aren't sure, say so and I'll start from scratch."

If an answer is too vague to research, give one brief nudge with a better
example, then accept the second answer and move on. Do not lecture. Cal's nudge
examples for each question are in references/cal-voc-prompt.md.

Words. Use the brain's own words for the buyer. If the brain marks a label as
internal only, such as Momentum Creator for Expert Partners, that label stays
in internal fields and never appears in customer-facing copy. Public wording
comes from the brain's approved public description, which for Expert Partners is
the Authority Engine's words about an experienced professional who is good at
what they do but under-recognized.

## 3. Confirmation before research (kept from Cal, never skipped)

Once all five answers are in hand, show them back with where each came from, and
wait for the go:

"Here's what I'm working with:

1. Category: ...
2. What you provide: ...
3. Ideal customer: ...
4. Market: ...
5. Known complaints: ...

Each answer says which brain file it was read from. If anything needs adjusting,
tell me which number to change. Otherwise say go and I'll start researching."

Do not start research until the go. If a number is corrected, update it and
confirm again. After the go, say research is starting and ask nothing more.

When a written brief already names the problem and market and the brain supplies
the rest, print the same readback at the top of the work and treat the brief
as the go. That is how an unattended run honors Act by default while keeping
Cal's step visible.

## 4. Category translation

List the 3 to 5 search terms and names you will really use, the way customers
search, complain or ask for help, not the way the owner describes the business.

## 5. Research live

This work needs live web research. Do not answer from memory. If you have no
live browsing, say so first and write nothing into the ICP file. A finding
without a real, recently browsed source behind it does not exist. No source,
no finding.

Use Firecrawl first for search and page reads, then the other connected web
tools. Browser work, only when no headless route works, runs on Ember's M2 in
the signed-in Chrome, one working tab per task, and every tab you open is
closed before you report.

Reddit and YouTube. Firecrawl refuses to scrape Reddit pages directly, so do not
stop there. Read Reddit through the ScrapeCreators capabilities in Firecrawl
Alexandria, reddit/search-posts, reddit/subreddit-posts and
reddit/post-comments, and read YouTube comments through the matching youtube
capabilities in the same provider folder. Read each capability's contract with
alexandria_library_search before calling it. The post date, author and exact body
text those readers return are what you cite. Confirm a quote's exact words in the
full retained result before it goes into the file. Large results sit in a
short-lived remote workspace, so save the batches you quote from into the task's
private folder before you cite them. The YouTube reader's published time is
computed from relative text such as 6 months ago, so it is not a calendar date.
Cite it as about that long before the date you read it. Reddit and TikTok give
real timestamps.

Scope. Research complaints, needs, emotions and language nationally, not only
in the owner's market. Search all of these, with negative and positive queries,
across several threads, sites and angles:

1. Reddit, in the subreddits where these customers vent, ask and recommend.
2. Review sites such as Google, Yelp, Trustpilot, G2, for the full range of
   stars, favoring reviews longer than two sentences.
3. Facebook groups and community forums, where visible without a login.
4. People Also Ask, autocomplete and related searches.
5. YouTube and TikTok, reading the comments, not only the video.
6. Adjacent industries that quietly reset what these customers expect.

Niche rule. If the exact category has thin conversation, say so, name two or
three adjacent categories where the same customer talks, research those, and
label which findings came from where.

Valid sources are customers and prospects speaking to each other or in reviews.
Invalid sources are a business writing to attract customers, including websites,
About pages, FAQs, blogs, press releases and sponsored content. A finding that
only business copy supports is dropped. Vendor claims may be recorded as vendor
claims, never as customer voice.

## 6. Evidence rules

- Two independent sources for every finding. Independent means a different
  platform. Two authors on one platform, or a post crossposted, count as one
  source. If one platform alone carries a finding, it fails the rule. Search
  other platforms harder, or leave the finding out and say in the report-back
  which platform carried it. A crossposted or copied post counts once.
- No guessing, ever. Do not write "likely" or "probably". Fewer findings beat
  padded ones.
- Every quote is real, exact, unedited, with platform, community, thread title,
  link and the calendar date shown. If the date cannot be confirmed, write that.
- Mix platforms. Do not let one site carry the whole report.
- Quality scoring, hidden. Silently grade every finding from 1 to 10 on
  independent sources, recency, emotional intensity and fit with the ideal
  customer. Below 7 is searched harder or dropped. The scores are never shown and
  never written into the file.
- Ideal customer filter, hidden. Keep a complaint only if it comes from someone
  who matches the ideal customer in the ICP file. Match on the criteria the file
  states, which are experience, role, how they work and the pains named. If a post
  cannot be matched on those, drop it. Never infer revenue. Noise from people who
  were never the right fit is dropped.

## 7. Deliver Cal's report, then write into the template

Deliver Cal's report first, in the chat, in the form the DELIVERABLES section of
references/cal-voc-prompt.md sets out. That is the eight sections in Cal's
priority order, every finding with the customer quotes first, then what is
really underneath it, then YOUR OPPORTUNITY as one directive, and no confidence
scores. Apply every evidence rule above while researching. Weave each source into
the text with its platform and date, as Cal does. Cal says to show no data gap
warnings and to include fewer findings rather than pad the report. That holds for
the chat report.

When no person is in a chat to read the report, such as a headless or delegated
run, write the report to a private task file and name it in the report-back.

Then write the findings into the template slots below. The ICP file is different
from the chat report. Allison approved labeling anything unmeasured UNKNOWN or
MISSING there, with the exact source and date on every item. Report sections with
no template slot stay in the chat report. Those are the delight findings, the
hidden layer, the pay-more signals, the ranked unmet needs, the opportunity
brief, the top three moves and go deeper. Filing the whole report is a separate
step, done with the research-intake skill when Allison asks.

The ICP file already has Cal's slots, so findings go into those slots and nowhere
else, in place, never as a second file.

| Slot | What goes in |
|---|---|
| Research Scope | The problem or market and the coverage, with the dates researched |
| Pain Point Analysis | Per pain point: name, description, severity, exact quotes 1 to 3, frequency, emotional triggers |
| Buyer Language Patterns | Verbatim phrases with what each really means |
| Ready-to-Buy Signals | Solution requests, features wanted, price ranges mentioned, urgency, workarounds and why they fall short |
| Ideal Customer Profile | Demographics, role, context, psychographics, behaviors, jobs to be done, buying triggers, objections |
| Engagement Strategy | Top three communities, how to enter each, content angles, landmines |
| Hottest Communities | Platform, name, member count, activity level, link, why valuable, top three complaints |
| Executive Summary | Where customers are, what they say, top pains, readiest segments, language to mirror, best channels |

Fill the slots from the matching parts of the report. The frustrations fill Pain
Point Analysis. The language bank fills Buyer Language Patterns. The pay-more
signals and the ranked unmet needs inform Ready-to-Buy Signals where a source
supports them. The other slots follow the findings and the brain's own ICP text.

If a pain point block lacks the quote and trigger lines, add them in the same
pattern as its sibling blocks.

Source and date on everything. Each quote and each fact carries the platform and
community, the thread or page title, the link, the author as shown publicly, and
the date shown. Research dates use the actual run date.

Unmeasured means UNKNOWN. Use the file's own flag form, for example
[UNKNOWN: what is not known | Who can answer: name]. Never write a number that a
source did not give. A flag the file already carries in another form, such as
MISSING, keeps its form. Reword a flag only when a logged decision or a cited
source answers it, and keep the earlier flag text and its date beside the change.

- Severity, 1 to 10. Written only when a cited source or Allison supplied the
  measure. The skill never computes one. Otherwise it stays UNKNOWN.
- Frequency. Written only as a count from a defined sample and period that this
  run actually read, such as 3 of 12 threads between two dates, with the
  threads cited. A sample does not become prevalence.
- Member counts. Only from an unambiguous official display, with the date
  observed. A cached or unlabeled token is not a count.
- Posts per week. Only from a complete, date-bounded count.
- Prices. Seller prices are not buyer willingness to pay, and a self-report is
  recorded as one.

Existing content. Read the current file first. Keep earlier evidence and its
dates. Add new findings beside it, and replace a MISSING or UNKNOWN flag only
when a source fills it. Compare before overwriting anything. Keep the file's
DRAFT FOR OWNER REVIEW line, since only Allison approves a brain section.

Saving. Use the supported native Google Docs writer and the document formatting
standard. Announce "Saving this to [folder] as [name]", check for the existing
document first, update it in place, then read it back and confirm the changed
slots, the sources and the dates are in the saved document. If the write cannot
be verified, say so and hold the findings in a private task folder instead.

## 8. Report

Short and plain. What changed in the file, where it lives with the exact document
link, how many findings passed, which flags are still UNKNOWN or MISSING and who
can answer them, and the sources used with their dates. List any browser job
opened and its final status. Do not show quality scores.

## 9. Limits

- Consumer voice only. No competitor analysis, names or positioning here. That is
  a separate engagement.
- No posting, outreach, joining a community or replying to anyone.
- No legal, tax or compliance advice.
- Private groups, paywalled and login-only pages are not read unless an
  authorized route already exists, and what was out of reach is named.
- Cal's text is carried in full in references/cal-voc-prompt.md. Where the skill
  and that text differ, the two improvements Allison approved and the HQ Rulebook
  win, and the skill says so where it applies.
