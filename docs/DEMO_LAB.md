# Demo Lab

## Test a delivery

Choose a delivery issue and language. Customer unreachable and Hinglish are
selected initially so you can repeat the rescheduling test with a fresh conversation.

- **Start practice chat** opens an isolated, temporary conversation. Use fictional data.
  The courier and PIN checks are simulated. Practice sessions do not appear in the shared inbox or metrics.
- **Start sandbox chat** creates a fresh test shipment and opens the agent's first
  message. Confirming changes can update that sandbox shipment. The timeline remains in Conversations.
- **Active sandbox chats** lists open demo cases the bot can still handle. Returning
  to this view refreshes it automatically. Resolved, suppressed, taken-over and
  handed-off chats remain in Conversations. Nothing is deleted by the inbox filter.
- **Fill missing demo chats** asks the sandbox to create whichever of the five
  predefined issue and language combinations are missing. Existing active matches
  are reused. Use the individual form for other combinations. Refresh only reads.
  The sandbox creation endpoint can return HTTP 500 even when reads work. Use
  practice while it is unavailable. A practice run cannot verify a real TMS action.

## What to verify

Use the same workflow in English, Hinglish, Hindi and Tamil. Check that a corrected
PIN passes serviceability before an address update. Verify that a revised proposal
requires new consent and a lost response never creates a duplicate reattempt.
Compare the action ledger with the shipment timeline before claiming success.
STOP overrides ordinary workflow, suppresses future contact locally and records
any failure to sync the opt-out. Check that no reply triggers at most one reminder
and that replies, takeover and stale schedules suppress later reminders.

## Optional automated checks

The eight walkthroughs in MASTER_SPEC section 12.6 are retained for repeatable
integration checks. The console is for interactive customer replies. Use the
operator-authenticated GET /api/ops/demo/scenarios for scenario IDs and POST
/api/ops/demo/run with a scenario_id for an explicitly authorized test. Seven
scenarios can create and modify sandbox shipments. The timeout fixture runs
locally. The checks cover Hinglish reattempt, Hindi address correction, Tamil
future delivery, COD conversion, refusal, STOP, no reply and ambiguous write.
Inspect the transcript, consent, decision events, tool results and final state.
Keep tokens and customer links private.
