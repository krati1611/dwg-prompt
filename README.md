# DWG → Marketing Prompt

Upload an architectural `.dwg`; get a render-ready marketing prompt built from
the drawing's room labels and `X SQM` area labels. Image generation is a future
step (the seam is marked in `webapp/app.py` as `GENERATION_ENABLED`).

## Requirements
- Python 3.10+
- LibreDWG `dwgread` on PATH (DWG → JSON). On Debian/Ubuntu: build LibreDWG, or
  install a package that provides `dwgread`.
- Python deps in `requirements.txt`.

## Setup
```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements.txt
```

## Run locally
```bash
.venv/bin/uvicorn app:app --app-dir webapp --host 127.0.0.1 --port 8077
# open http://127.0.0.1:8077
```

## Share publicly (optional, no account)
```bash
cloudflared tunnel --url http://127.0.0.1:8077
# prints a https://<random>.trycloudflare.com URL
```

## Files
- `webapp/app.py` — FastAPI upload UI (form, /generate, /health, /download).
- `webapp/extract.py` — DWG → dwgread JSON → rooms/areas/project (memory-safe,
  line-by-line scan; no full json.load).
- `webapp/prompt.py` — extraction → facts → prompt, with a default style preset.

## How it works
1. `dwgread -O JSON` converts the uploaded DWG to JSON.
2. `extract.py` scans the JSON line-by-line, pulling TEXT/MTEXT values, cleaning
   AutoCAD format codes, and parsing room names + `X.XX SQM` area labels.
3. `prompt.py` turns that into a plain-English facts block, then a prompt.

## Notes
- Tested on a 26-sheet boutique-hotel set ("FH NY"): correctly extracts project
  name, ~50 m² villa total, and rooms (Storage, Hall, Bathroom, Bedroom,
  Terrace/Pool).
- Extraction is text-only for now; geometry-based room detection (and a
  layout-locking guide image) are planned upgrades — see the design/plan docs.
