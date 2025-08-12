from fastapi import FastAPI, Form, HTTPException, UploadFile, File
from fastapi.responses import StreamingResponse
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from typing import List, Optional, Dict, Any
import uvicorn, sqlite3, datetime as dt, yaml, io, csv, os, json as pyjson, re

from pathlib import Path
from sources import search_all
from skills import extract_keywords, tokenize, VOCAB as SKILL_VOCAB
from notifications import send_email_md, send_slack_text, push_to_all_subscribers

BASE = Path(__file__).parent
DB_PATH = BASE / "data" / "jobs.db"
CFG_PATH = BASE / "settings.yaml"

app = FastAPI(title="DriveHire API")
app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"], allow_credentials=True, allow_methods=["*"], allow_headers=["*"]
)


# Merge optional unified sources file (toggle brands on/off without editing code)
UNIFIED = BASE / "sources_unified.yaml"
def merge_unified_sources(cfg):
    if not UNIFIED.exists():
        return cfg
    try:
        data = yaml.safe_load(UNIFIED.read_text(encoding="utf-8")) or {}
    except Exception:
        return cfg
    sources = cfg.get("sources", {}) or {}
    for k in ["smartrecruiters","successfactors","workday","greenhouse","lever","ashby","workable","icims"]:
        sources.setdefault(k, [])
    def add(entry):
        ats = entry.get("ats")
        if not entry.get("enabled"):
            return
        if ats == "smartrecruiters":
            org = entry.get("org") or entry.get("company") or ""
            if org and org not in sources["smartrecruiters"]:
                sources["smartrecruiters"].append(org)
        elif ats == "successfactors":
            comp = entry.get("company") or entry.get("org") or ""
            base = entry.get("base")
            if comp and base:
                item = {"company": comp, "base": base}
                if item not in sources["successfactors"]:
                    sources["successfactors"].append(item)
        elif ats == "workday":
            comp = entry.get("company"); base = entry.get("base")
            if comp and base:
                item = {"company": comp, "base": base}
                if item not in sources["workday"]:
                    sources["workday"].append(item)
        elif ats == "greenhouse":
            slug = entry.get("slug") or entry.get("company")
            if slug and slug not in sources["greenhouse"]:
                sources["greenhouse"].append(slug)
        elif ats == "lever":
            slug = entry.get("slug") or entry.get("company")
            if slug and slug not in sources["lever"]:
                sources["lever"].append(slug)
        elif ats == "ashby":
            org = entry.get("org") or entry.get("company")
            if org and org not in sources["ashby"]:
                sources["ashby"].append(org)
        elif ats == "workable":
            org = entry.get("org") or entry.get("account") or entry.get("company")
            base = entry.get("base")
            if org and base:
                item = {"org": org, "base": base}
                if item not in sources["workable"]:
                    sources["workable"].append(item)
        elif ats == "icims":
            comp = entry.get("company") or entry.get("org") or ""
            base = entry.get("base")
            if comp and base:
                item = {"company": comp, "base": base}
                if item not in sources["icims"]:
                    sources["icims"].append(item)
            org = entry.get("org") or entry.get("company")
            if org and org not in sources["ashby"]:
                sources["ashby"].append(org)
    for group in (data.get("oems", []) + data.get("tier1", []) + data.get("suppliers", [])):
        add(group)
    cfg["sources"] = sources
    return cfg

