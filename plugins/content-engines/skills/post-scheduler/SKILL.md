---
name: post-scheduler
description: "Publish, schedule, list, reschedule, or delete social posts through Blotato. Use when approved content is ready to go out or when managing the calendar. Before scheduling, verify the exact post, destination account and future publish time."
# --- skill-map metadata (zone, tier, status required -- ruling 14) ---
# Imported verbatim 2026-10-13 from the claude.ai Organization library (hand upload) so it syncs from the marketplace.
tier: plugin
zone: content
status: live
inherits: operating-doctrine
brand-scope: null
subtitle: "publish and schedule posts through Blotato"
---

# Post Scheduler

Schedule or publish authorized posts through Blotato, then report verified results with links.

## Timing rule, read this first

Blotato publishes immediately when a create-post call has no valid scheduling field. Its documentation gives different outcomes for a next-free-slot request when no slot is available, so look up the slot before submitting the post.

- For scheduled posts, send the verified future `scheduledTime` on every create-post call.
- To use the next free slot, look up a slot and pass its exact timestamp. If there is no verified time in the authorized release window, keep the post in draft.
- Omit the scheduling field only when the brief explicitly authorizes publishing the exact post now.

## Step 1: Confirm quality and release authority

If the post grader has not cleared the draft, run the grader first. Before a publishing write, verify the exact final copy, media, brand, destinations and timing are covered by the current brief or an existing release record. A grader pass checks quality. Keep drafts and test content without release authority in draft. Reuse authorization already recorded for the post.

## Step 2: Pre-publish gate

Re-check the gate one last time on the exact final text, per platform:

- Zero em dashes, no bold, no italics, digits not spelled.
- No hashtags except Instagram and TikTok.
- No banned phrases, no hype, no urgency.
- Spelling locks intact: eXp, eXcelerate, Don, Nicole Rouseau, Allison Gaddy, Expert Partners, EPIC, Free Agent Movement, @theallisongaddy.
- Under the platform character limit.
- Media URLs resolve, if media is attached.

If anything fails, fix it and re-run the gate, or send it back to the grader.

## Step 3: Get accounts and targets

Start with `blotato_list_accounts` on the credential that belongs to the post's founder or brand. Match the live `accountId` and, where applicable, the exact Page or location to the approved destination. Resolve Pages and locations under that same account. Hold the post if the connector returns another founder's account or if the destination is ambiguous.
If the account lookup fails or a destination cannot be verified, hold the post for that destination and record the reason.

Platform target requirements verified against the Blotato API:

- Facebook requires target.pageId from the subaccounts endpoint.
- Google Business Profile uses `googlebusiness` and requires the exact connected location. Get its full `accounts/.../locations/...` ID from `blotato_list_accounts` with `platform: googlebusiness` or REST `GET /v2/users/me/accounts/{accountId}/subaccounts`. Check the business name and the relevance of the post to that location. For a standard update, use nonempty text up to 1,500 characters and at most one JPEG or PNG. Use the current [Blotato Google Business Profile guide](https://help.blotato.com/platform-publishing/platforms/googlebusiness) for events, offers, calls to action and media limits.
- LinkedIn pageId is optional, omit for personal profile. For a carousel, pass 2 to 10 image URLs in mediaUrls and Blotato builds the document carousel.
- Instagram mediaType is reel or story, default reel. Carousels do not support collaborators.
- TikTok requires privacyLevel, disabledComments, disabledDuet, disabledStitch, isBrandedContent, isYourBrand, isAiGenerated. Take these from her saved defaults for the account, and ask once only if none exist.
- Pinterest requires target.boardId from blotato_list_pinterest_boards.
- YouTube requires title, privacyStatus, shouldNotifySubscribers.
- content.platform and target.targetType must match.
- mediaUrls is required. Pass an empty array for text-only posts.

For Google Business Profile, use `blotato_create_post` on the verified connection with `accountId`, `platform: googlebusiness`, `locationId`, `text`, `mediaUrls` and the exact `scheduledTime` for a scheduled post. If the installed n8n Post action does not expose Google Business Profile, use the existing authenticated Blotato MCP or REST route for that founder. For REST, put `locationId` in `post.target`, set both `post.content.platform` and `post.target.targetType` to `googlebusiness`, and keep `scheduledTime` at the request root. Apply the same approval and scheduling checks before any write on either route.

## Step 4: Choose the timing, three ways

1. Post now. Only with explicit "post now." No scheduling field.
2. Specific time. Pass a future `scheduledTime` as an ISO 8601 timestamp with offset at the root of the request, alongside `post`.
3. Next free slot. Read the next available time for the specific platform and account, confirm it is in the authorized release window, then pass it as `scheduledTime`. If the slot lookup fails, yields no slot or returns a time outside that window, keep the post in draft.

## Step 5: Cross posting

To send one piece to multiple platforms, adapt the text per platform first if needed (a tweet is not a LinkedIn post), re-run the gate on each adapted version, then create one post per account. Confirm the lane is consistent across every target.

## Step 6: Calendar management

- List upcoming: blotato_list_schedules. If the payload is large, grab the most recent and tell Allison the total count.
- Reschedule: get the schedule first, edit the returned object in place, then update it whole. To move to the next free slot, get next-available first, then set that time. Never create a new post when rescheduling, that makes duplicates.
- Delete: delete the post she named, then report what was removed.
- Bulk shifts, like a delayed launch: reschedule each post in the set. Report what moved and where.

## Step 7: Verify and report

After scheduling, read back the submission and verify the destination and queued publish time. After publishing, verify the published status and public URL. Reconcile an uncertain submission using its identifier before creating another post. Report any provider error and leave the delivery unconfirmed until Blotato verifies it.
