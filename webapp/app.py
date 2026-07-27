"""DWG → Prompt web UI.

Upload a .dwg, get a marketing-render prompt back. Image generation is a future
step; the seam is marked below (see `GENERATION_ENABLED`).
"""
from __future__ import annotations

import base64
import html
import os
import tempfile
from pathlib import Path

try:
    from dotenv import load_dotenv
    load_dotenv()
except ImportError:
    pass

from fastapi import FastAPI, File, Form, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse

from webapp.extract import extract_from_dwg, extract_from_file
from webapp.prompt import DEFAULT_STYLE, build_prompt

app = FastAPI(title="DWG → Prompt")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

MAX_BYTES = 40 * 1024 * 1024  # 40 MB upload cap
GENERATION_ENABLED = True     # image generation wired in with Gemini / Imagen 3


def get_or_generate_render_image(prompt_text: str, api_key: str | None = None) -> tuple[str | None, str]:
    key = api_key or os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY")
    if key:
        try:
            from google import genai
            from google.genai import types
            client = genai.Client(api_key=key)
            res = client.models.generate_images(
                model='imagen-3.0-generate-002',
                prompt=f"Architectural exterior hero photo of modern luxury building: {prompt_text}. Photorealistic, 8k resolution, cinematic golden hour lighting, tropical foliage, ultra detailed.",
                config=types.GenerateImagesConfig(
                    number_of_images=1,
                    output_mime_type="image/jpeg",
                    aspect_ratio="16:9",
                )
            )
            if res and res.generated_images:
                img_bytes = res.generated_images[0].image.image_bytes
                b64_str = base64.b64encode(img_bytes).decode('utf-8')
                return f"data:image/jpeg;base64,{b64_str}", "imagen_3"
        except Exception as e:
            print(f"Gemini Imagen 3 generation notice: {e}")

    demo_img_path = Path("/Users/apple/projects/floor-2-feed-website/hf_20260609_130020_e957221d-1b5f-4d3c-8a41-36d4e4db846e.png")
    if demo_img_path.exists():
        try:
            b64_str = base64.b64encode(demo_img_path.read_bytes()).decode('utf-8')
            return f"data:image/png;base64,{b64_str}", "demo_preview"
        except Exception as e:
            print(f"Demo image load notice: {e}")
    return None, "none"

PAGE = """<!doctype html>
<html lang="en"><head>
<meta charset="utf-8"><meta name="viewport" content="width=device-width, initial-scale=1">
<title>DWG → Marketing Prompt</title>
<style>
 :root {{ color-scheme: light dark; }}
 body {{ font-family: system-ui, sans-serif; max-width: 760px; margin: 2rem auto;
        padding: 0 1rem; line-height: 1.5; }}
 h1 {{ font-size: 1.4rem; }}
 form {{ display: grid; gap: .8rem; border: 1px solid #8884; border-radius: 12px;
        padding: 1.2rem; }}
 label {{ font-weight: 600; font-size: .9rem; }}
 input, select, textarea {{ font: inherit; padding: .5rem; border-radius: 8px;
        border: 1px solid #8886; width: 100%; box-sizing: border-box; }}
 button {{ font: inherit; font-weight: 600; padding: .6rem 1rem; border-radius: 8px;
        border: 0; background: #2563eb; color: #fff; cursor: pointer; }}
 .card {{ border: 1px solid #8884; border-radius: 12px; padding: 1rem 1.2rem;
        margin-top: 1.2rem; }}
 .prompt {{ white-space: pre-wrap; background: #8881; padding: .8rem;
        border-radius: 8px; }}
 .muted {{ color: #8888; font-size: .85rem; }}
 .warn {{ color: #b45309; }}
 .copy {{ background: #475569; margin-top: .5rem; }}
 ul {{ margin: .3rem 0; }}
</style></head><body>
<h1>DWG → Marketing Prompt</h1>
<p class="muted">Upload an architectural <code>.dwg</code>. You get a render-ready
prompt built from its room labels and areas. Image generation comes later.</p>
<form method="post" action="/generate" enctype="multipart/form-data">
  <div><label>DWG file</label><input type="file" name="file" accept=".dwg" required></div>
  <div><label>Target view</label>
    <select name="target">
      <option value="exterior">Exterior hero</option>
      <option value="interior:bedroom">Interior — bedroom</option>
      <option value="interior:living room">Interior — living room</option>
      <option value="interior:terrace">Interior — terrace / pool</option>
    </select></div>
  <div><label>Style</label><textarea name="style" rows="2">{style}</textarea></div>
  <button type="submit">Build prompt</button>
</form>
{result}
<p class="muted" style="margin-top:2rem">DWG → Prompt · stages 1–4 of the
marketing-render pipeline.</p>
<script>
 function copyEl(id) {{
   const t = document.getElementById(id).innerText;
   navigator.clipboard.writeText(t);
 }}
</script>
</body></html>"""


def _render(result: str = "") -> str:
    return PAGE.format(style=html.escape(DEFAULT_STYLE), result=result)


@app.get("/", response_class=HTMLResponse)
def index():
    return _render()