DEFAULT_CFG = {
    "recency_days": 21,
    "locations": ["Remote", "United States", "Michigan", "Detroit", "Ann Arbor", "Farmington Hills", "Novi"],
    "h1b_required": True,
    "keywords": [],
    "company_blacklist": ["ford"],
    "keyword_blacklist": [],
    "sources": {
        "greenhouse": [
            "waymo","rivian","cruise","torc-robotics","motional","nuro","aurora",
            "luminar","maymobility","mobileye","innoviz"
        ],
        "lever": ["zoox","aurora","waabi"],
        "workday": [
            {"company": "nvidia", "base": "https://nvidia.wd5.myworkdayjobs.com/wday/cxs/nvidia/NVIDIAExternalCareersSite/"},
            {"company": "gm",     "base": "https://gm.wd5.myworkdayjobs.com/wday/cxs/gm/GEC/"},
            {"company": "tesla",  "base": "https://tesla.wd5.myworkdayjobs.com/wday/cxs/tesla/tesla_external/"}
        ],
        "ashby": ["appliedintuition","gatik","kodiak-robotics","wayve","ghost"]
    }
}

CFG_PATH.parent.mkdir(parents=True, exist_ok=True)
if not CFG_PATH.exists():
    CFG_PATH.write_text(yaml.safe_dump(DEFAULT_CFG), encoding="utf-8")

# DB ensure
Path(DB_PATH).parent.mkdir(parents=True, exist_ok=True)
con = sqlite3.connect(DB_PATH)
con.execute(
    """CREATE TABLE IF NOT EXISTS seen(
        id TEXT PRIMARY KEY,
        title TEXT, company TEXT, location TEXT, url TEXT, source TEXT,
        first_seen TEXT,
        saved INTEGER DEFAULT 0,
        applied INTEGER DEFAULT 0
    )"""
)
con.execute(
    """CREATE TABLE IF NOT EXISTS push_subscriptions(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        endpoint TEXT UNIQUE,
        p256dh TEXT,
        auth TEXT,
        created_at TEXT
    )"""
)
con.execute(
    """CREATE TABLE IF NOT EXISTS searches(
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        name TEXT NOT NULL,
        params TEXT NOT NULL,
        enabled_digest INTEGER DEFAULT 0,
        created_at TEXT
    )"""
)
con.commit()

# ---------- Models ----------
class Weights(BaseModel):
    seniority: int = 3   # 0..5
    remote: int = 1      # 0..5
    keywords: int = 5    # 0..5

class SearchReq(BaseModel):
    locations: List[str] = []
    recency_days: int = 21
    h1b_required: bool = True
    remote_only: bool = False
    min_score: int = 0          # 0..100
    coding_heavy_only: bool = False
    weights: Weights = Weights()
    company_blacklist: List[str] = []
    keyword_blacklist: List[str] = []

class Job(BaseModel):
    id: str
    title: str
    company: str
    location: str
    url: str
    source: str
    posted: Optional[str] = None
    rank: int = 0
    match_score: int = 0        # 0..100
    coding_heavy: bool = False
    desc: Optional[str] = ""

