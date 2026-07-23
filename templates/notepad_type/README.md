# Template: type into Notepad (UIA)

Launch Notepad on the rig, find the edit surface via **UIA targets**, click it,
type. No pixel guessing.

Shows why structure beats a VNC framebuffer: the host returns real Win32
controls; native input lands in the real edit field.

## Run

```bash
export GLASSWARP_API_KEY=gw_live_sk_REPLACE_WITH_YOUR_KEY
python templates/notepad_type/main.py
```

Optional: `DEMO_TEXT=...` `NOTEPAD_PATH=C:\Windows\System32\notepad.exe`