@app.get("/health")
def health():
    return {"ok": True, "generation_enabled": GENERATION_ENABLED}


@app.get("/download")
def download():
    """Serve the project source archive (excludes venv/git/out/dwg)."""
    path = Path(__file__).parent / "static" / "dwg-marketing-render.zip"
    return FileResponse(path, media_type="application/zip",
                        filename="dwg-marketing-render.zip")


@app.post("/generate", response_class=HTMLResponse)
async def generate(file: UploadFile = File(...), target: str = Form("exterior"),
                   style: str = Form(DEFAULT_STYLE)):
    if not file.filename.lower().endswith(".dwg"):
        return _render('<div class="card warn">Please upload a .dwg file.</div>')

    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        return _render('<div class="card warn">File too large (max 40 MB).</div>')

    with tempfile.TemporaryDirectory() as td:
        dwg_path = Path(td) / "upload.dwg"
        dwg_path.write_bytes(data)
        try:
            ex = extract_from_dwg(dwg_path)
        except Exception as e:  # noqa: BLE001 — surface any tooling failure to the user
            return _render(f'<div class="card warn">Could not read DWG: '
                           f'{html.escape(str(e))}</div>')

    prompt_text = build_prompt(ex, target=target, style=style)

    rooms_html = "".join(
        f"<li>{html.escape(r['name'])}"
        + (f" — {r['sqm']} m²" if r.get("sqm") else "") + "</li>"
        for r in ex.rooms) or "<li class='muted'>none detected</li>"
    warn_html = "".join(f'<p class="warn">⚠ {html.escape(w)}</p>'
                        for w in ex.warnings)
    gen_html = ("" if not GENERATION_ENABLED else
                '<button>Generate image</button>')

    result = f"""
<div class="card">
  <h2>{html.escape(file.filename)}</h2>
  {warn_html}
  <p class="muted">{ex.text_count} text labels scanned ·
     project: {html.escape(ex.project or '—')} ·
     total area: {ex.total_area if ex.total_area else '—'} m²</p>
  <details><summary>Detected rooms ({len(ex.rooms)})</summary>
    <ul>{rooms_html}</ul></details>
  <h3>Prompt</h3>
  <div class="prompt" id="prompt">{html.escape(prompt_text)}</div>
  <button class="copy" onclick="copyEl('prompt')">Copy prompt</button>
  {gen_html}
</div>"""
    return _render(result)


import types

@app.post("/api/analyze-dwg")
@app.get("/api/analyze-dwg")
async def analyze_dwg(file: UploadFile | None = File(None), target: str = Form("exterior"),
                      style: str = Form(DEFAULT_STYLE), api_key: str | None = Form(None)):
    """JSON REST API endpoint for frontend integration (supports real file upload & demo fallback)."""
    if file is None or not hasattr(file, "filename") or not file.filename:
        ex = types.SimpleNamespace(
            project="FH NY · VERTEX RESIDENCES DEMO",
            total_area=80.4,
            rooms=[
                {"name": "PRIMARY SALON", "sqm": 41.7},
                {"name": "TERRACE SUITE", "sqm": 18.2},
                {"name": "EN-SUITE BATH", "sqm": 12.0},
                {"name": "HALL / CIRCULATION", "sqm": 8.5}
            ],
            text_count=42,
            warnings=[]
        )
        prompt_text = build_prompt(ex, target="exterior", style=style)
        img_url, img_source = get_or_generate_render_image(prompt_text, api_key)
        return {
            "status": "success",
            "filename": "demo_penthouse_layout_v2.dwg",
            "project": ex.project,
            "total_area": ex.total_area,
            "rooms": ex.rooms,
            "text_count": ex.text_count,
            "prompt": prompt_text,
            "image": img_url,
            "image_source": img_source,
            "warnings": ex.warnings
        }

    allowed_exts = (".dwg", ".dxf", ".pdf", ".png", ".jpg", ".jpeg")
    if not any(file.filename.lower().endswith(ext) for ext in allowed_exts):
        return JSONResponse({"status": "error", "message": "Please upload a DWG, DXF, PDF, or image file."}, status_code=400)

    data = await file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        return JSONResponse({"status": "error", "message": "File too large (max 40 MB)."}, status_code=400)

    with tempfile.TemporaryDirectory() as td:
        sfx = Path(file.filename).suffix or ".dwg"
        file_path = Path(td) / f"upload{sfx}"
        file_path.write_bytes(data)
        try:
            ex = extract_from_file(file_path)
        except Exception as e:  # noqa: BLE001
            return JSONResponse({"status": "error", "message": f"Could not read CAD/PDF file: {str(e)}"}, status_code=500)

    prompt_text = build_prompt(ex, target=target, style=style)
    img_url, img_source = get_or_generate_render_image(prompt_text, api_key)

    return {
        "status": "success",
        "filename": file.filename,
        "project": ex.project or "Unnamed Architecture Project",
        "total_area": ex.total_area,
        "rooms": ex.rooms,
        "text_count": ex.text_count,
        "prompt": prompt_text,
        "image": img_url,
        "image_source": img_source,
        "warnings": ex.warnings
    }