# ---------- Config endpoints ----------
@app.get("/api/config")
def get_config():
    cfg = yaml.safe_load(CFG_PATH.read_text(encoding=\"utf-8\"))
    cfg = merge_unified_sources(cfg)
    return cfg

@app.post("/api/resume")
async def upload_resume(text: str = Form(...)):
    cfg = yaml.safe_load(CFG_PATH.read_text(encoding="utf-8"))
    kws = extract_keywords(text)
    cfg["keywords"] = kws
    CFG_PATH.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return {"keywords": kws}

@app.post("/api/update-config")
def update_config(body: Dict[str, Any]):
    cfg = yaml.safe_load(CFG_PATH.read_text(encoding="utf-8"))
    cfg.update(body or {})
    CFG_PATH.write_text(yaml.safe_dump(cfg), encoding="utf-8")
    return {"ok": True, "config": cfg}

# ---------- Search ----------
@app.post("/api/search")
async def do_search(req: SearchReq):
    cfg = yaml.safe_load(CFG_PATH.read_text(encoding=\"utf-8\"))
    cfg = merge_unified_sources(cfg)
    kws = cfg.get("keywords", [])
    locs = req.locations or cfg.get("locations", [])
    # Merge blacklists with config defaults
    company_bl = set([*(cfg.get("company_blacklist", []) or []), *(req.company_blacklist or [])])
    keyword_bl = set([*(cfg.get("keyword_blacklist", []) or []), *(req.keyword_blacklist or [])])

    jobs = search_all(
        keywords=kws,
        locations=locs,
        recency_days=req.recency_days,
        h1b_required=req.h1b_required,
        remote_only=req.remote_only,
        sources=cfg.get("sources", {}),
        weights=req.weights.dict(),
        company_blacklist=list(company_bl),
        keyword_blacklist=list(keyword_bl)
    )

    # Apply min_score and coding_heavy filter
    jobs = [j for j in jobs if j.get("match_score", 0) >= req.min_score and (not req.coding_heavy_only or j.get("coding_heavy"))]

    # de-dup vs seen
    cur = con.cursor(); filtered = []
    for j in jobs:
        cur.execute("SELECT 1 FROM seen WHERE id=?", (j["id"],))
        if cur.fetchone(): continue
        filtered.append(j)
    return filtered

# ---------- Seen / Save / Applied ----------
@app.post("/api/mark-seen")
async def mark_seen(job: Job):
    cur = con.cursor()
    cur.execute("INSERT OR IGNORE INTO seen (id,title,company,location,url,source,first_seen) VALUES (?,?,?,?,?,?,?)",
                (job.id, job.title, job.company, job.location, job.url, job.source, dt.date.today().isoformat()))
    con.commit()
    return {"ok": True}

@app.post("/api/save")
async def save_job(job: Job):
    cur = con.cursor()
    cur.execute("INSERT OR IGNORE INTO seen (id,title,company,location,url,source,first_seen,saved) VALUES (?,?,?,?,?,?,?,1)",
                (job.id, job.title, job.company, job.location, job.url, job.source, dt.date.today().isoformat()))
    cur.execute("UPDATE seen SET saved=1 WHERE id=?", (job.id,))
    con.commit()
    return {"ok": True}

@app.post("/api/applied")
async def applied_job(job: Job):
    cur = con.cursor()
    cur.execute("INSERT OR IGNORE INTO seen (id,title,company,location,url,source,first_seen,applied) VALUES (?,?,?,?,?,?,?,1)",
                (job.id, job.title, job.company, job.location, job.url, job.source, dt.date.today().isoformat()))
    cur.execute("UPDATE seen SET applied=1 WHERE id=?", (job.id,))
    con.commit()
    return {"ok": True}

@app.get("/api/saved")
async def list_saved():
    rows = con.execute("SELECT id,title,company,location,url,source,first_seen,saved,applied FROM seen WHERE saved=1 OR applied=1 ORDER BY first_seen DESC").fetchall()
    out = []
    for r in rows:
        out.append({
            "id": r[0], "title": r[1], "company": r[2], "location": r[3], "url": r[4], "source": r[5],
            "first_seen": r[6], "saved": bool(r[7]), "applied": bool(r[8])
        })
    return out

# ---------- CSV export ----------
@app.post("/api/export")
def export_csv(req: SearchReq):
    cfg = yaml.safe_load(CFG_PATH.read_text(encoding="utf-8"))
    kws = cfg.get("keywords", [])
    locs = req.locations or cfg.get("locations", [])
    company_bl = set([*(cfg.get("company_blacklist", []) or []), *(req.company_blacklist or [])])
    keyword_bl = set([*(cfg.get("keyword_blacklist", []) or []), *(req.keyword_blacklist or [])])

    jobs = search_all(
        keywords=kws,
        locations=locs,
        recency_days=req.recency_days,
        h1b_required=req.h1b_required,
        remote_only=req.remote_only,
        sources=cfg.get("sources", {}),
        weights=req.weights.dict(),
        company_blacklist=list(company_bl),
        keyword_blacklist=list(keyword_bl)
    )
    jobs = [j for j in jobs if j.get("match_score",0) >= req.min_score and (not req.coding_heavy_only or j.get("coding_heavy"))]

    output = io.StringIO()
    writer = csv.writer(output)
    writer.writerow(["Title","Company","Location","Match%","CodingHeavy","Source","Posted","URL"])
    for j in jobs:
        writer.writerow([j.get("title",""), j.get("company",""), j.get("location",""), j.get("match_score",0), int(j.get("coding_heavy",False)), j.get("source",""), j.get("posted",""), j.get("url","")])
    output.seek(0)
    return StreamingResponse(iter([output.read()]), media_type="text/csv", headers={"Content-Disposition":"attachment; filename=drivehire_export.csv"})

# ---------- Saved searches ----------
@app.get("/api/saved-searches")
def get_saved_searches():
    rows = con.execute("SELECT id, name, params, enabled_digest, created_at FROM searches ORDER BY created_at DESC").fetchall()
    return [
        {"id": r[0], "name": r[1], "params": pyjson.loads(r[2]), "enabled_digest": bool(r[3]), "created_at": r[4]}
        for r in rows
    ]

@app.post("/api/saved-searches")
def create_saved_search(name: str, params: Dict[str, Any]):
    cur = con.cursor()
    cur.execute("INSERT INTO searches(name, params, enabled_digest, created_at) VALUES(?,?,?,?)",
                (name, pyjson.dumps(params), 0, dt.datetime.utcnow().isoformat()+"Z"))
    con.commit()
    return {"ok": True}

@app.post("/api/saved-searches/toggle-digest")
def toggle_digest(search_id: int, enabled: bool):
    con.execute("UPDATE searches SET enabled_digest=? WHERE id=?", (1 if enabled else 0, search_id))
    con.commit()
    return {"ok": True}

@app.delete("/api/saved-searches")
def delete_saved_search(search_id: int):
    con.execute("DELETE FROM searches WHERE id=?", (search_id,))
    con.commit()
    return {"ok": True}

# ---------- Digest runner + Push ----------
@app.post("/api/run-saved-searches")
def run_saved_searches():
    rows = con.execute("SELECT id, name, params FROM searches WHERE enabled_digest=1").fetchall()
    if not rows:
        raise HTTPException(status_code=400, detail="No saved searches with digest enabled.")

    cfg = yaml.safe_load(CFG_PATH.read_text(encoding="utf-8"))
    all_lines = []
    cur = con.cursor()

    for sid, name, params_json in rows:
        params = pyjson.loads(params_json)
        req = SearchReq(**params)
        kws = cfg.get("keywords", [])
        locs = req.locations or cfg.get("locations", [])
        company_bl = set([*(cfg.get("company_blacklist", []) or []), *(req.company_blacklist or [])])
        keyword_bl = set([*(cfg.get("keyword_blacklist", []) or []), *(req.keyword_blacklist or [])])

        jobs = search_all(
            keywords=kws,
            locations=locs,
            recency_days=req.recency_days,
            h1b_required=req.h1b_required,
            remote_only=req.remote_only,
            sources=cfg.get("sources", {}),
            weights=req.weights.dict(),
            company_blacklist=list(company_bl),
            keyword_blacklist=list(keyword_bl)
        )
        jobs = [j for j in jobs if j.get("match_score",0) >= req.min_score and (not req.coding_heavy_only or j.get("coding_heavy"))]

        new = []
        today = dt.date.today().isoformat()
        for j in jobs:
            cur.execute("SELECT 1 FROM seen WHERE id=?", (j["id"],))
            if cur.fetchone(): continue
            new.append(j)
            cur.execute("INSERT OR IGNORE INTO seen (id,title,company,location,url,source,first_seen) VALUES (?,?,?,?,?,?,?)",
                        (j["id"], j["title"], j["company"], j["location"], j["url"], j["source"], today))
        con.commit()

        if new:
            all_lines.append(f"### {name} — {len(new)} new")
            for j in new:
                all_lines.append(f"- {j['title']} — {j['company'].title()} ({j.get('location','')}) — Match {j.get('match_score',0)}%  \n  {j['url']}")

    if not all_lines:
        return {"ok": True, "sent": False, "message": "No new items across saved searches."}

    md = "# DriveHire — Daily Digest\n\n" + "\n".join(all_lines)

    email_to = os.getenv("EMAIL_TO"); email_from = os.getenv("EMAIL_FROM")
    if email_to and email_from:
        send_email_md(md, subject=f"DriveHire Digest — {dt.date.today().isoformat()}")
    slack_hook = os.getenv("SLACK_WEBHOOK")
    if slack_hook:
        send_slack_text(md)

    try:
        push_to_all_subscribers("DriveHire: new matched roles are available. Open the app to review.")
    except Exception:
        pass

    return {"ok": True, "sent": True, "lines": len(all_lines)}

# ---------- Web Push subscriptions ----------
@app.post("/api/subscribe")
def subscribe_push(endpoint: str, p256dh: str, auth: str):
    cur = con.cursor()
    cur.execute("INSERT OR IGNORE INTO push_subscriptions(endpoint,p256dh,auth,created_at) VALUES (?,?,?,?)",
                (endpoint, p256dh, auth, dt.datetime.utcnow().isoformat()+"Z"))
    con.commit()
    return {"ok": True}

# ---------- Resume vs Job scoring ----------
def read_docx(file_bytes: bytes) -> str:
    import zipfile, io
    try:
        with zipfile.ZipFile(io.BytesIO(file_bytes)) as z:
            xml = z.read("word/document.xml").decode("utf-8", errors="ignore")
        text = re.sub(r"<(.|\n)*?>", " ", xml)
        return re.sub(r"\s+", " ", text)
    except Exception:
        return ""

def read_text_from_upload(up: UploadFile) -> str:
    data = up.file.read()
    name = (up.filename or "").lower()
    ctype = (up.content_type or "").lower()
    if name.endswith(".docx") or "wordprocessingml" in ctype:
        return read_docx(data)
    elif name.endswith(".txt") or ctype.startswith("text/"):
        try: return data.decode("utf-8", errors="ignore")
        except Exception: return data.decode("latin-1", errors="ignore")
    else:
        raise HTTPException(status_code=400, detail="Please upload a DOCX or TXT file for scoring.")

@app.post("/api/score-resume")
async def score_resume(job_json: str = Form(...), file: UploadFile = File(...)):
    job = pyjson.loads(job_json)
    resume_text = read_text_from_upload(file)
    if not resume_text:
        raise HTTPException(status_code=400, detail="Could not read resume text.")

    job_text = " ".join([job.get("title",""), job.get("company",""), job.get("location",""), job.get("desc","")])
    r_tokens = set(tokenize(resume_text))
    j_tokens = set(tokenize(job_text))

    skills = [s.lower() for s in SKILL_VOCAB]
    resume_skills = [s for s in skills if s in resume_text.lower()]
    job_skills = [s for s in skills if s in job_text.lower()]
    matched_skills = sorted(set(resume_skills).intersection(job_skills))

    if not job_skills:
        overlap = len(r_tokens & j_tokens) / max(len(j_tokens) or 1, 1)
        pct = int(round(min(1.0, overlap * 2.0) * 100))
    else:
        pct = int(round(100 * (len(matched_skills) / max(len(job_skills), 1))))
        title = (job.get("title","") or "").lower()
        if any(x in title for x in ["senior","staff","lead","principal"]):
            if any(x in resume_text.lower() for x in ["lead","staff","principal","senior"]):
                pct = min(100, pct + 5)

    missing = [s for s in job_skills if s not in matched_skills][:10]
    top_resume_only = [s for s in resume_skills if s not in job_skills][:10]

    return {
        "percent": pct,
        "matched_skills": matched_skills,
        "missing_skills": missing,
        "extra_resume_skills": top_resume_only
    }

if __name__ == "__main__":
    uvicorn.run(app, host="0.0.0.0", port=8000)
