import datetime as dt, hashlib, requests, time, re
from typing import List

UA = {"User-Agent": "Mozilla/5.0 (DriveHire)"}
NOW = dt.datetime.utcnow()

SENIOR = ["senior","staff","lead","principal"]
EXCLUDE = ["intern","internship","campus","university","junior"]
POS = ["h-1b","h1b","visa sponsorship","work visa","immigration support"]
NEG = ["no sponsorship","cannot sponsor","unable to sponsor","without employer sponsorship","must be authorized to work without"]

CODING_SIGNALS = [
    "coding challenge","take-home","whiteboard","leet","algorithm","data structure","complexity",
    "implement","code in","write code","hands-on coding","c++","c/c++","python","rust","golang","go","java",
    "low-level","systems programming","bitwise","pointer","memory management","unit test","tdd"
]

def jid(company, title, location, url):
    return hashlib.sha256(f"{company}|{title}|{location}|{url}".lower().encode()).hexdigest()

def contains_any(s, arr: List[str]):
    if not arr: return True
    s = (s or "").lower()
    return any(a.lower() in s for a in arr)

def contains_none(s, arr: List[str]):
    if not arr: return True
    s = (s or "").lower()
    return all(a.lower() not in s for a in arr)

def within_days(iso_date, days):
    if not iso_date or not days: return True
    try:
        d = dt.datetime.fromisoformat(iso_date.replace("Z","+00:00"))
    except Exception:
        return True
    return (NOW - d).days <= int(days)

def visa_ok(text, require=True):
    t = (text or "").lower()
    if any(n in t for n in NEG): return False
    if not require: return True
    return any(p in t for p in POS)

def detect_coding_heavy(text):
    t = (text or "").lower()
    return any(sig in t for sig in CODING_SIGNALS)

def compute_match_percent(desc_text, resume_terms):
    if not resume_terms:
        return 0
    t = (desc_text or "").lower()
    hits = sum(1 for term in resume_terms if term in t)
    pct = int(round((hits / max(len(resume_terms), 1)) * 100))
    return max(0, min(100, pct))

# ---------- Lever ----------
def fetch_lever(company):
    url = f"https://api.lever.co/v0/postings/{company}?mode=json"
    r = requests.get(url, headers=UA, timeout=30); r.raise_for_status()
    out = []
    for p in r.json():
        title = p.get("text") or ""
        loc = p.get("categories",{}).get("location") or ""
        if isinstance(loc, list):
            loc = ", ".join([x.get("name","") for x in loc])
        desc = p.get("descriptionPlain") or p.get("description") or ""
        posted = p.get("createdAt")
        posted_iso = dt.datetime.utcfromtimestamp(posted/1000).isoformat()+"Z" if posted else None
        url_abs = p.get("hostedUrl") or p.get("applyUrl") or ""
        out.append({
            "company": company, "title": title, "location": loc, "url": url_abs,
            "source": "lever", "posted": posted_iso, "desc": desc
        })
    return out

# ---------- Greenhouse (with detail fetch) ----------
def fetch_greenhouse(company):
    base = f"https://boards-api.greenhouse.io/v1/boards/{company}"
    r = requests.get(base + "/jobs", headers=UA, timeout=30); r.raise_for_status()
    out = []
    data = r.json().get("jobs", [])
    for p in data:
        job_id = p.get("id")
        desc = ""
        try:
            d = requests.get(f"{base}/jobs/{job_id}", headers=UA, timeout=20); d.raise_for_status()
            dj = d.json()
            content = dj.get("content") or ""
            desc = re.sub(r"<[^>]+>", " ", content)[:6000]
        except Exception:
            pass
        out.append({
            "company": company,
            "title": p.get("title") or "",
            "location": (p.get("location") or {}).get("name",""),
            "url": p.get("absolute_url") or "",
            "source": "greenhouse",
            "posted": p.get("updated_at") or p.get("created_at"),
            "desc": desc
        })
        time.sleep(0.15)
    return out

