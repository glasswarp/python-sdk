# Template: human-in-the-loop (Live View)

Start a desktop session, print the session id for **Console → Sessions → Eye**,
then wait. Use this when a human should supervise (or kill) an agent mid-task.

Glasswarp provides the observable session + kill switch; the agent logic is still
yours.

## Run

```bash
export GLASSWARP_API_KEY=gw_live_sk_REPLACE_WITH_YOUR_KEY
# Optional: HITL_SECONDS=120
python templates/live_view_hitl/main.py
```

End early from the Console kill button, or Ctrl+C locally.
