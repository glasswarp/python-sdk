# Template: observe → think → act → verify

The smallest Glasswarp agent loop. No LLM required — `think` is a few lines of
Python so you can see the shape before wiring a model.

```
observe → think → act → verify  (repeat)
```

## Run

```bash
export GLASSWARP_API_KEY=gw_live_sk_REPLACE_WITH_YOUR_KEY
python templates/observe_think_act/main.py
```

Replace `_think` with a call to Gemini/Claude/your planner when ready. Prefer
`click_target` over raw pixels once you have UIA or SoM targets.