# ---------- Workday ----------
def fetch_workday(company: str, base: str):
    url = base + "jobs"
    payload = {"appliedFacets": {}, "limit": 50, "offset": 0}
    r = requests.post(url, json=payload, headers=UA, timeout=30); r.raise_for_status()
    data = r.json()
    out = []
    for j in data.get("jobPostings", []):
        title = j.get("title","")
        loc = ", ".join([l.get("descriptor","") for l in j.get("locations",[])])
        posted = j.get("postedOn","")
        url_abs = base.replace("/wday/cxs/", "/en-US/") + j.get("externalPath","")
        out.append({
            "company": company, "title": title, "location": loc, "url": url_abs,
            "source": "workday", "posted": posted, "desc": ""
        })
    return out

# ---------- Ashby ----------
def fetch_ashby(org):
    url = f"https://jobs.ashbyhq.com/api/orgs/{org}/jobs"
    r = requests.get(url, headers=UA, timeout=30); r.raise_for_status()
    out = []
    for j in r.json().get("jobs", []):
        title = j.get("title","")
        locs = j.get("allLocations", []) or []
        loc = ", ".join([l.get("name","") if isinstance(l, dict) else str(l) for l in locs])
        url_abs = j.get("jobUrl","")
        posted = j.get("publishedAt","") or j.get("updatedAt","")
        desc = (j.get("descriptionPlain", "") or j.get("descriptionHtml",""))[:6000]
        out.append({
            "company": org, "title": title, "location": loc, "url": url_abs,
            "source": "ashby", "posted": posted, "desc": desc
        })
    return out

def weighted_score(row, resume_terms, weights):
    title = (row.get("title") or "").lower()
    loc = (row.get("location") or "").lower()
    desc = (row.get("desc") or "").lower()
    w_s = max(0, min(5, int(weights.get("seniority",3))))
    w_r = max(0, min(5, int(weights.get("remote",1))))
    w_k = max(0, min(5, int(weights.get("keywords",5))))
    s = 0
    if any(sg in title for sg in ["senior","staff","lead","principal"]): s += w_s
    if "remote" in loc: s += w_r
    s += sum(1 for t in (resume_terms or []) if t in (title + " " + desc)) * w_k
    return s

def filter_map(rows, keywords, locations, recency_days, resume_terms, h1b_required, remote_only, weights, company_blacklist, keyword_blacklist):
    out = []
    for r in rows:
        company = (r.get("company") or "").lower()
        if company_blacklist and any(b.lower() in company for b in company_blacklist): continue
        title = (r.get("title") or "").lower()
        if any(e in title for e in EXCLUDE): continue
        hay = " ".join([r.get("title",""), r.get("desc",""), r.get("company",""), r.get("location","")])
        if keywords and not contains_any(hay, keywords): continue
        if keyword_blacklist and not contains_none(hay, keyword_blacklist): continue
        if locations and not contains_any(r.get("location",""), locations): continue
        if remote_only and "remote" not in (r.get("location","") or "").lower(): continue
        if recency_days and not within_days(r.get("posted"), recency_days): continue
        if not visa_ok(hay, require=h1b_required): continue

        r["id"] = jid(r["company"], r["title"], r.get("location",""), r["url"])
        r["rank"] = weighted_score(r, [t.lower() for t in (resume_terms or [])], weights or {})
        r["match_score"] = compute_match_percent(hay, [t.lower() for t in (resume_terms or [])])
        r["coding_heavy"] = detect_coding_heavy(hay)
        out.append(r)
    out.sort(key=lambda x: (x.get("match_score",0), x.get("rank",0)), reverse=True)
    return out

def search_all(keywords, locations, recency_days, h1b_required, remote_only, sources, weights, company_blacklist, keyword_blacklist):
    all_rows = []
    for c in sources.get("greenhouse", []):
        try: all_rows += fetch_greenhouse(c)
        except Exception: pass
    for c in sources.get("lever", []):
        try: all_rows += fetch_lever(c)
        except Exception: pass
    for item in sources.get("workday", []):
        try: all_rows += fetch_workday(item["company"], item["base"])
        except Exception: pass
    for org in sources.get("ashby", []):
        try: all_rows += fetch_ashby(org)
        except Exception: pass
    for org in sources.get("smartrecruiters", []):
        try: all_rows += fetch_smartrecruiters(org)
        except Exception: pass
    for item in sources.get("successfactors", []):
        try: all_rows += fetch_successfactors(item.get("company") or item.get("org") or "", item["base"])
        except Exception: pass
    for item in sources.get("workable", []):
        try: all_rows += fetch_workable(item.get("org") or item.get("account") or item.get("company") or "", item["base"])
        except Exception: pass
    for item in sources.get("icims", []):
        try: all_rows += fetch_icims(item.get("company") or item.get("org") or "", item["base"])
        except Exception: pass
    return filter_map(all_rows, keywords, locations, recency_days, keywords, h1b_required, remote_only, weights, company_blacklist, keyword_blacklist)

# ---------- SmartRecruiters ----------
def fetch_smartrecruiters(org):
    # List postings
    url = f"https://api.smartrecruiters.com/v1/companies/{org}/postings?limit=100"
    try:
        r = requests.get(url, headers=UA, timeout=30); r.raise_for_status()
    except Exception:
        return []
    items = r.json().get("content", []) or r.json().get("data", [])
    out = []
    for p in items:
        pid = p.get("id") or p.get("uuid") or p.get("postingId")
        title = p.get("name") or (p.get("jobAd") or {}).get("title") or ""
        loc = ""
        if p.get("location"):
            loc = ", ".join([x for x in [p["location"].get("city"), p["location"].get("region"), p["location"].get("country")] if x])
        # Try detail fetch for description
        desc = ""
        if pid:
            try:
                d = requests.get(f"https://api.smartrecruiters.com/v1/companies/{org}/postings/{pid}?fields=jobAd", headers=UA, timeout=30); d.raise_for_status()
                dj = d.json()
                ad = dj.get("jobAd", {}) or {}
                desc = (ad.get("sections", {}).get("jobDescription", {}).get("text", "") or ad.get("jobDescription",""))[:6000]
            except Exception:
                pass
        url_abs = p.get("ref", {}).get("jobAdUrl") or p.get("applyUrl") or (p.get("jobAd") or {}).get("jobAdUrl") or ""
        posted = p.get("releasedDate") or p.get("createdOn") or p.get("updatedOn")
        out.append({
            "company": org,
            "title": title or "",
            "location": loc or "",
            "url": url_abs or "",
            "source": "smartrecruiters",
            "posted": posted,
            "desc": desc
        })
    return out

# ---------- SuccessFactors (SAP) ----------
def fetch_successfactors(company: str, base_search_url: str):
    # Generic SuccessFactors fetcher.
    # Expect base_search_url to be the full JSON endpoint returning a list of jobs, e.g.:
    #   https://<tenant>.successfactors.com/career/api/public/jobs?company=<COMPANY>&limit=100
    # Different tenants vary; by parameterizing the base, we stay flexible.
    # We'll try to extract fields: title, location, url, posted, and optional description if present.
    try:
        r = requests.get(base_search_url, headers=UA, timeout=30); r.raise_for_status()
    except Exception:
        return []
    data = r.json()
    # Normalize: items may be under "jobs", "results", or root list
    items = []
    if isinstance(data, dict):
        for key in ["jobs", "results", "items", "data", "content"]:
            if key in data and isinstance(data[key], list):
                items = data[key]; break
        if not items and "d" in data and isinstance(data["d"].get("results"), list):
            items = data["d"]["results"]
    elif isinstance(data, list):
        items = data
    out = []
    for j in items:
        title = j.get("title") or j.get("jobTitle") or j.get("name") or ""
        loc = j.get("location") or j.get("city") or j.get("customField1") or ""
        url_abs = j.get("applyUrl") or j.get("externalUrl") or j.get("url") or j.get("jobUrl") or ""
        posted = j.get("postedDate") or j.get("postedOn") or j.get("createdDateTime") or j.get("startDate")
        desc = j.get("jobText") or j.get("description") or ""
        out.append({
            "company": company,
            "title": title,
            "location": loc,
            "url": url_abs,
            "source": "successfactors",
            "posted": posted,
            "desc": (desc or "")[:6000]
        })
    return out

# ---------- Workable ----------
def fetch_workable(org: str, base_search_url: str):
    """
    Generic Workable fetcher.
    Many public boards expose JSON via an endpoint configurable per org.
    Provide a JSON endpoint in config (sources.successfactors-style), e.g.:
      https://apply.workable.com/api/v3/accounts/{org}/jobs
    If the provided URL returns a JSON list/dict with jobs, we normalize it.
    """
    try:
        r = requests.get(base_search_url, headers=UA, timeout=30); r.raise_for_status()
    except Exception:
        return []
    data = r.json()
    items = []
    if isinstance(data, dict):
        # Common shapes: {"results":[...]} or {"jobs":[...] } or {"content":[...]}
        for key in ["results","jobs","content","items","data"]:
            if isinstance(data.get(key), list):
                items = data[key]; break
        if not items and "value" in data and isinstance(data["value"], list):
            items = data["value"]
    elif isinstance(data, list):
        items = data
    out = []
    for j in items:
        title = j.get("title") or j.get("name") or ""
        # Workable often nests location fields
        loc = j.get("location") or j.get("city") or ""
        if isinstance(loc, dict):
            loc = ", ".join([x for x in [loc.get("city"), loc.get("region"), loc.get("country")] if x])
        url_abs = j.get("url") or j.get("application_url") or j.get("career_page_url") or ""
        posted = j.get("published_at") or j.get("created_at") or j.get("updated_at")
        desc = j.get("description") or j.get("jobDescription") or ""
        out.append({
            "company": org,
            "title": title,
            "location": loc or "",
            "url": url_abs or "",
            "source": "workable",
            "posted": posted,
            "desc": (desc or "")[:6000]
        })
    return out

# ---------- iCIMS ----------
def fetch_icims(company: str, base_search_url: str):
    """
    Generic iCIMS fetcher.
    Expect a JSON search endpoint in config that returns a list/dict of postings.
    Example patterns differ by tenant; provide the exact search URL that yields JSON.
    """
    try:
        r = requests.get(base_search_url, headers=UA, timeout=30); r.raise_for_status()
    except Exception:
        return []
    data = r.json()
    items = []
    if isinstance(data, dict):
        # Try common containers
        for key in ["jobs","items","results","data","content","value"]:
            if isinstance(data.get(key), list):
                items = data[key]; break
    elif isinstance(data, list):
        items = data
    out = []
    for j in items:
        title = j.get("title") or j.get("jobTitle") or j.get("positionTitle") or ""
        loc = j.get("location") or j.get("city") or j.get("jobLocation") or ""
        if isinstance(loc, dict):
            loc = ", ".join([x for x in [loc.get("city"), loc.get("state"), loc.get("country")] if x])
        url_abs = j.get("url") or j.get("applyUrl") or j.get("jobUrl") or j.get("jobLink") or ""
        posted = j.get("postedDate") or j.get("updatedDate") or j.get("createDate")
        desc = j.get("description") or j.get("jobText") or ""
        out.append({
            "company": company,
            "title": title,
            "location": loc or "",
            "url": url_abs or "",
            "source": "icims",
            "posted": posted,
            "desc": (desc or "")[:6000]
        })
    return out
