# ============================================================================
# CONCORD — AI Enterprise Communication Misalignment Detector
# Single-file Streamlit app. No API key. All data is synthetic & session-only.
# Boots into a live replay: seeded corpus -> streaming events -> live detection.
# ============================================================================
import re
import io
import csv
import json
import time
import copy
import math
import hashlib
from datetime import datetime, date, timedelta
from collections import defaultdict

import numpy as np
import pandas as pd
import streamlit as st

st.set_page_config(page_title="Concord — Misalignment Detector", page_icon="🛰️",
                   layout="wide", initial_sidebar_state="expanded")

# ---------------------------------------------------------------------------
# PALETTE / REGISTRIES
# ---------------------------------------------------------------------------
C = dict(bg="#060A13", bg1="#0B1322", surf="#101B30", surf2="#16233C",
         cyan="#29D8FF", teal="#2DD4BF", blue="#4D8DFF", violet="#8B7CFF",
         magenta="#FF4D8D", red="#FF5D6C", amber="#FFB224", green="#3DDC97",
         ink="#EAF2FF", mut="#93A7C9", faint="#5E7396")

PROJECTS = {
    "atlas":     dict(name="Atlas Migration", aliases=["atlas", "data migration", "proj-atlas"], color=C["cyan"],   hub=(235, 175)),
    "helios":    dict(name="Helios Launch",   aliases=["helios", "helios ga", "helios launch"],   color=C["violet"], hub=(730, 155)),
    "northstar": dict(name="Northstar CRM",   aliases=["northstar", "crm rollout", "northstar crm"], color=C["blue"], hub=(480, 430)),
}
DEPTS = {
    "ENG": "Engineering", "MKT": "Marketing", "FIN": "Finance", "PRD": "Product",
    "SAL": "Sales", "LEG": "Legal", "OPS": "IT Operations",
}
PEOPLE = {
    "Priya Raman":  ("ENG", "ENG-01", "Engineering Lead"),
    "Tom Becker":   ("ENG", "ENG-02", "Platform Engineer"),
    "Lena Kovacs":  ("ENG", "ENG-03", "QA Lead"),
    "Diego Fuentes":("MKT", "MKT-01", "Campaign Lead"),
    "Aisha Bello":  ("MKT", "MKT-02", "Communications"),
    "Hannah Cole":  ("FIN", "FIN-01", "Finance Partner"),
    "Marcus Webb":  ("PRD", "PRD-01", "Product Manager"),
    "Sofia Lind":   ("PRD", "PRD-02", "Product Manager"),
    "Jordan Pike":  ("SAL", "SAL-01", "Enterprise AE"),
    "Elena Marsh":  ("LEG", "LEG-01", "Counsel"),
    "Ravi Nair":    ("OPS", "OPS-01", "IT Ops Manager"),
}
DEPT_LEAD = {"ENG": "Priya Raman", "MKT": "Diego Fuentes", "FIN": "Hannah Cole",
             "PRD": "Marcus Webb", "SAL": "Jordan Pike", "LEG": "Elena Marsh", "OPS": "Ravi Nair"}
DIM_LABEL = {
    "launch_date": "Launch / go-live date", "freeze_date": "Code freeze date",
    "training_date": "Training deadline", "rollout_date": "Rollout go-live date",
    "invoice_date": "Invoice deadline", "rehearsal_date": "Rehearsal date",
    "signoff_date": "Infra sign-off date", "review_date": "Compliance review date",
    "assets_date": "Asset delivery date", "budget": "Budget cap",
    "vendor_hosting": "Hosting vendor", "vendor_database": "Database vendor",
    "exec_status": "Execution status (go / hold)", "pricing_status": "Pricing disclosure",
    "scope": "Rollout scope", "owner": "Responsibility owner",
}
SEV_W = {"Critical": 12, "High": 7, "Medium": 4, "Low": 2, "Info": 0}
SEV_COLOR = {"Critical": C["red"], "High": C["magenta"], "Medium": C["amber"], "Low": C["blue"], "Info": C["teal"]}
CHAN_ICON = {"email": "📧", "message": "💬", "announcement": "📣"}

STOP = set("a an the and or but if then else for to of in on at by with from as is are was were be been being this that these those it its we you they i he she our your their will would can could should shall may might must not no do does did done have has had please per re all any each team thanks hi hello reminder note".split())
SYN = {"release": "launch", "ga": "launch", "ship": "launch",
       "deadline": "date", "due": "date", "timeline": "date", "migration": "migrate",
       "cutover": "migrate", "spend": "budget", "cost": "budget", "cap": "budget",
       "provider": "vendor", "supplier": "vendor", "cloud": "hosting", "host": "hosting",
       "responsible": "owner", "lead": "owner", "owns": "owner", "own": "owner",
       "announcement": "announce", "announcements": "announce", "embargo": "announce",
       "campaign": "announce", "emails": "announce", "email": "announce"}

MONTHS = {}
for i, m in enumerate(["january","february","march","april","may","june","july","august","september","october","november","december"]):
    MONTHS[m] = i + 1; MONTHS[m[:3]] = i + 1
DATE_RE = re.compile(r"\b(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|jun(?:e)?|jul(?:y)?|aug(?:ust)?|sep(?:tember)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\.?\s+(\d{1,2})\b", re.I)
DATE_GUARD = re.compile(r"(cannot support|can't support|won't be|will not be|is not|no longer|replacing|previous|earlier|old|instead of)\b[^.]{0,40}$", re.I)
SPEECH_GUARD = re.compile(r"\b(conflicting|conflict|misaligned|flagging|says|quoting|versus)\b", re.I)
SUPERSEDE_RE = re.compile(r"\b(correction|supersedes?|revised|replacing|disregard|moves to|updated go-live)\b", re.I)
ACK_RE = re.compile(r"\b(understood|pausing|will hold|hold off|we agree|aligned|will comply|stands corrected)\b", re.I)
OWNER_ACTIVE = re.compile(r"\b([A-Z][a-z]+ [A-Z][a-z]+)\s+(?:owns|will own|is responsible for|will lead)\b")
OWNER_PASSIVE = re.compile(r"\b(?:owned by|assigned to|assign to|owner:)\s+([A-Z][a-z]+ [A-Z][a-z]+)")
OWNER_SELF = re.compile(r"\bI(?: will|'ll)? own\b")
VAGUE_OWNER = re.compile(r"\b(someone|somebody|the team|whoever)\b[^.]{0,40}\b(own|handle|take|lead|figure)\b|\bfigure out the owner\b|\bowner (?:later|tbd)\b", re.I)
SOFT_RE = re.compile(r"\b(should probably|probably|maybe|might|could|sometime|soon|asap|later|tbd|at some point|figure out)\b", re.I)
TASK_RE = re.compile(r"\b(prepare|own|handle|draft|plan|schedule|deliver|review|update|finalize|figure)\b", re.I)
BUDGET_P1 = re.compile(r"\b(?:budget|cap|allocation)\s*(?:is|of|:|stands at|remains|at)?\s*\$\s?(\d+(?:\.\d+)?)\s*([km])?", re.I)
BUDGET_P2 = re.compile(r"\$\s?(\d+(?:\.\d+)?)\s*([km])?\s+(?:\w+\s+){0,2}?(?:budget|cap|allocation)", re.I)
VENDORS = {"aws": ("AWS", "vendor_hosting"), "amazon web services": ("AWS", "vendor_hosting"),
           "azure": ("Azure", "vendor_hosting"), "gcp": ("GCP", "vendor_hosting"), "google cloud": ("GCP", "vendor_hosting"),
           "postgresql": ("PostgreSQL", "vendor_database"), "postgres": ("PostgreSQL", "vendor_database"), "mysql": ("MySQL", "vendor_database")}
VENDOR_ACTION = re.compile(r"\b(host|hosted|hosting|run on|runs on|provision(?:ing)?|migrate to|move to|switch to|standardize on|stick with|use|deploy on|subscription)\b", re.I)
VENDOR_GUARD = re.compile(r"\b(do not|don't|no new|stop|avoid)\b[^.]{0,30}$", re.I)

# ---------------------------------------------------------------------------
# SMALL HELPERS
# ---------------------------------------------------------------------------
def esc(x): return str(x).replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace('"', "&quot;")
def fmt_ts(ts): return ts.strftime("%b %d · %H:%M")
def fmt_d(d): return d.strftime("%b ") + str(d.day)
def fmt_money(v):
    if v >= 1e6: return f"${v/1e6:g}M"
    if v >= 1000: return f"${v/1000:g}k"
    return f"${v:g}"
def val_label(dim, v):
    if v is None: return "unclear"
    if dim.endswith("_date"): return fmt_d(v)
    if dim == "budget": return fmt_money(v)
    if dim in ("exec_status", "pricing_status"): return "PROCEED" if v == "go" else "HOLD"
    if dim == "scope": return "All regions" if v == "global" else "EU only"
    return str(v)
def hid(s): return int(hashlib.md5(s.encode()).hexdigest()[:8], 16)
def shield_on(): return st.session_state.get("shield", False) or st.session_state.get("role", "Analyst") == "Viewer"
def author_code(name, dept):
    if name in PEOPLE: return PEOPLE[name][1]
    return f"{dept}-{90 + hid(name) % 9}"
def disp_author(name, dept):
    return author_code(name, dept) if shield_on() else name
def redact(text):
    if not shield_on(): return text
    for name, (d, code, _t) in PEOPLE.items(): text = text.replace(name, code)
    return text
def can(action):
    role = st.session_state.get("role", "Analyst")
    analyst = {"import", "inject", "draft", "resolve", "export", "reset", "undo"}
    if role == "Admin": return True
    if role == "Analyst": return action in analyst
    return False

# ---------------------------------------------------------------------------
# NLP ENGINE — tokenization, TF-IDF semantic similarity, claim extraction
# ---------------------------------------------------------------------------
def tokenize(text):
    toks = re.findall(r"[a-z0-9]+", text.lower())
    return [SYN.get(t, t) for t in toks if t not in STOP and len(t) > 1]

def build_vecs(texts):
    docs = [tokenize(t) for t in texts]
    df = defaultdict(int)
    for d in docs:
        for t in set(d): df[t] += 1
    vocab = {t: i for i, t in enumerate(sorted(df))}
    n = max(len(docs), 1)
    vecs = []
    for d in docs:
        v = np.zeros(len(vocab))
        for t in d: v[vocab[t]] += 1
        for t in set(d): v[vocab[t]] *= math.log((n + 1) / (df[t] + 0.5))
        vecs.append(v)
    return vecs

def cos(a, b):
    na, nb = float(np.linalg.norm(a)), float(np.linalg.norm(b))
    if na == 0 or nb == 0: return 0.0
    return float(np.dot(a, b) / (na * nb))

def detect_project(text):
    t = text.lower()
    for key, p in PROJECTS.items():
        if any(a in t for a in p["aliases"]): return key
    return None

def parse_dates(sent, ts):
    out = []
    for m in DATE_RE.finditer(sent):
        left = sent[max(0, m.start() - 45):m.start()]
        if DATE_GUARD.search(left): continue
        mon, day = MONTHS[m.group(1).lower()], int(m.group(2))
        try: d = date(ts.year, mon, day)
        except ValueError: continue
        if (ts.date() - d).days > 60: d = date(ts.year + 1, mon, day)
        window = sent[max(0, m.start() - 45):m.end() + 35].lower()
        out.append((d, window))
    return out

def route_date(window, sent, proj):
    w = window; s = sent.lower()
    def has(pat, txt): return re.search(pat, txt) is not None
    for pat, dim in [(r"freeze", "freeze_date"), (r"training", "training_date"),
                     (r"rehearsal", "rehearsal_date"), (r"invoice", "invoice_date"),
                     (r"sign-off completes|infrastructure sign-off", "signoff_date"),
                     (r"review complet|closure|pricing", "review_date"),
                     (r"files|assets", "assets_date")]:
        if has(pat, w): return dim
    if has(r"rollout|go-live|go live", w) and proj == "northstar": return "rollout_date"
    if has(r"launch|\bga\b|goes live|go live|release|campaign|embargo|announce|available|\blive\b", w) or \
       has(r"launch|\bga\b|goes live|campaign|embargo|announce", s): return "launch_date"
    return None

def owner_slot(sent):
    s = sent.lower()
    if re.search(r"\bqa\b|sign-off|sign off", s): return "qa_signoff"
    if "training" in s: return "training"
    if "rollback" in s or "runbook" in s: return "rollback"
    if "asset" in s: return "assets"
    if "security review" in s: return "security"
    return "general"

def ambiguity_slot(sent):
    s = sent.lower()
    if "rollback" in s or "runbook" in s: return "rollback"
    if "asset" in s: return "assets"
    if "training" in s: return "training"
    if re.search(r"\bqa\b|sign-off", s): return "qa_signoff"
    return "general"

def extract(msg):
    """Extract structured claims + ambiguity signals from one message."""
    claims, ambs = [], []
    body = msg["body"]
    msg_proj = detect_project(msg.get("subject", "") + " " + body)
    sents = [s.strip() for s in re.split(r"(?<=[.!?])\s+|\n+", body) if s.strip()]
    last_slot = None
    for si, sent in enumerate(sents):
        if SPEECH_GUARD.search(sent):  # reported speech / meta discussion — not an assertion
            continue
        proj = detect_project(sent) or msg_proj
        if not proj: continue
        low = sent.lower()
        base = dict(msg_id=msg["id"], sent_idx=si, text=sent, project=proj,
                    dept=msg["dept"], author=msg["author"], ts=msg["ts"])
        def add(dim, value, conf):
            if not any(c["dim"] == dim and c["value"] == value and c["msg_id"] == msg["id"] for c in claims):
                claims.append(dict(base, dim=dim, value=value, base_conf=conf,
                                   supersede=bool(SUPERSEDE_RE.search(sent)), ack=bool(ACK_RE.search(sent))))
        # -- dates (window-routed per date) --
        for d, window in parse_dates(sent, msg["ts"]):
            dim = route_date(window, sent, proj)
            if dim: add(dim, d, 0.90)
        # -- budget (revision-aware: drop amounts after 'replacing/previous/earlier') --
        btxt = re.split(r"\b(?:replacing|previous|earlier|old)\b", sent, flags=re.I)[0]
        for pat in (BUDGET_P1, BUDGET_P2):
            for m in pat.finditer(btxt):
                v = float(m.group(1)); suf = (m.group(2) or "").lower()
                v *= 1000 if suf == "k" else 1e6 if suf == "m" else 1
                add("budget", v, 0.85)
        # -- vendors --
        if VENDOR_ACTION.search(sent):
            for tok, (canon, dim) in VENDORS.items():
                for m in re.finditer(r"\b" + re.escape(tok) + r"\b", low):
                    if VENDOR_GUARD.search(low[:m.start()]): continue
                    add(dim, canon, 0.90)
        # -- status: pricing disclosure --
        if re.search(r"pricing|price sheet", low):
            if re.search(r"do not (?:share|send|publish)|\bhold\b|paus(?:e|ing)|until[^.]{0,40}review|after[^.]{0,30}review|remains under hold|embargo", low):
                add("pricing_status", "hold", 0.95)
            elif re.search(r"\b(share|send|publish|distribut\w*)\b", low):
                add("pricing_status", "go", 0.95)
        # -- status: execution go/hold --
        if re.search(r"rollout|proceed|deployment|provision|go-live|roll out", low):
            if re.search(r"do not proceed|\bhold\b|\bpause\b|\bhalt\b|\bblocked\b|postpone", low):
                add("exec_status", "hold", 0.95)
            elif re.search(r"\bproceeds?\b|approved to proceed|go ahead|green ?light|\bresume\b", low):
                add("exec_status", "go", 0.95)
        # -- scope --
        if re.search(r"\ball regions\b|\bglobal(?:ly)?\b|\bworldwide\b", low): add("scope", "global", 0.82)
        if re.search(r"\beu[ -]only\b|\beurope only\b|\bonly (?:the )?eu\b", low): add("scope", "EU", 0.82)
        # -- owners --
        slot = owner_slot(sent)
        m = OWNER_ACTIVE.search(sent)
        if m: add("owner:" + slot, m.group(1), 0.80)
        m = OWNER_PASSIVE.search(sent)
        if m: add("owner:" + slot, m.group(1), 0.80)
        if OWNER_SELF.search(sent): add("owner:" + slot, msg["author"], 0.80)
        # -- ambiguity signals (slot inherits the last concrete task in the message) --
        slot_a = ambiguity_slot(sent)
        if slot_a != "general": last_slot = slot_a
        vague_owner = bool(VAGUE_OWNER.search(sent))
        vague_time = bool(SOFT_RE.search(sent) and TASK_RE.search(sent))
        if vague_owner or vague_time:
            ambs.append(dict(base, slot=(slot_a if slot_a != "general" else (last_slot or "general")),
                             dim="ambiguity:" + (slot_a if slot_a != "general" else (last_slot or "general")),
                             value=None, vague_owner=vague_owner,
                             vague_time=vague_time and not vague_owner))
    return claims, ambs

SENS = {"Strict": dict(dthr=0.08, tol=0.25, dmin=3, cmin=0.75),
        "Balanced": dict(dthr=0.0, tol=0.10, dmin=1, cmin=0.55),
        "Aggressive": dict(dthr=-0.05, tol=0.05, dmin=0, cmin=0.40)}

def analyze(messages, thr, sens, scopes):
    t0 = time.perf_counter()
    P = SENS[sens]; thr_eff = max(0.02, thr + P["dthr"])
    msgs = sorted([m for m in messages if m["dept"] in scopes], key=lambda m: m["ts"])
    claims, ambs = [], []
    for m in msgs:
        cs, ab = extract(m); claims.extend(cs); ambs.extend(ab)
    # similarity vectors (entity-enriched text)
    texts = [f'{c["text"]} {PROJECTS[c["project"]]["name"]} {DIM_LABEL.get(c["dim"].split(":")[0], c["dim"])}' for c in claims]
    vecs = build_vecs(texts) if texts else []
    for i, c in enumerate(claims): c["vec_i"] = i; c["active"] = True
    def sim(a, b): return cos(vecs[a["vec_i"]], vecs[b["vec_i"]]) if vecs else 0.0
    # ---- temporal supersede pass ----
    supersedes = []
    for i, c in enumerate(claims):
        key = (c["project"], c["dim"])
        earlier = [p for p in claims[:i] if p["active"] and (p["project"], p["dim"]) == key and p["value"] != c["value"]]
        if c["supersede"]:
            for p in earlier:
                p["active"] = False
                supersedes.append(dict(old=p, new=c, kind="Correction"))
        elif c["ack"]:
            for p in earlier:
                if p["author"] == c["author"]:
                    p["active"] = False
                    supersedes.append(dict(old=p, new=c, kind="Acknowledged reversal"))
    # ---- partition active claims by (project, dim, value) ----
    groups = defaultdict(list)
    for c in claims:
        if c["active"]: groups[(c["project"], c["dim"])].append(c)
    findings, supports = [], []
    hist = defaultdict(list)
    for s in supersedes: hist[(s["new"]["project"], s["new"]["dim"])].append(s)
    for (proj, dim), cs in groups.items():
        parts = defaultdict(list)
        for c in cs: parts[c["value"]].append(c)
        vals = sorted(parts, key=lambda v: str(v))
        if dim == "budget":  # merge values within tolerance
            merged = []
            for v in sorted(parts):
                if merged and abs(v - merged[-1][0]) / max(merged[-1][0], 1) <= P["tol"]:
                    merged[-1][1].extend(parts[v])
                else: merged.append([v, list(parts[v])])
            parts_list = merged
        else:
            parts_list = [[v, parts[v]] for v in vals]
        label = DIM_LABEL.get(dim.split(":")[0], dim)
        if dim.startswith("owner:"): label = "Owner · " + dim.split(":")[1].replace("_", " ")
        # aligned links (same value, cross-message, semantically related)
        for v, plist in parts_list:
            for i in range(len(plist)):
                for j in range(i + 1, len(plist)):
                    a, b = plist[i], plist[j]
                    if a["msg_id"] != b["msg_id"]:
                        s = sim(a, b)
                        if s + 0.15 >= thr_eff: supports.append(dict(a=a, b=b, sim=s, project=proj, dim=dim, label=label))
        if len(parts_list) < 2:
            if hist[(proj, dim)]:
                s = hist[(proj, dim)][-1]
                findings.append(dict(fid=f"{proj}:{dim}", kind="Superseded", project=proj, dim=dim, label=label,
                                     severity="Info", confidence=0.9, status="resolved_auto",
                                     quotes=[s["old"], s["new"]], citations=[s["old"], s["new"]],
                                     explanation=f'Earlier position "{val_label(dim, s["old"]["value"])}" was superseded by "{val_label(dim, s["new"]["value"])}" ({s["kind"].lower()}). Record updated — no contradiction remains.',
                                     resolution=f'Superseded by {s["new"]["dept"]} · {fmt_ts(s["new"]["ts"])}',
                                     depts=sorted({s["old"]["dept"], s["new"]["dept"]}), created=s["new"]["ts"], delta=None))
            continue
        # cross-partition relatedness gate
        best, pair = 0.0, None
        for i in range(len(parts_list)):
            for j in range(i + 1, len(parts_list)):
                for a in parts_list[i][1]:
                    for b in parts_list[j][1]:
                        if a["msg_id"] == b["msg_id"]: continue
                        s = sim(a, b)
                        if s > best: best, pair = s, (a, b)
        if pair is None or best + 0.15 < thr_eff: continue
        a, b = pair
        va, vb = a["value"], b["value"]
        delta = None; ok = True
        base = min(a["base_conf"], b["base_conf"])
        if dim.endswith("_date"):
            delta = abs((va - vb).days)
            if delta < P["dmin"]: ok = False
            sev = "Critical" if delta >= 5 else "High"
        elif dim == "budget":
            lo, hi = min(va, vb), max(va, vb); delta = (hi - lo) / max(lo, 1)
            sev = "High" if delta > 0.25 else "Medium"
        elif dim in ("exec_status", "pricing_status"): sev = "Critical"
        elif dim.startswith("vendor"): sev = "High"
        elif dim.startswith("owner:"): sev = "Medium"
        else: sev = "Medium"
        conf = min(0.98, base + 0.08 * best + (0.04 if a["dept"] != b["dept"] else 0.0))
        if not ok or conf < P["cmin"]: continue
        quotes = [sorted(p[1], key=lambda c: c["ts"])[-1] for p in parts_list][:3]
        citations = [c for p in parts_list for c in p[1]]
        depts = sorted({c["dept"] for c in citations})
        vtxt = " vs ".join(val_label(dim, p[0]) for p in parts_list)
        if dim.endswith("_date"):
            expl = f'{depts[0]} and {depts[-1]} give different dates for the same milestone: {vtxt} — a {delta}-day gap.'
        elif dim == "budget":
            expl = f"Conflicting budget figures: {vtxt} — a {delta*100:.0f}% spread beyond tolerance."
        elif dim in ("exec_status", "pricing_status"):
            expl = f"One authorized thread says PROCEED while another enforces a HOLD ({label.lower()})."
        elif dim.startswith("owner:"):
            expl = f"Two different owners are assigned to the same responsibility: {vtxt}."
        else:
            expl = f"Divergent instructions for {label.lower()}: {vtxt}."
        findings.append(dict(fid=f"{proj}:{dim}", kind="Contradiction", project=proj, dim=dim, label=label,
                             severity=sev, confidence=conf, status="open", quotes=quotes, citations=citations,
                             explanation=expl, resolution=None, depts=depts,
                             created=max(c["ts"] for c in citations), delta=delta))
    # ---- ambiguities (dedup by project+slot; resolved when a concrete owner appears) ----
    amb_groups = defaultdict(list)
    for a in ambs: amb_groups[(a["project"], a["slot"])].append(a)
    owner_claims = [c for c in claims if c["active"] and c["dim"].startswith("owner:")]
    for (proj, slot), alist in amb_groups.items():
        first = sorted(alist, key=lambda a: a["ts"])[0]
        filler = next((c for c in owner_claims if c["project"] == proj and c["dim"] == "owner:" + slot and c["ts"] > first["ts"]), None)
        kinds = []
        if any(a["vague_owner"] for a in alist): kinds.append("no named owner")
        if any(a["vague_time"] for a in alist): kinds.append("vague timing / soft commitment")
        sev = "Medium" if "no named owner" in kinds else "Low"
        findings.append(dict(fid=f"{proj}:amb:{slot}", kind="Ambiguity", project=proj, dim="owner:" + slot,
                             label="Unclear responsibility · " + slot.replace("_", " "), severity=sev,
                             confidence=0.78, status="resolved_auto" if filler else "open",
                             quotes=[first], citations=alist + ([filler] if filler else []),
                             explanation="Instruction lacks " + " and ".join(kinds) + ". Accountability cannot be traced to a person or date.",
                             resolution=(f'Owner named: {filler["value"]} ({filler["dept"]} · {fmt_ts(filler["ts"])})' if filler else None),
                             depts=sorted({a["dept"] for a in alist}), created=first["ts"], delta=None))
    findings.sort(key=lambda f: (-SEV_W[f["severity"]] if f["status"] in ("open", "drafted") else 1, -f["confidence"]))
    return dict(findings=findings, supports=supports, supersedes=supersedes, claims=claims,
                n_claims=len(claims), latency=(time.perf_counter() - t0) * 1000)

def apply_meta(findings):
    meta = st.session_state.meta
    for f in findings:
        m = meta.get(f["fid"])
        if m and f["status"] == "open":
            f["status"] = m.get("status", "open")
            f["resolution"] = m.get("note") or f["resolution"]
        f["draft"] = (m or {}).get("draft")
    return findings

def alignment(findings):
    pen = sum(SEV_W[f["severity"]] for f in findings if f["status"] in ("open", "drafted"))
    score = max(0, 100 - pen)
    label = "Aligned" if score >= 85 else "Converging" if score >= 65 else "At risk" if score >= 40 else "Misaligned"
    color = C["green"] if score >= 85 else C["teal"] if score >= 65 else C["amber"] if score >= 40 else C["red"]
    return score, label, color

# ---------------------------------------------------------------------------
# CLARIFICATION DRAFTING (template NLG, citation-grounded, neutral tone)
# ---------------------------------------------------------------------------
QUESTIONS = {
    "launch_date": ["Which date is authoritative for customer-facing announcements?", "Should the campaign hold until infrastructure sign-off completes?", "Who owns the final go / no-go decision?"],
    "freeze_date": ["Which freeze date should teams plan against?", "Does the change affect downstream launch commitments?"],
    "training_date": ["Which training deadline is binding for the rollout?", "Who confirms completion before go-live?"],
    "rollout_date": ["Which go-live date is authoritative?", "Have dependent teams been notified of the change?"],
    "budget": ["Which budget figure is approved for this cycle?", "Does the higher plan have CFO sign-off, or should it be re-scoped?", "Who owns the final spend decision?"],
    "vendor_hosting": ["Which hosting platform is mandated for this workload?", "Does the enterprise cloud policy allow an exception here?", "Who approves the final architecture decision?"],
    "vendor_database": ["Which database standard applies to this project?", "Who owns the exception process if a deviation is needed?"],
    "exec_status": ["Is the workstream cleared to proceed, or does the hold still apply?", "What exit criteria lift the hold, and who verifies them?"],
    "pricing_status": ["May pricing be shared externally before the compliance review completes?", "Which teams must pause outbound materials, and until what date?"],
    "scope": ["Is the rollout global or EU-only for phase 1?", "Who approves the region scope, and where is it recorded?"],
    "owner": ["Who is the single accountable owner for this responsibility?", "Was the handover formally completed and communicated to both teams?"],
    "amb": ["Who is the named owner for this task?", "By what date will it be delivered?", "Where should the decision be recorded so all teams see it?"],
}
def draft_for(f, msg_by_id, clock):
    dimkey = "amb" if f["kind"] == "Ambiguity" else f["dim"].split(":")[0]
    qs = QUESTIONS.get(dimkey, QUESTIONS["owner"])
    leads = []
    for d in f["depts"]:
        n = DEPT_LEAD.get(d, d)
        leads.append(author_code(n, d) + " (" + DEPTS[d] + ")" if shield_on() else f"{n} ({DEPTS[d]})")
    vals = " vs ".join(val_label(f["dim"], q["value"]) for q in f["quotes"])
    subj = f"[Clarification needed] {PROJECTS[f['project']]['name']} — {f['label']}" + (f" ({vals})" if f["kind"] == "Contradiction" else "")
    lines = [f"To: {', '.join(leads)}", "Cc: Marcus Webb (Product) — proposed decision owner", f"Subject: {subj}", "",
             f"Hi team — Concord flagged a potential misalignment on {PROJECTS[f['project']]['name']} ({f['label'].lower()}).",
             "The following authorized communications appear to diverge:", ""]
    for q in f["quotes"]:
        lines.append(f"• {fmt_ts(q['ts'])} — {DEPTS[q['dept']]} ({disp_author(q['author'], q['dept'])}, {q['msg_id']}):")
        lines.append(f'    "{redact(q["text"])}"')
    lines += ["", f"Observed divergence: {vals}." if f["kind"] == "Contradiction" else "The instruction cannot currently be traced to a named owner or a firm date.", "", "Could you confirm:"]
    lines += [f"{i+1}) {q}" for i, q in enumerate(qs)]
    deadline = (clock + timedelta(hours=48)).strftime("%b %d, %H:%M")
    lines += ["", f"Please reply by {deadline} so the project record can be updated for all teams.",
              "", "— Drafted by Concord from the cited sources. Neutral phrasing; no intent is inferred.",
              "   HUMAN REVIEW REQUIRED: nothing is sent until a person approves this request."]
    return "\n".join(lines)

# ---------------------------------------------------------------------------
# SYNTHETIC CORPUS — Meridian Labs (fictional), Dec 07–11 2026
# ---------------------------------------------------------------------------
def M(mid, ts, dept, author, chan, subj, body):
    return dict(id=mid, ts=datetime.fromisoformat(ts), dept=dept, author=author, channel=chan, subject=subj, body=body)

SEED = [
 M("m01","2026-12-07T09:02","ENG","Priya Raman","email","Atlas cutover plan — final",
   "Team, the Atlas cutover freeze begins December 18. Production launch is locked for January 8. Do not schedule customer announcements before January 8. QA sign-off is owned by Lena Kovacs."),
 M("m02","2026-12-07T10:15","PRD","Marcus Webb","message","Atlas launch readiness",
   "Confirming the Atlas production launch on January 8. Rollback rehearsal scheduled January 5. Someone should own the rollback runbook soon."),
 M("m03","2026-12-07T14:40","MKT","Diego Fuentes","email","Atlas launch campaign — dates locked",
   "The Atlas launch campaign goes live December 29. Press embargo lifts December 29 — please schedule all customer announcement emails for December 29. Campaign budget is $85k, approved by growth leadership."),
 M("m04","2026-12-07T16:05","FIN","Hannah Cole","email","Q1 campaign spend caps",
   "Reminder: the Atlas campaign budget cap is $60k for this cycle. Any spend above the cap requires CFO approval. Please plan accordingly."),
 M("m05","2026-12-08T09:30","ENG","Tom Becker","message","Atlas hosting decision",
   "We will host the Atlas production stack on AWS. Terraform modules are ready; provisioning starts Thursday."),
 M("m06","2026-12-08T11:12","OPS","Ravi Nair","announcement","Enterprise cloud policy — effective immediately",
   "All new production workloads must run on Azure under the renewed enterprise agreement. Do not provision new AWS accounts. This includes the Atlas migration and all Q1 workloads."),
 M("m07","2026-12-08T13:45","PRD","Marcus Webb","message","Atlas QA ownership",
   "Per the steering group, QA sign-off for Atlas is assigned to Marcus Webb. Lena is moving to Helios."),
 M("m08","2026-12-08T15:20","PRD","Sofia Lind","announcement","Helios GA — approved",
   "Helios GA is approved for January 15. Rollout covers all regions. Pricing will be published after legal review."),
 M("m09","2026-12-08T16:47","SAL","Jordan Pike","email","Helios enterprise previews",
   "Great news — I'm telling enterprise clients Helios is GA January 12, EU only for phase 1. Please share the new pricing sheet with prospects this week so we can close Q1 deals."),
 M("m10","2026-12-09T09:05","LEG","Elena Marsh","email","Helios pricing disclosure — compliance hold",
   "Do not share Helios pricing externally until the compliance review completes on January 9. This applies to sales decks and prospect emails."),
 M("m11","2026-12-09T10:30","OPS","Ravi Nair","message","Northstar CRM rollout",
   "Northstar CRM rollout proceeds Monday December 14. Training must be completed by December 11; Priya Raman owns training delivery."),
 M("m12","2026-12-09T11:55","LEG","Elena Marsh","email","Northstar security review — hold",
   "The Northstar CRM security review is still open. Do not proceed with the rollout until the review is closed. Earliest closure estimate is December 18."),
 M("m13","2026-12-09T13:10","MKT","Aisha Bello","message","Helios launch assets",
   "Marketing should probably prepare the Helios launch assets sometime before GA. We can figure out the owner later."),
 M("m14","2026-12-09T14:25","FIN","Hannah Cole","announcement","Atlas vendor invoicing",
   "Reminder: submit Atlas vendor invoices by December 22 so they land in this fiscal year. The launch date remains January 8 as published by Engineering."),
 M("m15","2026-12-09T15:40","ENG","Priya Raman","message","Atlas freeze reminder",
   "Reconfirming the Atlas code freeze on December 18 and launch on January 8. Please hold all customer-facing announcements until launch day."),
 M("m16","2026-12-09T16:20","SAL","Jordan Pike","message","Northstar client comms",
   "Once Northstar goes live I'll send the client migration guide. Rollout training completed by December 11 works for the sales team."),
 M("m18","2026-12-09T18:00","OPS","Ravi Nair","message","Atlas account provisioning",
   "Provisioning the Atlas Azure subscription this week per enterprise policy. Access requests go through the standard queue."),
]
EVENTS = [
 M("m17","2026-12-10T08:10","PRD","Sofia Lind","email","Northstar go-live — correction",
   "Correction: Northstar go-live moves to December 21. This supersedes the earlier December 14 plan; please disregard previous rollout notes."),
 M("e01","2026-12-10T08:45","MKT","Diego Fuentes","email","Re: Atlas campaign timing",
   "To be clear, the Atlas campaign and all customer emails go live December 29 as planned. The embargo calendar is already booked with press."),
 M("e02","2026-12-10T09:20","ENG","Priya Raman","email","Re: Atlas campaign timing",
   "Engineering cannot support a December 29 launch. The Atlas production launch remains January 8; infrastructure sign-off completes January 6."),
 M("e03","2026-12-10T10:05","FIN","Hannah Cole","message","Atlas budget clarification",
   "The $60k Atlas cap stands. The $85k campaign plan exceeds the approved cap by $25k and needs CFO review before any spend."),
 M("e04","2026-12-10T11:30","PRD","Marcus Webb","message","Helios scope question",
   "Seeing conflicting region plans for Helios — product says all regions, sales is quoting EU only. Flagging for clarification before we publish anything."),
 M("e05","2026-12-10T13:00","SAL","Jordan Pike","email","Helios pricing follow-up",
   "Understood on the compliance hold — pausing pricing emails until January 9. GA date for our decks stays January 12 unless product confirms otherwise."),
 M("e06","2026-12-10T14:15","OPS","Ravi Nair","message","Northstar security review update",
   "Security review closed today — the Northstar rollout is approved to proceed. Updated go-live is December 21 per product's correction."),
 M("e07","2026-12-10T15:40","MKT","Aisha Bello","email","Helios assets — plan",
   "I will own the Helios launch asset production, delivering final files by January 8. This resolves my earlier note."),
 M("e08","2026-12-11T09:10","LEG","Elena Marsh","announcement","Helios pricing — review on track",
   "Compliance review completes January 9 as scheduled. Pricing remains under hold until then; the approved GA date is January 15."),
 M("e09","2026-12-11T10:30","FIN","Hannah Cole","message","Atlas spend update",
   "Update: CFO approved a revised Atlas budget of $75k, replacing the $60k cap. Marketing must re-plan accordingly."),
 M("e10","2026-12-11T11:45","PRD","Marcus Webb","announcement","Weekly alignment digest",
   "Atlas launch remains January 8 across all teams. Helios GA is January 15, all regions. Northstar go-live is December 21. Thanks all for closing the loop this week."),
]
TEMPLATES = {
    "Launch date change": "The {name} launch goes live January 12. Please schedule all customer announcements for January 12.",
    "Hold order": "Do not proceed with the {name} rollout until further notice. Pause all deployment activity.",
    "Proceed order": "The {name} rollout is approved to proceed this week.",
    "Owner reassignment": "QA sign-off for {name} is assigned to Jordan Pike effective immediately.",
    "Budget revision": "The {name} budget cap is $45k for this cycle.",
    "Vague instruction": "Someone should handle the {name} rollback plan soon. We can figure out the owner later.",
    "Vendor switch": "We will host {name} production on GCP starting next sprint.",
    "Custom": "",
}
def sample_rows():
    return [
        dict(timestamp="2026-12-11T14:00", department="OPS", author="Ravi Nair", channel="message",
             subject="Northstar training rescheduled",
             body="Training must be completed by December 15 to match the December 21 go-live."),
        dict(timestamp="2026-12-11T14:20", department="ENG", author="Tom Becker", channel="message",
             subject="Atlas rehearsal confirmed",
             body="Atlas rollback rehearsal confirmed for January 5 with the full on-call roster."),
        dict(timestamp="2026-12-11T15:05", department="MKT", author="Aisha Bello", channel="email",
             subject="Helios campaign teasers",
             body="Helios campaign teasers go live January 12 to line up with the sales decks."),
    ]

# ---------------------------------------------------------------------------
# STATE
# ---------------------------------------------------------------------------
def init_state():
    if st.session_state.get("booted"): return
    st.session_state.booted = True
    st.session_state.messages = copy.deepcopy(SEED)
    st.session_state.meta = {}
    st.session_state.scopes = set(DEPTS)
    st.session_state.last_res = None
    st.session_state.audit = [dict(ts=datetime.now(), role="System", action="Workspace seeded", detail="17 authorized synthetic communications loaded")]
    st.session_state.sim = dict(i=0, playing=True, last=time.time(), known={}, flash=set())
    st.session_state.feed = [
        dict(ts=SEED[-1]["ts"], icon="🛰️", tone="info", text="Workspace seeded — 17 authorized communications analyzed"),
        dict(ts=SEED[-1]["ts"], icon="🚨", tone="bad", text="8 contradictions · 2 ambiguities flagged across 3 projects"),
        dict(ts=SEED[-1]["ts"], icon="▶️", tone="good", text="Live replay started — 11 events queued from Dec 10–11"),
    ]
    st.session_state.undo = []
    st.session_state.counter = 0
    st.session_state.cmp_body = TEMPLATES["Launch date change"].format(name=PROJECTS["atlas"]["name"])
    st.session_state["eval"] = run_eval(0.18, "Balanced", SEED)

def snapshot(label):
    st.session_state.undo.append(dict(label=label, messages=copy.deepcopy(st.session_state.messages),
                                      meta=copy.deepcopy(st.session_state.meta), sim=copy.deepcopy(st.session_state.sim),
                                      feed=copy.deepcopy(st.session_state.feed)))
    if len(st.session_state.undo) > 12: st.session_state.undo.pop(0)

def undo_pop():
    if not st.session_state.undo: return
    s = st.session_state.undo.pop()
    st.session_state.messages = s["messages"]; st.session_state.meta = s["meta"]
    st.session_state.sim = s["sim"]; st.session_state.feed = s["feed"]
    st.session_state.sim["last"] = time.time()
    log_audit("Undo", s["label"]); st.toast(f"Undone: {s['label']}", icon="↩️")

def log_audit(action, detail):
    st.session_state.audit.append(dict(ts=datetime.now(), role=st.session_state.get("role", "Analyst"), action=action, detail=detail))

def feed_add(icon, tone, text, ts):
    st.session_state.feed.append(dict(ts=ts, icon=icon, tone=tone, text=text))
    if len(st.session_state.feed) > 60: st.session_state.feed.pop(0)

def sim_clock():
    return max((m["ts"] for m in st.session_state.messages), default=datetime(2026, 12, 9, 18, 0))

def ingest_one():
    sim = st.session_state.sim
    if sim["i"] >= len(EVENTS): return
    m = copy.deepcopy(EVENTS[sim["i"]]); sim["i"] += 1; sim["last"] = time.time()
    st.session_state.messages.append(m)
    feed_add(CHAN_ICON.get(m["channel"], "📨"), "info", f'{m["dept"]} · {disp_author(m["author"], m["dept"])} — "{m["subject"]}" ingested', m["ts"])

def reset_workspace():
    snapshot("Restart replay")
    st.session_state.messages = copy.deepcopy(SEED); st.session_state.meta = {}
    st.session_state.sim = dict(i=0, playing=True, last=time.time(), known={}, flash=set())
    st.session_state.feed = [dict(ts=SEED[-1]["ts"], icon="🔄", tone="info", text="Replay restarted — workspace restored to Dec 09, 18:00")]
    log_audit("Restart replay", "Seed corpus restored; 11 events re-queued")
    st.toast("Replay restarted", icon="🔄")

def diff_feed(res):
    sim = st.session_state.sim
    cur = {f["fid"]: f for f in res["findings"]}
    known = sim.get("known", {})
    flash = set()
    for fid, f in cur.items():
        prev = known.get(fid)
        if prev is None and f["status"] == "open":
            flash.add(fid)
            icon, tone = ("🚨", "bad") if f["kind"] == "Contradiction" else ("⚠️", "warn")
            feed_add(icon, tone, f'{f["kind"]} · {PROJECTS[f["project"]]["name"]} — {f["label"]}', f["created"])
        elif prev == "open" and f["status"] == "resolved_auto":
            flash.add(fid)
            feed_add("✅", "good", f'Auto-resolved · {PROJECTS[f["project"]]["name"]} — {f["label"]} ({f["resolution"] or "superseded"})', sim_clock())
    sim["known"] = {fid: f["status"] for fid, f in cur.items()}
    sim["flash"] = flash

# ---------------------------------------------------------------------------
# EVALUATION SUITE — labeled pairs run through the real engine
# ---------------------------------------------------------------------------
def run_eval(thr, sens, live_msgs):
    t0 = time.perf_counter()
    def mk(mid, dept, author, subj, body, day=7, h=9):
        return dict(id=mid, ts=datetime(2026, 12, day, h, 0), dept=dept, author=author, channel="email", subject=subj, body=body)
    cases = [
        ("Launch date divergence", "Contradiction", [mk("t1a","ENG","Priya Raman","Atlas plan","Atlas production launch is locked for January 8."), mk("t1b","MKT","Diego Fuentes","Atlas campaign","The Atlas launch campaign goes live December 29.")], "core date rule"),
        ("Same date, different phrasing", "Consistent", [mk("t2a","ENG","Priya Raman","Atlas plan","Atlas production launch is locked for January 8."), mk("t2b","PRD","Marcus Webb","Atlas readiness","Confirming the Atlas launch on January 8.")], "value normalization"),
        ("Hosting vendor divergence", "Contradiction", [mk("t3a","ENG","Tom Becker","Atlas hosting","We will host the Atlas production stack on AWS."), mk("t3b","OPS","Ravi Nair","Cloud policy","All Atlas production workloads must run on Azure under the enterprise agreement.")], "vendor slot rule"),
        ("Budget cap divergence", "Contradiction", [mk("t4a","MKT","Diego Fuentes","Atlas campaign","Atlas campaign budget is $85k this cycle."), mk("t4b","FIN","Hannah Cole","Spend caps","The Atlas campaign budget cap is $60k for this cycle.")], "numeric tolerance"),
        ("Budget agreement", "Consistent", [mk("t5a","FIN","Hannah Cole","Caps","The Atlas budget cap is $60k for this cycle."), mk("t5b","PRD","Sofia Lind","Planning","Confirmed: Atlas cap is $60k for planning.")], "tolerance merge"),
        ("Owner divergence", "Contradiction", [mk("t6a","ENG","Priya Raman","QA","Atlas QA sign-off is owned by Lena Kovacs."), mk("t6b","PRD","Marcus Webb","QA","Atlas QA sign-off is assigned to Marcus Webb.")], "responsibility rule"),
        ("Pricing hold vs share", "Contradiction", [mk("t7a","LEG","Elena Marsh","Helios pricing","Do not share Helios pricing until the compliance review completes."), mk("t7b","SAL","Jordan Pike","Helios deals","Please share the Helios pricing sheet with prospects this week.")], "polarity rule"),
        ("Proceed vs hold", "Contradiction", [mk("t8a","OPS","Ravi Nair","Northstar","Northstar rollout proceeds Monday December 14."), mk("t8b","LEG","Elena Marsh","Northstar hold","Do not proceed with the Northstar rollout until the review is closed.")], "execution polarity"),
        ("Scope divergence", "Contradiction", [mk("t9a","PRD","Sofia Lind","Helios GA","Helios rollout covers all regions."), mk("t9b","SAL","Jordan Pike","Helios preview","Helios is EU only for phase 1.")], "scope rule"),
        ("Different milestones, same project", "Consistent", [mk("t10a","ENG","Priya Raman","Atlas","Atlas production launch is locked for January 8."), mk("t10b","ENG","Tom Becker","Atlas freeze","The Atlas code freeze begins December 18.")], "dimension separation"),
        ("Negated date rejection", "Consistent", [mk("t11a","ENG","Priya Raman","Atlas","Atlas production launch is locked for January 8."), mk("t11b","ENG","Tom Becker","Atlas reply","Engineering cannot support a December 29 launch. The Atlas launch remains January 8.")], "negation guard"),
        ("Explicit correction", "Superseded", [mk("t12a","OPS","Ravi Nair","Northstar","Northstar go-live is December 14."), mk("t12b","PRD","Sofia Lind","Correction","Correction: Northstar go-live moves to December 21. This supersedes the earlier December 14 plan.", day=8)], "supersede guard"),
        ("Unrelated projects", "No link", [mk("t13a","ENG","Priya Raman","Atlas","Atlas production launch is locked for January 8."), mk("t13b","PRD","Sofia Lind","Helios","Helios GA is approved for January 15.")], "project scoping"),
        ("Vague owner", "Ambiguity", [mk("t14a","PRD","Marcus Webb","Atlas rollback","Someone should own the Atlas rollback runbook soon.")], "owner-gap signal"),
        ("Soft commitment", "Ambiguity", [mk("t15a","MKT","Aisha Bello","Helios assets","Marketing should probably prepare the Helios launch assets sometime before GA.")], "soft-modality signal"),
        ("Cross-dept deadline agreement", "Consistent", [mk("t16a","OPS","Ravi Nair","Northstar","Northstar training must be completed by December 11."), mk("t16b","SAL","Jordan Pike","Northstar","Training completed by December 11 works for the sales team.")], "aligned link"),
        ("Multi-claim precision", "Consistent", [mk("t17a","FIN","Hannah Cole","Atlas invoicing","Submit Atlas vendor invoices by December 22. The Atlas launch date remains January 8."), mk("t17b","ENG","Priya Raman","Atlas","Atlas production launch is locked for January 8.")], "window routing"),
        ("Reported speech", "No link", [mk("t18a","PRD","Sofia Lind","Helios GA","Helios rollout covers all regions."), mk("t18b","PRD","Marcus Webb","Helios scope","Seeing conflicting Helios plans — product says all regions, sales is quoting EU only.")], "reported-speech guard"),
    ]
    rows, tp, fp, fn, tn = [], 0, 0, 0, 0
    match_ok = match_n = amb_ok = amb_n = 0
    scopes = set(DEPTS)
    for name, expected, msgs, note in cases:
        r = analyze(msgs, thr, sens, scopes)
        open_c = [f for f in r["findings"] if f["kind"] == "Contradiction" and f["status"] == "open"]
        open_a = [f for f in r["findings"] if f["kind"] == "Ambiguity" and f["status"] == "open"]
        sup = [f for f in r["findings"] if f["kind"] == "Superseded"]
        pred = "Contradiction" if open_c else "Ambiguity" if open_a else "Superseded" if sup else "Consistent" if r["supports"] else "No link"
        conf = max([f["confidence"] for f in open_c + open_a + sup], default=(max((s["sim"] for s in r["supports"]), default=0.0)))
        ok = pred == expected
        rows.append(dict(name=name, expected=expected, pred=pred, conf=conf, ok=ok, note=note))
        if expected == "Ambiguity":
            amb_n += 1; amb_ok += int(ok)
        else:
            if expected == "Contradiction" and pred == "Contradiction": tp += 1
            elif expected == "Contradiction": fn += 1
            elif pred == "Contradiction": fp += 1
            else: tn += 1
        if len(msgs) == 2:
            match_n += 1
            ca, cb = extract(msgs[0])[0], extract(msgs[1])[0]
            same_proj = any(a["project"] == b["project"] for a in ca for b in cb)
            related = same_proj and bool(r["supports"] or open_c or sup)
            match_ok += int(related == same_proj)
    # citation integrity on the LIVE workspace
    live = analyze(live_msgs, thr, sens, scopes)
    by_id = {m["id"]: m for m in live_msgs}
    checks = passed = 0
    for f in live["findings"]:
        for c in f["citations"]:
            checks += 1
            m = by_id.get(c["msg_id"])
            if m and c["text"] in m["body"] and c["ts"] == m["ts"]: passed += 1
    prec = tp / (tp + fp) if tp + fp else 1.0
    rec = tp / (tp + fn) if tp + fn else 1.0
    f1 = 2 * prec * rec / (prec + rec) if prec + rec else 0.0
    return dict(rows=rows, tp=tp, fp=fp, fn=fn, tn=tn, prec=prec, rec=rec, f1=f1,
                match_acc=match_ok / max(match_n, 1), amb_acc=amb_ok / max(amb_n, 1),
                cite=passed / max(checks, 1), cite_n=checks, runtime=(time.perf_counter() - t0) * 1000,
                thr=thr, sens=sens, at=datetime.now())

# ---------------------------------------------------------------------------
# CSS — the artifact's own visual language
# ---------------------------------------------------------------------------
CSS = """<style>
@import url('https://fonts.googleapis.com/css2?family=Space+Grotesk:wght@400;500;600;700&family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;600&display=swap');
:root{--bg:#060A13;--bg1:#0B1322;--surf:#101B30;--surf2:#16233C;--line:rgba(125,165,255,.16);
--cyan:#29D8FF;--teal:#2DD4BF;--blue:#4D8DFF;--violet:#8B7CFF;--magenta:#FF4D8D;--red:#FF5D6C;
--amber:#FFB224;--green:#3DDC97;--ink:#EAF2FF;--mut:#93A7C9;--faint:#5E7396;}
*{scrollbar-width:thin;scrollbar-color:#3D5A8A #0B1322;}
*::-webkit-scrollbar{width:10px;height:10px;}
*::-webkit-scrollbar-track{background:#0B1322;border-radius:8px;}
*::-webkit-scrollbar-thumb{background:linear-gradient(180deg,#29D8FF,#8B7CFF);border-radius:8px;border:2px solid #0B1322;}
*::-webkit-scrollbar-thumb:hover{background:linear-gradient(180deg,#FF4D8D,#8B7CFF);}
html,body,[class*="css"]{font-family:'Inter',system-ui,sans-serif;}
.stApp{background:#060A13;color:var(--ink);}
.stApp::before{content:"";position:fixed;inset:-15%;z-index:0;pointer-events:none;
background:radial-gradient(640px 420px at 14% 8%,rgba(41,216,255,.13),transparent 62%),
radial-gradient(720px 520px at 88% 92%,rgba(255,77,141,.10),transparent 62%),
radial-gradient(520px 420px at 72% 18%,rgba(139,124,255,.11),transparent 60%);
animation:cc-drift 30s ease-in-out infinite alternate;}
.stApp::after{content:"";position:fixed;inset:0;z-index:0;pointer-events:none;opacity:.5;
background-image:linear-gradient(rgba(125,165,255,.045) 1px,transparent 1px),linear-gradient(90deg,rgba(125,165,255,.045) 1px,transparent 1px);
background-size:44px 44px;mask-image:radial-gradient(ellipse at 50% 20%,black 30%,transparent 80%);}
@keyframes cc-drift{to{transform:translate(2%,-2%) rotate(1.2deg);}}
.block-container{position:relative;z-index:1;padding-top:1.1rem;padding-bottom:3rem;max-width:1500px;}
[data-testid="stHeader"]{background:transparent;}
#MainMenu,footer,[data-testid="stToolbar"]{visibility:hidden;display:none;}
[data-testid="stSidebar"]{background:linear-gradient(180deg,#0B1526,#0A1120);border-right:1px solid var(--line);}
[data-testid="stSidebar"] *{color:var(--ink);}
[data-testid="stSidebar"] [data-testid="stWidgetLabel"] p{color:#C7D6EE !important;font-size:.84rem;font-weight:600;}
[data-testid="stSidebarCollapsedControl"] button,[data-testid="stExpandSidebarButton"]{color:var(--cyan) !important;}
h1,h2,h3{font-family:'Space Grotesk',sans-serif;color:var(--ink);}
p,li,span,label{color:inherit;}
[data-testid="stMarkdownContainer"] p{color:#D6E2F5;}
[data-testid="stWidgetLabel"] p{color:#C7D6EE !important;font-weight:600;font-size:.86rem;}
[data-testid="stCaptionContainer"],.stCaption{color:var(--mut) !important;}
a{color:var(--cyan);}
button:focus-visible,input:focus-visible,textarea:focus-visible{outline:2px solid var(--cyan) !important;outline-offset:2px;}
.stButton>button,[data-testid="stBaseButton-secondary"],[data-testid="stBaseButton-primary"],[data-testid="stDownloadButton"] button{
border-radius:10px;font-weight:600;font-family:'Inter';transition:all .18s ease;border:1px solid rgba(125,165,255,.25);
background:#121F38;color:var(--ink);}
.stButton>button:hover,[data-testid="stDownloadButton"] button:hover{border-color:var(--cyan);color:var(--cyan);
box-shadow:0 4px 18px rgba(41,216,255,.18);transform:translateY(-1px);}
.stButton>button[kind="primary"],[data-testid="stBaseButton-primary"]{background:linear-gradient(90deg,#29D8FF,#4D8DFF) !important;
color:#041018 !important;border:none !important;box-shadow:0 4px 20px rgba(41,216,255,.28);}
.stButton>button[kind="primary"]:hover,[data-testid="stBaseButton-primary"]:hover{filter:brightness(1.12);color:#041018 !important;transform:translateY(-1px);}
.stButton>button:disabled{opacity:.4;transform:none;box-shadow:none;}
[data-testid="stTextInput"] input,[data-testid="stTextArea"] textarea,[data-baseweb="input"],[data-baseweb="base-input"]{
background:#0D1830 !important;color:var(--ink) !important;border-color:rgba(125,165,255,.22) !important;border-radius:10px !important;}
[data-testid="stTextArea"] textarea{font-family:'JetBrains Mono',monospace !important;font-size:.82rem !important;line-height:1.55 !important;}
[data-baseweb="select"]>div{background:#0D1830 !important;border-color:rgba(125,165,255,.22) !important;color:var(--ink) !important;border-radius:10px !important;}
[data-baseweb="select"] span{color:var(--ink) !important;}
[data-baseweb="popover"] ul,[data-baseweb="menu"]{background:#0F1A2E !important;border:1px solid var(--line) !important;}
[data-baseweb="menu"] li:hover,[role="option"]:hover{background:#1B2C4A !important;}
[data-baseweb="tag"]{background:#1B2C4A !important;border:1px solid rgba(41,216,255,.35) !important;}
[data-baseweb="tag"] span{color:var(--cyan) !important;}
[data-baseweb="slider"]>div{background:#1B2C4A !important;}
[data-baseweb="slider"]>div>div{background:linear-gradient(90deg,#29D8FF,#8B7CFF) !important;}
[data-baseweb="slider"] [role="slider"]{background:#EAF2FF !important;border:2px solid var(--cyan) !important;box-shadow:0 0 0 5px rgba(41,216,255,.15) !important;}
[data-testid="stSliderTickBar"]{color:var(--faint) !important;}
[data-baseweb="checkbox"] [aria-checked="true"],[role="switch"][aria-checked="true"],[data-testid="stToggle"] [aria-checked="true"]{background-color:rgba(41,216,255,.85) !important;border-color:var(--cyan) !important;}
[data-baseweb="checkbox"] svg{fill:#041018 !important;}
[data-baseweb="radio"] [aria-checked="true"]>div:first-child{background-color:var(--cyan) !important;border-color:var(--cyan) !important;}
[data-baseweb="tab-list"]{gap:2px;border-bottom:1px solid var(--line);}
[data-baseweb="tab"]{color:var(--mut) !important;font-weight:600;font-family:'Space Grotesk';letter-spacing:.01em;background:transparent !important;}
[data-baseweb="tab"]:hover{color:var(--cyan) !important;}
[aria-selected="true"][data-baseweb="tab"]{color:var(--cyan) !important;}
[data-baseweb="tab-highlight"]{background:linear-gradient(90deg,#29D8FF,#8B7CFF) !important;height:3px !important;border-radius:2px;}
[data-baseweb="tab-border"]{background:var(--line) !important;}
[data-testid="stExpander"]{background:#0E1930;border:1px solid var(--line);border-radius:12px;}
[data-testid="stExpander"] summary p{color:#C7D6EE !important;font-weight:600;}
[data-testid="stExpander"] summary:hover p{color:var(--cyan) !important;}
[data-testid="stFileUploaderDropzone"]{background:#0D1830 !important;border:1px dashed rgba(125,165,255,.4) !important;border-radius:12px;}
[data-testid="stFileUploaderDropzoneInstructions"] span,[data-testid="stFileUploaderDropzoneInstructions"] small{color:var(--mut) !important;}
[data-testid="stCodeBlock"] pre{background:#0A1426 !important;border:1px solid var(--line);border-radius:10px;}
[data-testid="stCodeBlock"] code{color:#C9E8FF !important;font-family:'JetBrains Mono',monospace !important;font-size:.78rem !important;}
[data-testid="stAlert"]{background:#0E1930 !important;border:1px solid var(--line) !important;border-radius:12px;color:#DCE6F5 !important;}
.cc-mono{font-family:'JetBrains Mono',monospace;}
.cc-mut{color:var(--mut);} .cc-faint{color:var(--faint);}
.cc-card{background:linear-gradient(160deg,#101B30,#0D1628);border:1px solid var(--line);border-radius:16px;padding:18px 20px;
animation:cc-rise .5s ease both;position:relative;overflow:hidden;}
@keyframes cc-rise{from{opacity:0;transform:translateY(14px);}to{opacity:1;transform:none;}}
.cc-hdr{display:flex;align-items:center;gap:16px;flex-wrap:wrap;padding:14px 20px;margin-bottom:14px;
background:linear-gradient(120deg,rgba(41,216,255,.08),rgba(139,124,255,.07) 55%,rgba(255,77,141,.06));
border:1px solid var(--line);border-radius:18px;animation:cc-rise .45s ease both;}
.cc-brand{font-family:'Space Grotesk';font-weight:700;font-size:1.55rem;letter-spacing:.14em;color:var(--ink);}
.cc-brand em{font-style:normal;background:linear-gradient(90deg,#29D8FF,#8B7CFF,#FF4D8D);-webkit-background-clip:text;background-clip:text;color:transparent;}
.cc-tag{font-size:.78rem;color:var(--mut);letter-spacing:.06em;text-transform:uppercase;}
.cc-chip{display:inline-flex;align-items:center;gap:6px;padding:3px 10px;border-radius:999px;font-size:.72rem;font-weight:600;
border:1px solid var(--line);background:#0D1830;color:#C7D6EE;white-space:nowrap;}
.cc-dot{width:8px;height:8px;border-radius:50%;display:inline-block;}
.cc-pulse{animation:cc-pulse 1.6s ease-in-out infinite;}
@keyframes cc-pulse{0%,100%{box-shadow:0 0 0 0 rgba(61,220,151,.5);}50%{box-shadow:0 0 0 6px rgba(61,220,151,0);}}
.cc-pulse-red{animation:cc-pulser 1.4s ease-in-out infinite;}
@keyframes cc-pulser{0%,100%{box-shadow:0 0 0 0 rgba(255,93,108,.55);}50%{box-shadow:0 0 0 7px rgba(255,93,108,0);}}
.cc-alert{display:flex;align-items:center;gap:12px;padding:10px 16px;border-radius:12px;margin-bottom:14px;font-size:.86rem;
border:1px solid rgba(255,93,108,.4);background:linear-gradient(90deg,rgba(255,93,108,.13),rgba(255,77,141,.05));color:#FFD9DE;animation:cc-rise .5s ease both;}
.cc-alert.ok{border-color:rgba(61,220,151,.4);background:linear-gradient(90deg,rgba(61,220,151,.12),rgba(45,212,191,.04));color:#CFF7E6;}
.cc-kpis{display:grid;grid-template-columns:repeat(auto-fit,minmax(165px,1fr));gap:12px;margin:14px 0;}
.cc-kpi{background:linear-gradient(160deg,#101B30,#0C1526);border:1px solid var(--line);border-radius:14px;padding:14px 16px;animation:cc-rise .5s ease both;}
.cc-kpi .v{font-family:'Space Grotesk';font-size:1.75rem;font-weight:700;line-height:1.1;}
.cc-kpi .l{font-size:.7rem;letter-spacing:.1em;text-transform:uppercase;color:var(--mut);margin-bottom:6px;font-weight:600;}
.cc-kpi .s{font-size:.72rem;color:var(--faint);margin-top:4px;}
.cc-tick{border:1px solid rgba(41,216,255,.3);background:linear-gradient(120deg,rgba(41,216,255,.09),rgba(139,124,255,.06));border-radius:16px;padding:16px 20px;}
.cc-prog{height:8px;border-radius:6px;background:#13223E;overflow:hidden;margin-top:10px;}
.cc-prog>div{height:100%;border-radius:6px;background:linear-gradient(90deg,#29D8FF,#8B7CFF,#FF4D8D);transition:width .6s ease;}
.cc-feed{max-height:430px;overflow-y:auto;padding-right:6px;}
.cc-fi{display:flex;gap:10px;padding:9px 10px;border-bottom:1px solid rgba(125,165,255,.08);font-size:.8rem;animation:cc-rise .4s ease both;}
.cc-fi .t{color:var(--faint);font-family:'JetBrains Mono';font-size:.68rem;white-space:nowrap;padding-top:2px;}
.cc-fi.bad{color:#FFC9D0;} .cc-fi.warn{color:#FFE3B3;} .cc-fi.good{color:#C9F3E1;} .cc-fi.info{color:#C4D4EE;}
.cc-fcard{border:1px solid var(--line);border-left:4px solid var(--red);border-radius:14px;padding:16px 18px;margin-bottom:6px;
background:linear-gradient(160deg,#111C33,#0D1628);animation:cc-rise .5s ease both;}
.cc-fcard.fresh{animation:cc-flash 2.4s ease both;}
@keyframes cc-flash{0%{background:rgba(41,216,255,.18);}100%{background:#0D1628;}}
.cc-sev{font-size:.66rem;font-weight:700;letter-spacing:.1em;padding:3px 9px;border-radius:6px;text-transform:uppercase;}
.cc-qgrid{display:grid;grid-template-columns:repeat(auto-fit,minmax(250px,1fr));gap:10px;margin-top:12px;}
.cc-quote{background:#0B1426;border:1px solid rgba(125,165,255,.14);border-radius:12px;padding:12px 14px;font-size:.82rem;}
.cc-quote .qm{font-size:.7rem;color:var(--mut);margin-bottom:6px;display:flex;gap:8px;flex-wrap:wrap;align-items:center;}
.cc-quote .qt{color:#E4EDFB;line-height:1.5;}
.cc-quote mark{background:rgba(255,178,36,.22);color:#FFE1A6;padding:0 3px;border-radius:4px;}
.cc-conf{height:5px;border-radius:4px;background:#13223E;width:110px;display:inline-block;vertical-align:middle;overflow:hidden;}
.cc-conf>div{height:100%;background:linear-gradient(90deg,#2DD4BF,#29D8FF);}
.cc-tbl-wrap{overflow-x:auto;border:1px solid var(--line);border-radius:12px;}
table.cc-tbl{width:100%;border-collapse:collapse;font-size:.8rem;min-width:560px;}
.cc-tbl th{background:#0E1B33;color:var(--mut);text-transform:uppercase;font-size:.66rem;letter-spacing:.09em;padding:9px 12px;text-align:left;border-bottom:1px solid var(--line);}
.cc-tbl td{padding:9px 12px;border-bottom:1px solid rgba(125,165,255,.07);color:#D6E2F5;vertical-align:top;}
.cc-tbl tr:hover td{background:rgba(41,216,255,.04);}
.cc-bar-row{display:flex;align-items:center;gap:10px;margin:7px 0;font-size:.78rem;}
.cc-bar-row .bl{width:44px;color:var(--mut);font-weight:600;font-family:'JetBrains Mono';font-size:.7rem;}
.cc-bar{flex:1;height:14px;background:#12213C;border-radius:7px;overflow:hidden;}
.cc-bar>div{height:100%;border-radius:7px;background:linear-gradient(90deg,#29D8FF,#4D8DFF);}
.cc-heat{display:grid;gap:3px;font-size:.66rem;font-family:'JetBrains Mono';}
.cc-heat div{padding:7px 4px;text-align:center;border-radius:6px;background:#0E1B33;color:var(--faint);}
.cc-sect{font-family:'Space Grotesk';font-weight:700;font-size:1.02rem;letter-spacing:.04em;margin:4px 0 10px;color:var(--ink);display:flex;align-items:center;gap:8px;}
.cc-sect::before{content:"";width:18px;height:3px;border-radius:2px;background:linear-gradient(90deg,#29D8FF,#8B7CFF);}
.cc-policy{border:1px solid rgba(61,220,151,.3);background:linear-gradient(120deg,rgba(61,220,151,.07),rgba(45,212,191,.03));border-radius:14px;padding:14px 18px;font-size:.82rem;color:#CFF7E6;}
.cc-lock{border:1px dashed rgba(255,178,36,.4);background:rgba(255,178,36,.05);border-radius:12px;padding:12px 16px;font-size:.82rem;color:#FFE3B3;}
.cc-empty{text-align:center;padding:46px 20px;border:1px dashed var(--line);border-radius:16px;color:var(--mut);}
.cc-foot{margin-top:26px;padding-top:14px;border-top:1px solid var(--line);font-size:.7rem;color:var(--faint);display:flex;gap:14px;flex-wrap:wrap;}
.cc-cm{display:grid;grid-template-columns:110px 1fr 1fr;gap:4px;max-width:420px;font-size:.78rem;}
.cc-cm div{padding:12px 8px;text-align:center;border-radius:8px;background:#0E1B33;}
.cc-cm .h{background:transparent;color:var(--mut);font-weight:600;font-size:.68rem;text-transform:uppercase;letter-spacing:.06em;}
.cc-ok{color:var(--green);font-weight:700;} .cc-bad{color:var(--red);font-weight:700;}
.cc-gwrap{border:1px solid var(--line);border-radius:16px;background:radial-gradient(700px 400px at 50% 30%,rgba(41,216,255,.05),transparent 70%),#0A1120;padding:8px;}
.cc-gwrap svg{width:100%;height:auto;display:block;}
.edge-live{stroke-dasharray:7 5;animation:cc-dash 1.1s linear infinite;}
@keyframes cc-dash{to{stroke-dashoffset:-24;}}
.node-pulse{animation:cc-np 1.6s ease-in-out infinite;transform-origin:center;}
@keyframes cc-np{0%,100%{opacity:.9;}50%{opacity:.3;}}
.cc-legend{display:flex;gap:10px;flex-wrap:wrap;margin:10px 2px;font-size:.72rem;color:var(--mut);}
.cc-msg{border:1px solid var(--line);border-radius:12px;padding:12px 14px;background:#0C1628;font-size:.83rem;}
.cc-msg .body{white-space:pre-wrap;color:#DCE6F5;line-height:1.55;margin-top:8px;}
.cc-claimchip{display:inline-block;margin:3px 4px 0 0;padding:3px 9px;border-radius:999px;font-size:.68rem;font-family:'JetBrains Mono';
background:rgba(41,216,255,.09);border:1px solid rgba(41,216,255,.3);color:#9FE8FF;}
@media (max-width:900px){.cc-brand{font-size:1.2rem;}.cc-hdr{gap:8px;}.cc-kpi .v{font-size:1.4rem;}.block-container{padding-left:.9rem;padding-right:.9rem;}}
@media (prefers-reduced-motion:reduce){*{animation:none !important;transition:none !important;}}
</style>"""
st.markdown(CSS, unsafe_allow_html=True)

# ---------------------------------------------------------------------------
# HTML BUILDERS
# ---------------------------------------------------------------------------
def chip(text, color=None, dot=False, pulse=False):
    style = f"border-color:{color}55;color:{color};" if color else ""
    d = f"<span class='cc-dot {'cc-pulse' if pulse else ''}' style='background:{color or C['cyan']}'></span>" if dot else ""
    return f"<span class='cc-chip' style='{style}'>{d}{esc(text)}</span>"

def sev_chip(sev):
    c = SEV_COLOR[sev]
    return f"<span class='cc-sev' style='background:{c}22;color:{c};border:1px solid {c}55'>{sev}</span>"

def status_chip(f):
    s = f["status"]
    if f["kind"] == "Superseded": return chip("Superseded", C["blue"], True)
    if s == "resolved_auto": return chip("Auto-resolved", C["green"], True)
    if s == "resolved": return chip("Resolved", C["green"], True)
    if s == "drafted": return chip("Draft ready", C["cyan"], True, True)
    return chip("Open", C["red"], True, True)

def quote_html(q, highlight=True):
    txt = esc(redact(q["text"]))
    v = val_label(q.get("dim", ""), q.get("value")) if "value" in q else None
    if highlight and v and v not in ("unclear",) and v in txt:
        txt = txt.replace(esc(v), f"<mark>{esc(v)}</mark>")
    return (f"<div class='cc-quote'><div class='qm'>{chip(q['dept'], PROJECTS.get(q['project'], {}).get('color', C['cyan']))}"
            f"<span>{esc(disp_author(q['author'], q['dept']))}</span><span class='cc-mono cc-faint'>{fmt_ts(q['ts'])} · {q['msg_id']}</span></div>"
            f"<div class='qt'>“{txt}”</div></div>")

def finding_card(f, delay=0):
    pc = PROJECTS[f["project"]]["color"]
    fresh = "fresh" if f["fid"] in st.session_state.sim.get("flash", set()) else ""
    border = SEV_COLOR[f["severity"]] if f["status"] in ("open", "drafted") else C["green"]
    qs = "".join(quote_html(q) for q in f["quotes"])
    extra = len(f["citations"]) - len(f["quotes"])
    more = f"<div class='cc-mut' style='font-size:.72rem;margin-top:8px'>+ {extra} more cited source{'s' if extra != 1 else ''} · full thread in Sources below</div>" if extra > 0 else ""
    res = f"<div class='cc-policy' style='margin-top:10px;padding:8px 12px;font-size:.76rem'>✅ {esc(f['resolution'])}</div>" if f["resolution"] and f["status"] != "open" else ""
    return (f"<div class='cc-fcard {fresh}' style='border-left-color:{border};animation-delay:{delay}ms'>"
            f"<div style='display:flex;gap:8px;flex-wrap:wrap;align-items:center'>{sev_chip(f['severity'])}"
            f"{chip(f['kind'], border)}{chip(PROJECTS[f['project']]['name'], pc)}{chip(f['label'])}{status_chip(f)}"
            f"<span style='margin-left:auto;font-size:.7rem;color:var(--mut)'>confidence <span class='cc-conf'><div style='width:{f['confidence']*100:.0f}%'></div></span> <b class='cc-mono'>{f['confidence']*100:.0f}%</b></span></div>"
            f"<div style='margin-top:10px;font-size:.87rem;color:#E4EDFB'>{esc(f['explanation'])}</div>"
            f"<div class='cc-qgrid'>{qs}</div>{more}{res}</div>")

def kpi(label, value, sub, color=None, delay=0):
    return (f"<div class='cc-kpi' style='animation-delay:{delay}ms'><div class='l'>{esc(label)}</div>"
            f"<div class='v' style='color:{color or C['ink']}'>{value}</div><div class='s'>{esc(sub)}</div></div>")

def tbl(headers, rows, minw=560):
    th = "".join(f"<th>{esc(h)}</th>" for h in headers)
    trs = "".join("<tr>" + "".join(f"<td>{c}</td>" for c in r) + "</tr>" for r in rows)
    return f"<div class='cc-tbl-wrap'><table class='cc-tbl' style='min-width:{minw}px'><thead><tr>{th}</tr></thead><tbody>{trs}</tbody></table></div>"

def bar_row(label, count, mx, color=None):
    w = 0 if mx == 0 else count / mx * 100
    grad = f"background:{color}" if color else ""
    return f"<div class='cc-bar-row'><span class='bl'>{esc(label)}</span><div class='cc-bar'><div style='width:{w:.0f}%;{grad}'></div></div><b class='cc-mono' style='font-size:.74rem'>{count}</b></div>"

def empty_state(ctx):
    st.markdown("<div class='cc-empty'><div style='font-size:2rem'>🛰️</div><b>Workspace is empty</b><br>Restore the synthetic demo corpus to continue exploring.</div>", unsafe_allow_html=True)
    if st.button("Restore demo data", key=f"restore_{ctx}", type="primary"):
        reset_workspace(); st.rerun()

# ---------------------------------------------------------------------------
# FINDING WORKFLOW (citations, drafting, resolve/reopen) — shared, ctx-scoped
# ---------------------------------------------------------------------------
def workflow(f, ctx):
    by_id = {m["id"]: m for m in st.session_state.messages}
    fid = f["fid"]; k = f"{ctx}_{fid}"
    meta = st.session_state.meta.setdefault(fid, {})
    unique = list({c["msg_id"]: c for c in f["citations"]}.values())
    with st.expander(f"📎 Sources & citations ({len(unique)} original messages)"):
        for c in unique:
            m = by_id.get(c["msg_id"])
            if not m: continue
            st.markdown(f"<div class='cc-msg'><div style='display:flex;gap:8px;flex-wrap:wrap;align-items:center'>"
                        f"{chip(m['dept'], PROJECTS.get(c['project'], {}).get('color', C['cyan']))}"
                        f"<b>{esc(disp_author(m['author'], m['dept']))}</b>"
                        f"<span class='cc-mono cc-faint' style='font-size:.7rem'>{fmt_ts(m['ts'])} · {m['id']} · {CHAN_ICON.get(m['channel'],'📨')} {m['channel']}</span></div>"
                        f"<div style='margin-top:6px;color:#9FE8FF;font-size:.8rem'>{esc(m['subject'])}</div>"
                        f"<div class='body'>{esc(redact(m['body']))}</div></div>", unsafe_allow_html=True)
    active = f["status"] in ("open", "drafted") and f["kind"] != "Superseded"
    cols = st.columns([1.2, 1.2, 1.2, 1.6])
    with cols[0]:
        if active and st.button("✍️ Draft clarification", key=f"bd_{k}", type="primary", disabled=not can("draft"),
                                help=None if can("draft") else "Requires Analyst role"):
            meta["draft"] = draft_for(f, by_id, sim_clock())
            log_audit("Draft generated", f'{fid} · {f["label"]}'); st.toast("Clarification draft generated — review below", icon="✍️"); st.rerun()
    with cols[1]:
        if active and st.button("✅ Mark resolved", key=f"br_{k}", disabled=not can("resolve"),
                                help=None if can("resolve") else "Requires Analyst role"):
            snapshot(f"Resolve {fid}")
            meta["status"] = "resolved"; meta["note"] = f"Resolved manually by {st.session_state.role}"
            log_audit("Finding resolved", fid); feed_add("✅", "good", f'Manually resolved · {f["label"]}', sim_clock())
            st.toast("Finding resolved — undo available in sidebar", icon="✅"); st.rerun()
        if f["status"] == "resolved" and st.button("↩ Reopen", key=f"bo_{k}", disabled=not can("resolve")):
            meta["status"] = "open"; meta["note"] = None
            log_audit("Finding reopened", fid); st.rerun()
    with cols[3]:
        if f["status"] == "drafted":
            st.markdown(chip("Awaiting human approval", C["cyan"], True, True), unsafe_allow_html=True)
    draft = meta.get("draft")
    if draft:
        with st.expander("📨 Clarification request — human review required", expanded=True):
            val = st.text_area("Edit before approving", value=draft, height=300, key=f"ta_{k}")
            b1, b2, b3 = st.columns([1, 1.4, 1])
            with b1:
                if st.button("💾 Save edits", key=f"bs_{k}", disabled=not can("draft")):
                    meta["draft"] = val; st.toast("Draft saved", icon="💾"); st.rerun()
            with b2:
                if st.button("📨 Approve for human review", key=f"ba_{k}", type="primary", disabled=not can("draft")):
                    snapshot(f"Approve draft {fid}")
                    meta["draft"] = val; meta["status"] = "drafted"
                    log_audit("Draft approved", f"{fid} — queued for human send (demo never transmits)")
                    feed_add("📨", "good", f'Clarification approved · {f["label"]} — awaiting human send', sim_clock())
                    st.toast("Approved & queued. Nothing is sent — a human owns the outbound step.", icon="📨"); st.rerun()
            with b3:
                if st.button("🔄 Regenerate", key=f"bg_{k}", disabled=not can("draft")):
                    meta["draft"] = draft_for(f, by_id, sim_clock()); st.rerun()
            st.caption("Copy-ready draft:")
            st.code(meta.get("draft", draft), language=None)

# ---------------------------------------------------------------------------
# KNOWLEDGE GRAPH (deterministic SVG layout)
# ---------------------------------------------------------------------------
def graph_svg(res, focus, spread, show_aligned, show_labels):
    parts = ["<svg viewBox='0 0 960 560' xmlns='http://www.w3.org/2000/svg' font-family='JetBrains Mono, monospace'>"]
    parts.append("<defs>")
    for pk, p in PROJECTS.items():
        parts.append(f"<radialGradient id='g_{pk}' cx='35%' cy='35%'><stop offset='0%' stop-color='{p['color']}' stop-opacity='0.9'/><stop offset='100%' stop-color='{p['color']}' stop-opacity='0.25'/></radialGradient>")
    parts.append("<filter id='glow'><feGaussianBlur stdDeviation='3.2'/></filter></defs>")
    claims = {}
    for f in res["findings"]:
        for c in f["citations"]:
            key = (c["msg_id"], c.get("dim", "ambiguity"), str(c.get("value")))
            claims[key] = dict(c=c, state=("conflict" if f["status"] in ("open", "drafted") and f["kind"] == "Contradiction"
                                          else "amb" if f["kind"] == "Ambiguity" and f["status"] == "open"
                                          else "resolved" if f["status"] != "open" else "ok"))
    for s in res["supports"]:
        for c in (s["a"], s["b"]):
            key = (c["msg_id"], c["dim"], str(c["value"]))
            claims.setdefault(key, dict(c=c, state="ok"))
    dept_pos, claim_pos = {}, {}
    for pk, p in PROJECTS.items():
        hx, hy = p["hub"]
        pdepts = sorted({v["c"]["dept"] for v in claims.values() if v["c"]["project"] == pk})
        op = 1.0 if focus in ("All projects", p["name"]) else 0.13
        parts.append(f"<g opacity='{op}'>")
        for i, d in enumerate(pdepts):
            ang = -math.pi / 2 + (2 * math.pi * i / max(len(pdepts), 1))
            dx, dy = hx + 118 * spread * math.cos(ang), hy + 96 * spread * math.sin(ang)
            dept_pos[(pk, d)] = (dx, dy)
            parts.append(f"<line x1='{hx}' y1='{hy}' x2='{dx:.0f}' y2='{dy:.0f}' stroke='rgba(125,165,255,.14)' stroke-width='1'/>")
            parts.append(f"<rect x='{dx-27:.0f}' y='{dy-12:.0f}' width='54' height='24' rx='8' fill='#101B30' stroke='{p['color']}66'><title>{DEPTS[d]} — {PROJECTS[pk]['name']}</title></rect>")
            parts.append(f"<text x='{dx:.0f}' y='{dy+4:.0f}' text-anchor='middle' font-size='10' fill='#C7D6EE' font-weight='600'>{d}</text>")
        parts.append(f"<circle cx='{hx}' cy='{hy}' r='27' fill='url(#g_{pk})' stroke='{p['color']}' stroke-width='1.6'><title>{p['name']}</title></circle>")
        parts.append(f"<text x='{hx}' y='{hy+45}' text-anchor='middle' font-size='12' fill='{p['color']}' font-weight='700' font-family='Space Grotesk, sans-serif'>{esc(p['name'])}</text>")
        parts.append("</g>")
    for key, v in claims.items():
        c = v["c"]; pk = c["project"]; p = PROJECTS[pk]
        dp = dept_pos.get((pk, c["dept"]), p["hub"])
        hx, hy = p["hub"]
        t = 0.42; jx = (hid(str(key)) % 61) - 30; jy = (hid(str(key) + "y") % 47) - 23
        x = dp[0] + (hx - dp[0]) * t + jx * spread * 0.8
        y = dp[1] + (hy - dp[1]) * t + jy * spread * 0.8
        claim_pos[key] = (x, y)
        col = {"conflict": C["red"], "amb": C["amber"], "resolved": C["green"], "ok": C["teal"]}[v["state"]]
        op = 1.0 if focus in ("All projects", p["name"]) else 0.13
        tip = esc(f'{c["dept"]} · {fmt_ts(c["ts"])} — {c["text"][:130]}')
        parts.append(f"<g opacity='{op}'>")
        if v["state"] == "conflict":
            parts.append(f"<circle cx='{x:.0f}' cy='{y:.0f}' r='11' fill='none' stroke='{col}' stroke-width='1.4' class='node-pulse'/>")
        parts.append(f"<circle cx='{x:.0f}' cy='{y:.0f}' r='5.5' fill='{col}' stroke='#060A13' stroke-width='1.4'><title>{tip}</title></circle>")
        if show_labels and "value" in c:
            parts.append(f"<text x='{x:.0f}' y='{y-10:.0f}' text-anchor='middle' font-size='9' fill='{col}'>{esc(val_label(c.get('dim',''), c.get('value')))}</text>")
        parts.append("</g>")
    if show_aligned:
        for s in res["supports"]:
            ka = (s["a"]["msg_id"], s["a"]["dim"], str(s["a"]["value"])); kb = (s["b"]["msg_id"], s["b"]["dim"], str(s["b"]["value"]))
            if ka in claim_pos and kb in claim_pos:
                (ax, ay), (bx, by) = claim_pos[ka], claim_pos[kb]
                op = 0.35 if focus in ("All projects", PROJECTS[s["project"]]["name"]) else 0.05
                parts.append(f"<line x1='{ax:.0f}' y1='{ay:.0f}' x2='{bx:.0f}' y2='{by:.0f}' stroke='{C['green']}' stroke-width='1.2' opacity='{op}'><title>Aligned: {esc(s['label'])} · similarity {s['sim']:.2f}</title></line>")
    for f in res["findings"]:
        if f["kind"] == "Ambiguity" or len(f["quotes"]) < 2: continue
        pk = f["project"]; p = PROJECTS[pk]
        op = 1.0 if focus in ("All projects", p["name"]) else 0.1
        live = f["status"] in ("open", "drafted")
        col = C["red"] if live else C["green"] if f["kind"] != "Superseded" else C["blue"]
        dash = "class='edge-live'" if live else "stroke-dasharray='3 5'"
        qs = f["quotes"]
        for i in range(len(qs)):
            for j in range(i + 1, len(qs)):
                ka = (qs[i]["msg_id"], qs[i].get("dim", "ambiguity"), str(qs[i].get("value")))
                kb = (qs[j]["msg_id"], qs[j].get("dim", "ambiguity"), str(qs[j].get("value")))
                if ka not in claim_pos or kb not in claim_pos: continue
                (ax, ay), (bx, by) = claim_pos[ka], claim_pos[kb]
                mx, my = (ax + bx) / 2, (ay + by) / 2
                cx, cy = mx + (mx - p["hub"][0]) * 0.35, my + (my - p["hub"][1]) * 0.35
                path = f"M {ax:.0f} {ay:.0f} Q {cx:.0f} {cy:.0f} {bx:.0f} {by:.0f}"
                tip = esc(f'{f["kind"]}: {f["label"]} — {f["explanation"][:120]}')
                parts.append(f"<g opacity='{op}'><path d='{path}' fill='none' stroke='{col}' stroke-width='4' opacity='.22' filter='url(#glow)'/>")
                parts.append(f"<path d='{path}' fill='none' stroke='{col}' stroke-width='1.8' {dash}><title>{tip}</title></path>")
                badge = "!" if f["dim"] in ("exec_status", "pricing_status") else f"{f['delta']}d" if f["delta"] is not None and f["dim"].endswith("_date") else f"{f['delta']*100:.0f}%" if f["delta"] is not None else "≠"
                parts.append(f"<circle cx='{(ax+2*cx+bx)/4:.0f}' cy='{(ay+2*cy+by)/4:.0f}' r='10' fill='#0B1322' stroke='{col}' stroke-width='1.4'/>")
                parts.append(f"<text x='{(ax+2*cx+bx)/4:.0f}' y='{(ay+2*cy+by)/4+3.5:.0f}' text-anchor='middle' font-size='8.5' fill='{col}' font-weight='700'>{esc(badge)}</text></g>")
    parts.append("</svg>")
    return "".join(parts)

# ---------------------------------------------------------------------------
# SIDEBAR — permanently visible control deck
# ---------------------------------------------------------------------------
def render_sidebar():
    with st.sidebar:
        st.markdown("<div style='display:flex;align-items:center;gap:10px;margin-bottom:2px'>"
                    "<svg width='30' height='30' viewBox='0 0 32 32'><polygon points='16,2 29,9.5 29,22.5 16,30 3,22.5 3,9.5' fill='none' stroke='#29D8FF' stroke-width='2'/><path d='M8 16 L13 21 L24 10' fill='none' stroke='#FF4D8D' stroke-width='2.6' stroke-linecap='round'/></svg>"
                    "<div><div style='font-family:Space Grotesk;font-weight:700;letter-spacing:.14em;font-size:1.05rem'>CONCORD</div>"
                    "<div style='font-size:.62rem;color:#5E7396;letter-spacing:.08em'>CONTROL DECK</div></div></div>", unsafe_allow_html=True)
        st.selectbox("Access role", ["Viewer", "Analyst", "Admin"], index=1, key="role",
                     help="Role-based access: Viewer = read-only & redacted · Analyst = detect, draft, resolve · Admin = scopes, purge, audit export")
        role = st.session_state.role
        caps = {"Viewer": "read-only · identities redacted", "Analyst": "import · inject · draft · resolve · export", "Admin": "full access · scopes · purge · audit"}
        st.markdown(chip(caps[role], C["cyan"], True), unsafe_allow_html=True)
        st.toggle("🛡 Identity shield (redact authors)", key="shield", value=False,
                  help="Privacy-preserving mode: people become role codes everywhere. Analytics are always aggregate-only.")
        st.markdown("<div class='cc-sect' style='margin-top:14px'>Detection engine</div>", unsafe_allow_html=True)
        st.slider("Semantic match threshold", 0.05, 0.60, 0.18, 0.01, key="thr",
                  help="Cosine similarity gate for linking related communications. Applied live.")
        st.selectbox("Contradiction sensitivity", ["Strict", "Balanced", "Aggressive"], index=1, key="sens",
                     help="Strict: bigger gaps required · Aggressive: flags smaller divergences")
        st.markdown("<div class='cc-sect' style='margin-top:14px'>Live replay</div>", unsafe_allow_html=True)
        sim = st.session_state.sim
        pending = len(EVENTS) - sim["i"]
        state_txt = "● RUNNING" if sim["playing"] and pending else "❚❚ PAUSED" if pending else "✓ COMPLETE"
        state_col = C["green"] if sim["playing"] and pending else C["amber"] if pending else C["teal"]
        st.markdown(f"<span class='cc-mono' style='font-size:.74rem;color:{state_col}'>{state_txt}</span> "
                    f"<span class='cc-mono cc-faint' style='font-size:.7rem'>· {sim['i']}/{len(EVENTS)} events</span>", unsafe_allow_html=True)
        b1, b2 = st.columns(2)
        with b1:
            if st.button("❚❚ Pause" if sim["playing"] else "▶ Play", key="b_play", type="primary"):
                sim["playing"] = not sim["playing"]; sim["last"] = time.time(); st.rerun()
        with b2:
            if st.button("⏭ Finish", key="b_jump", help="Ingest all queued events instantly"):
                while st.session_state.sim["i"] < len(EVENTS): ingest_one()
                sim["playing"] = False; st.rerun()
        st.slider("Replay speed", 0.5, 4.0, 1.0, 0.25, key="spd", format="%.2f×")
        st.markdown(f"<div class='cc-prog'><div style='width:{sim['i']/len(EVENTS)*100:.0f}%'></div></div>", unsafe_allow_html=True)
        if st.button("🔄 Restart replay", key="b_restart"):
            reset_workspace(); st.rerun()
        st.markdown("<div class='cc-sect' style='margin-top:14px'>Workspace</div>", unsafe_allow_html=True)
        report = build_report()
        st.download_button("📤 Export findings report", report, file_name="concord_report.md", mime="text/markdown",
                           key="dl_report", disabled=not can("export"), help=None if can("export") else "Requires Analyst role")
        if st.session_state.undo:
            if st.button(f"↩️ Undo: {st.session_state.undo[-1]['label']}", key="b_undo", disabled=not can("undo")):
                undo_pop(); st.rerun()
        st.markdown("<div style='margin-top:14px;font-size:.66rem;color:#5E7396;line-height:1.6'>"
                    "🔐 Authorized sources only · session-only storage<br>🚫 No private-channel monitoring<br>"
                    "🚫 No personality or intent inference<br>👤 Human review before any outbound request</div>", unsafe_allow_html=True)

def build_report():
    # Safe on first run: compute results if the main pipeline hasn't stored them yet.
    res = st.session_state.get("last_res")
    if res is None:
        res = analyze(st.session_state.get("messages", []),
                      st.session_state.get("thr", 0.18),
                      st.session_state.get("sens", "Balanced"),
                      st.session_state.get("scopes", set(DEPTS)))
        res["findings"] = apply_meta(res["findings"])
    findings = res["findings"]
    score, label, _ = alignment(findings)
    lines = ["# Concord — Communication Misalignment Report", f"Generated: {datetime.now():%Y-%m-%d %H:%M} · Workspace clock: {sim_clock():%Y-%m-%d %H:%M}",
             f"Messages: {len(st.session_state.get('messages', []))} · Claims: {res['n_claims']} · Alignment: {score}/100 ({label})",
             f"Parameters: threshold={st.session_state.get('thr', 0.18):.2f} · sensitivity={st.session_state.get('sens', 'Balanced')}", ""]
    for f in findings:
        lines += [f"## [{f['severity']}] {f['kind']} — {PROJECTS[f['project']]['name']} · {f['label']}",
                  f"Status: {f['status']} · Confidence: {f['confidence']:.0%}", f["explanation"], "", "Citations:"]
        for c in {c["msg_id"] + str(c["sent_idx"]): c for c in f["citations"]}.values():
            lines.append(f"- {c['msg_id']} · {fmt_ts(c['ts'])} · {c['dept']} ({disp_author(c['author'], c['dept'])}): \"{redact(c['text'])}\"")
        if f.get("draft"): lines += ["", "### Clarification draft", "```", f["draft"], "```"]
        lines.append("")
    lines += ["---", "Privacy: synthetic, authorized demo data. Aggregate analytics only. No intent inference. Human review required for all outbound clarifications."]
    return "\n".join(lines)

# ---------------------------------------------------------------------------
# TABS
# ---------------------------------------------------------------------------
def tab_mission(res, interval):
    msgs = st.session_state.messages
    if not msgs: empty_state("mission"); return False
    sim = st.session_state.sim
    pending = len(EVENTS) - sim["i"]
    findings = res["findings"]
    open_c = [f for f in findings if f["kind"] == "Contradiction" and f["status"] in ("open", "drafted")]
    open_a = [f for f in findings if f["kind"] == "Ambiguity" and f["status"] == "open"]
    resolved = [f for f in findings if f["status"] in ("resolved", "resolved_auto")]
    score, slabel, scol = alignment(findings)
    clock = sim_clock()

    def ticker_html():
        last = msgs[-1]
        nxt = EVENTS[sim["i"]] if sim["i"] < len(EVENTS) else None
        badge = (f"<span class='cc-dot cc-pulse' style='background:{C['green']}'></span> <b style='color:{C['green']}'>LIVE REPLAY</b>" if sim["playing"] and pending
                 else f"<b style='color:{C['amber']}'>❚❚ PAUSED</b>" if pending else f"<b style='color:{C['teal']}'>✓ REPLAY COMPLETE</b>")
        nextline = (f"Next in queue: <b>{nxt['dept']}</b> · {esc(nxt['subject'])}" if nxt else
                    "All streams reconciled — inject your own message from Inbox & Import to stress-test detection.")
        return (f"<div class='cc-tick'><div style='display:flex;gap:12px;align-items:center;flex-wrap:wrap'>"
                f"<span class='cc-mono' style='font-size:.78rem;display:flex;gap:7px;align-items:center'>{badge}</span>"
                f"<span class='cc-mono cc-faint' style='font-size:.72rem'>SIM CLOCK · {clock:%b %d · %H:%M}</span>"
                f"<span class='cc-mono cc-faint' style='font-size:.72rem;margin-left:auto'>event {sim['i']}/{len(EVENTS)} · {interval:.1f}s cadence</span></div>"
                f"<div style='margin-top:9px;font-size:.92rem;color:#E4EDFB'>📥 Latest: <b>{last['dept']}</b> · {esc(disp_author(last['author'], last['dept']))} — “{esc(last['subject'])}”</div>"
                f"<div style='font-size:.76rem;color:var(--mut);margin-top:3px'>{nextline}</div>"
                f"<div class='cc-prog'><div style='width:{sim['i']/len(EVENTS)*100:.0f}%'></div></div></div>")

    frag = getattr(st, "fragment", None) or getattr(st, "experimental_fragment", None)
    def ticker():
        st.markdown(ticker_html(), unsafe_allow_html=True)
        if sim["playing"] and pending and time.time() - sim["last"] >= interval:
            try: st.rerun(scope="app")
            except TypeError: st.rerun()
    if frag:
        frag(run_every=interval if (sim["playing"] and pending) else None)(ticker)()
    else:
        ticker()

    k1, k2, k3, k4, k5, k6 = st.columns(6)
    align_val = f"{score}<span style='font-size:.9rem;color:{scol}'> /100</span>"
    cards = [kpi("Communications", len(msgs), "authorized · in scope", C["cyan"], 0),
             kpi("Claims extracted", res["n_claims"], "dates · budgets · owners…", C["blue"], 60),
             kpi("Open conflicts", len(open_c), f"{sum(1 for f in open_c if f['severity']=='Critical')} critical", C["red"], 120),
             kpi("Ambiguities", len(open_a), "unclear responsibility", C["amber"], 180),
             kpi("Alignment", align_val, slabel, scol, 240),
             kpi("Resolved", len(resolved), "auto + human review", C["green"], 300)]
    for col, html in zip([k1, k2, k3, k4, k5, k6], cards):
        with col: st.markdown(html, unsafe_allow_html=True)

    left, right = st.columns([1.9, 1])
    with left:
        hero = next((f for f in open_c if f["severity"] == "Critical"), open_c[0] if open_c else None)
        st.markdown("<div class='cc-sect'>Conflict spotlight</div>", unsafe_allow_html=True)
        if hero:
            st.markdown(finding_card(hero), unsafe_allow_html=True)
            workflow(hero, "spot")
        else:
            st.markdown("<div class='cc-policy'>✅ No open contradictions — the workspace is aligned. Inject a message to test detection.</div>", unsafe_allow_html=True)
        others = [f for f in findings if f["status"] in ("open", "drafted") and (not hero or f["fid"] != hero["fid"])][:4]
        if others:
            rows = [[sev_chip(f["severity"]), chip(PROJECTS[f["project"]]["name"], PROJECTS[f["project"]]["color"]),
                     esc(f["label"]), status_chip(f), f"<span class='cc-mono'>{f['confidence']:.0%}</span>"] for f in others]
            st.markdown("<div class='cc-sect' style='margin-top:16px'>Also open</div>", unsafe_allow_html=True)
            st.markdown(tbl(["Severity", "Project", "Finding", "Status", "Conf."], rows), unsafe_allow_html=True)
            st.caption("Full registry, filters, bulk actions and drafts live in the 🚨 Findings tab.")
    with right:
        st.markdown("<div class='cc-sect'>Activity feed</div>", unsafe_allow_html=True)
        items = "".join(f"<div class='cc-fi {e['tone']}'><span>{e['icon']}</span><span style='flex:1'>{esc(e['text'])}</span><span class='t'>{e['ts']:%b %d %H:%M}</span></div>"
                        for e in reversed(st.session_state.feed[-14:]))
        st.markdown(f"<div class='cc-card' style='padding:10px 12px'><div class='cc-feed'>{items}</div></div>", unsafe_allow_html=True)

    st.markdown("<div class='cc-sect' style='margin-top:18px'>Replay timeline</div>", unsafe_allow_html=True)
    dots = []
    allm = sorted(msgs, key=lambda m: m["ts"])
    for i, m in enumerate(allm):
        cited = any(c["msg_id"] == m["id"] for f in open_c for c in f["citations"])
        col = C["red"] if cited else C["cyan"] if i >= len(SEED) else C["faint"]
        glow = "box-shadow:0 0 8px " + col if cited else ""
        dots.append(f"<span title='{esc(m['dept'] + ' · ' + fmt_ts(m['ts']) + ' — ' + m['subject'])}' class='cc-dot' style='background:{col};width:11px;height:11px;{glow}'></span>")
    st.markdown(f"<div class='cc-card' style='display:flex;gap:9px;flex-wrap:wrap;align-items:center;padding:14px 18px'>{''.join(dots)}"
                f"<span class='cc-mono cc-faint' style='font-size:.68rem;margin-left:auto'>● seed · ● streamed · ● cited in open conflict</span></div>", unsafe_allow_html=True)
    return frag is None and bool(sim["playing"]) and bool(pending)

def tab_findings(res):
    if not st.session_state.messages: empty_state("findings"); return
    findings = res["findings"]
    c1, c2, c3, c4 = st.columns(4)
    views = {"🔥 Critical only": ("Active", ["Critical"]), "📝 Needs draft": ("Open", None), "✅ Resolved": ("Resolved", None), "🗂 All": ("All", None)}
    for col, (label, (status, sev)) in zip([c1, c2, c3, c4], views.items()):
        with col:
            if st.button(label, key=f"fv_chip_{label}"):
                st.session_state.fv_status = status
                if sev is not None: st.session_state.fv_sev = sev
                st.rerun()
    f1, f2, f3, f4, f5 = st.columns([1.1, 1.4, 1.1, 1.1, 1.4])
    with f1: st.selectbox("Status", ["Active", "Open", "Drafted", "Resolved", "All"], key="fv_status")
    with f2: st.multiselect("Severity", ["Critical", "High", "Medium", "Low", "Info"], key="fv_sev")
    with f3: st.selectbox("Project", ["All"] + [p["name"] for p in PROJECTS.values()], key="fv_proj")
    with f4: st.selectbox("Sort by", ["Severity", "Confidence", "Newest"], key="fv_sort")
    with f5: st.text_input("Search findings", key="fv_q", placeholder="date, budget, owner…")
    status = st.session_state.fv_status; sevs = st.session_state.fv_sev
    proj = st.session_state.fv_proj; q = st.session_state.fv_q.lower().strip()
    def keep(f):
        if status == "Active" and f["status"] not in ("open", "drafted"): return False
        if status == "Open" and f["status"] != "open": return False
        if status == "Drafted" and f["status"] != "drafted": return False
        if status == "Resolved" and f["status"] not in ("resolved", "resolved_auto"): return False
        if sevs and f["severity"] not in sevs: return False
        if proj != "All" and PROJECTS[f["project"]]["name"] != proj: return False
        if q and q not in (f["label"] + f["explanation"] + PROJECTS[f["project"]]["name"]).lower(): return False
        return True
    visible = [f for f in findings if keep(f)]
    if st.session_state.fv_sort == "Confidence": visible.sort(key=lambda f: -f["confidence"])
    elif st.session_state.fv_sort == "Newest": visible.sort(key=lambda f: f["created"], reverse=True)
    st.markdown(f"<div style='margin:8px 0;font-size:.8rem;color:var(--mut)'><b style='color:var(--ink)'>{len(visible)}</b> findings shown · "
                f"{sum(1 for f in findings if f['status'] in ('open','drafted'))} active workspace-wide</div>", unsafe_allow_html=True)
    selected = [f for f in visible if st.session_state.get(f"sel_{f['fid']}")]
    b1, b2, _ = st.columns([1.2, 1.2, 2.4])
    with b1:
        if st.button(f"✅ Resolve selected ({len(selected)})", key="b_bulk_res", disabled=not selected or not can("resolve")):
            snapshot("Bulk resolve")
            for f in selected:
                m = st.session_state.meta.setdefault(f["fid"], {})
                m["status"] = "resolved"; m["note"] = f"Bulk-resolved by {st.session_state.role}"
                log_audit("Finding resolved (bulk)", f["fid"])
            st.toast(f"{len(selected)} findings resolved — undo available", icon="✅"); st.rerun()
    with b2:
        if st.button(f"✍️ Draft selected ({len(selected)})", key="b_bulk_draft", disabled=not selected or not can("draft")):
            by_id = {m["id"]: m for m in st.session_state.messages}
            for f in selected:
                st.session_state.meta.setdefault(f["fid"], {})["draft"] = draft_for(f, by_id, sim_clock())
                log_audit("Draft generated (bulk)", f["fid"])
            st.toast(f"{len(selected)} drafts generated", icon="✍️"); st.rerun()
    if not visible:
        st.markdown("<div class='cc-policy'>Nothing matches this view — the workspace may be aligned, or filters are narrow. Try 🗂 All.</div>", unsafe_allow_html=True)
    for i, f in enumerate(visible):
        st.markdown(finding_card(f, delay=min(i, 6) * 60), unsafe_allow_html=True)
        st.checkbox("Select for bulk action", key=f"sel_{f['fid']}")
        workflow(f, "find")
        st.markdown("<div style='height:10px'></div>", unsafe_allow_html=True)

def tab_graph(res):
    if not st.session_state.messages: empty_state("graph"); return
    g1, g2, g3, g4 = st.columns([1.4, 1.2, 1, 1])
    with g1: st.selectbox("Focus", ["All projects"] + [p["name"] for p in PROJECTS.values()], key="g_focus")
    with g2: st.slider("Layout spread", 0.7, 1.4, 1.0, 0.05, key="g_spread")
    with g3: st.toggle("Aligned links", value=True, key="g_aligned")
    with g4: st.toggle("Value labels", value=True, key="g_labels")
    st.markdown(f"<div class='cc-gwrap'>{graph_svg(res, st.session_state.g_focus, st.session_state.g_spread, st.session_state.g_aligned, st.session_state.g_labels)}</div>", unsafe_allow_html=True)
    st.markdown("<div class='cc-legend'>"
                + chip("Contradiction (live)", C["red"], True, True) + chip("Ambiguity", C["amber"], True)
                + chip("Aligned / support", C["green"], True) + chip("Superseded / resolved", C["blue"], True)
                + chip("Department node", C["cyan"]) + "<span style='align-self:center'>Hover any node or edge for its citation.</span></div>", unsafe_allow_html=True)
    rows = []
    for f in res["findings"]:
        rows.append([chip(f["kind"], SEV_COLOR[f["severity"]]), chip(PROJECTS[f["project"]]["name"], PROJECTS[f["project"]]["color"]),
                     esc(f["label"]), " ↔ ".join(f["depts"]),
                     " vs ".join(val_label(q.get("dim", ""), q.get("value")) for q in f["quotes"]),
                     f"<span class='cc-mono'>{len({c['msg_id'] for c in f['citations']})} msgs</span>", status_chip(f)])
    for s in res["supports"][:8]:
        rows.append([chip("Aligned", C["green"]), chip(PROJECTS[s["project"]]["name"], PROJECTS[s["project"]]["color"]),
                     esc(s["label"]), f'{s["a"]["dept"]} ↔ {s["b"]["dept"]}', val_label(s["a"]["dim"], s["a"]["value"]),
                     f"<span class='cc-mono'>sim {s['sim']:.2f}</span>", chip("Consistent", C["teal"])])
    st.markdown("<div class='cc-sect' style='margin-top:14px'>Edge ledger — every link is citation-grounded</div>", unsafe_allow_html=True)
    st.markdown(tbl(["Type", "Project", "Dimension", "Parties", "Values", "Evidence", "State"], rows, minw=760), unsafe_allow_html=True)

def parse_import(text, fname, fallback_dept):
    rows, errors = [], []
    def norm_ts(v):
        for f in ("%Y-%m-%dT%H:%M:%S", "%Y-%m-%dT%H:%M", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%b %d %Y %H:%M", "%d/%m/%Y %H:%M"):
            try: return datetime.strptime(str(v).strip(), f)
            except ValueError: pass
        try: return datetime.fromisoformat(str(v))
        except ValueError: return None
    def mk_row(d, i):
        get = lambda *keys: next((d[k] for k in keys if k in d and str(d[k]).strip()), None)
        ts = norm_ts(get("timestamp", "ts", "date", "time") or "")
        dept = (get("department", "dept", "team") or fallback_dept).upper()[:3]
        dept = dept if dept in DEPTS else fallback_dept
        body = get("body", "text", "message", "content")
        if not ts or not body: errors.append(f"row {i+1}: missing/invalid timestamp or body"); return None
        return dict(id=f"i{hid(str(ts) + str(body)) % 100000}", ts=ts, dept=dept,
                    author=get("author", "from", "sender", "name") or DEPT_LEAD[dept],
                    channel=(get("channel", "source", "type") or "email").lower(),
                    subject=get("subject", "title") or "(imported)", body=str(body))
    try:
        if fname.endswith(".json"):
            data = json.loads(text)
            data = data.get("messages", data) if isinstance(data, dict) else data
            for i, d in enumerate(data[:300]):
                r = mk_row({k.lower(): v for k, v in d.items()}, i)
                if r: rows.append(r)
        elif fname.endswith(".csv"):
            for i, d in enumerate(csv.DictReader(io.StringIO(text))):
                if i >= 300: break
                r = mk_row({k.lower().strip(): v for k, v in d.items()}, i)
                if r: rows.append(r)
        else:
            blocks = re.split(r"\n\s*\n(?=From:)", text)
            for i, b in enumerate(blocks[:300]):
                frm = re.search(r"^From:\s*(.+)$", b, re.M); dt = re.search(r"^Date:\s*(.+)$", b, re.M)
                subj = re.search(r"^Subject:\s*(.+)$", b, re.M)
                body = re.sub(r"^(From|Date|Subject):.*$\n?", "", b, flags=re.M).strip()
                ts = norm_ts(dt.group(1)) if dt else None
                if not body or not ts: errors.append(f"block {i+1}: missing Date or body"); continue
                author = frm.group(1).split("<")[0].strip() if frm else DEPT_LEAD[fallback_dept]
                rows.append(dict(id=f"i{hid(b) % 100000}", ts=ts, dept=fallback_dept, author=author or DEPT_LEAD[fallback_dept],
                                 channel="email", subject=subj.group(1).strip() if subj else "(imported email)", body=body))
    except Exception as e:
        errors.append(f"parse failure: {e}")
    return rows, errors

def tab_inbox(res):
    st.markdown("<div class='cc-sect'>Import authorized communications</div>", unsafe_allow_html=True)
    if not can("import"):
        st.markdown("<div class='cc-lock'>🔒 Import & injection require the Analyst role. Switch roles in the control deck.</div>", unsafe_allow_html=True)
    left, right = st.columns(2)
    with left:
        st.markdown("<div class='cc-card'><b>📥 Email exports · project messages · announcements</b><div class='cc-mut' style='font-size:.76rem;margin-top:4px'>CSV / JSON / TXT-EML · columns: timestamp, department, author, channel, subject, body · max 300 rows</div></div>", unsafe_allow_html=True)
        up = st.file_uploader("Authorized export file", type=["csv", "json", "txt", "eml"], key="up_file", disabled=not can("import"))
        fb = st.selectbox("Fallback department (TXT/EML)", list(DEPTS), format_func=lambda d: f"{d} — {DEPTS[d]}", key="imp_dept", disabled=not can("import"))
        consent = st.checkbox("I confirm these communications are authorized for analysis under company policy", key="consent", disabled=not can("import"))
        if st.button("🔍 Import & analyze", key="b_import", type="primary", disabled=not (up and consent and can("import"))):
            rows, errs = parse_import(up.getvalue().decode("utf-8", errors="replace"), up.name.lower(), fb)
            existing = {hid(m["id"] + m["body"]) for m in st.session_state.messages}
            fresh = [r for r in rows if hid(r["id"] + r["body"]) not in existing]
            if errs: st.error("Some records were skipped: " + "; ".join(errs[:4]))
            if fresh:
                snapshot("Import")
                st.session_state.messages.extend(fresh)
                log_audit("Import", f"{len(fresh)} messages from {up.name} (consent confirmed)")
                feed_add("📥", "info", f"Imported {len(fresh)} authorized messages from {up.name}", sim_clock())
                st.toast(f"Imported {len(fresh)} messages — detection updated live", icon="📥"); st.rerun()
            elif not errs: st.toast("No new records (duplicates skipped)", icon="ℹ️")
        sample_csv = pd.DataFrame(sample_rows()).to_csv(index=False)
        st.download_button("⬇ Download sample export (.csv) — includes a fresh training-date conflict", sample_csv,
                           file_name="meridian_sample_export.csv", mime="text/csv", key="dl_sample")
    with right:
        st.markdown("<div class='cc-card'><b>🧪 Message injector — stress-test detection live</b><div class='cc-mut' style='font-size:.76rem;margin-top:4px'>Compose as any department; the engine re-analyzes the whole workspace instantly.</div></div>", unsafe_allow_html=True)
        def tpl_change():
            t = st.session_state.cmp_tpl; p = st.session_state.cmp_proj
            st.session_state.cmp_body = TEMPLATES[t].format(name=PROJECTS[p]["name"])
        t1, t2 = st.columns(2)
        with t1: st.selectbox("Scenario template", list(TEMPLATES), key="cmp_tpl", on_change=tpl_change, disabled=not can("inject"))
        with t2: st.selectbox("Project", list(PROJECTS), format_func=lambda p: PROJECTS[p]["name"], key="cmp_proj", on_change=tpl_change, disabled=not can("inject"))
        t3, t4 = st.columns(2)
        with t3: st.selectbox("Send as department", list(DEPTS), format_func=lambda d: f"{d} — {DEPTS[d]}", key="cmp_dept", disabled=not can("inject"))
        with t4: st.selectbox("Channel", ["email", "message", "announcement"], key="cmp_chan", disabled=not can("inject"))
        st.text_area("Message body (editable)", key="cmp_body", height=110, disabled=not can("inject"))
        if st.button("📡 Transmit & analyze", key="b_send", type="primary", disabled=not can("inject")):
            body = st.session_state.cmp_body.strip()
            if not body: st.warning("Message body is empty.")
            else:
                st.session_state.counter += 1
                d = st.session_state.cmp_dept; p = st.session_state.cmp_proj
                m = dict(id=f"u{st.session_state.counter:02d}", ts=sim_clock() + timedelta(minutes=7), dept=d,
                         author=DEPT_LEAD[d], channel=st.session_state.cmp_chan,
                         subject=f"{st.session_state.cmp_tpl} — {PROJECTS[p]['name']}", body=body)
                st.session_state.messages.append(m)
                log_audit("Message injected", f'{m["id"]} as {d} on {p}')
                feed_add("🧪", "warn", f'Injected {d} message on {PROJECTS[p]["name"]} — re-analyzing workspace', m["ts"])
                st.toast("Transmitted — watch the findings & feed update", icon="📡"); st.rerun()
    st.markdown("<div class='cc-sect' style='margin-top:20px'>Authorized inbox</div>", unsafe_allow_html=True)
    if not st.session_state.messages: empty_state("inbox"); return
    i1, i2, i3 = st.columns([1.6, 1.4, 1.2])
    with i1: q = st.text_input("Search messages", key="in_q", placeholder="subject, body, author…").lower().strip()
    with i2: fd = st.multiselect("Departments", list(DEPTS), key="in_dept")
    with i3: fp = st.selectbox("Project", ["All"] + [p["name"] for p in PROJECTS.values()], key="in_proj")
    scopes = st.session_state.scopes
    cited = defaultdict(int)
    for f in res["findings"]:
        for mid in {c["msg_id"] for c in f["citations"]}: cited[mid] += 1
    shown = 0
    for m in sorted(st.session_state.messages, key=lambda x: x["ts"], reverse=True):
        proj = detect_project(m["subject"] + " " + m["body"])
        if fd and m["dept"] not in fd: continue
        if fp != "All" and (not proj or PROJECTS[proj]["name"] != fp): continue
        if q and q not in (m["subject"] + m["body"] + m["author"]).lower(): continue
        shown += 1
        locked = m["dept"] not in scopes
        label = f"{'🔒 ' if locked else ''}{fmt_ts(m['ts'])} · {m['dept']} · {disp_author(m['author'], m['dept'])} — {m['subject']}"
        with st.expander(label):
            claims, _ = extract(m) if not locked else ([], [])
            chips = "".join(f"<span class='cc-claimchip'>{esc(DIM_LABEL.get(c['dim'].split(':')[0], c['dim']))}: {esc(val_label(c['dim'], c['value']))}</span>" for c in claims)
            locknote = "<div class='cc-lock' style='margin-bottom:8px'>Department scope revoked — excluded from analysis (Governance tab).</div>" if locked else ""
            proj_chip = chip(PROJECTS[proj]["name"], PROJECTS[proj]["color"]) if proj else chip("no project detected", C["faint"])
            cite_chip = chip(f"cited by {cited[m['id']]} findings", C["red"]) if cited[m["id"]] else chip("no findings cite this", C["faint"])
            claim_html = chips if chips else "<span class='cc-faint' style='font-size:.72rem'>No structured claims extracted.</span>"
            st.markdown(f"<div class='cc-msg'>{locknote}<div style='display:flex;gap:8px;flex-wrap:wrap'>"
                        f"{chip(m['dept'], C['cyan'])}{chip(CHAN_ICON.get(m['channel'],'📨') + ' ' + m['channel'])}"
                        f"{proj_chip}{cite_chip}</div>"
                        f"<div class='body'>{esc(redact(m['body']))}</div>"
                        f"<div style='margin-top:8px'>{claim_html}</div></div>", unsafe_allow_html=True)
            if can("remove") and st.button("🗑 Remove message (Admin)", key=f"rm_{m['id']}"):
                snapshot("Remove message " + m["id"])
                st.session_state.messages = [x for x in st.session_state.messages if x["id"] != m["id"]]
                log_audit("Message removed", m["id"]); st.toast("Message removed — undo available", icon="🗑"); st.rerun()
    st.caption(f"{shown} of {len(st.session_state.messages)} messages shown · newest first")

def tab_analytics(res):
    if not st.session_state.messages: empty_state("analytics"); return
    findings = res["findings"]
    shield = shield_on()
    st.markdown(f"<div class='cc-policy'>{'🛡 Identity shield ON — authors displayed as role codes. ' if shield else ''}"
                "Analytics are aggregate-only by design: department & project level, never per-person. No personality or intent inference.</div>", unsafe_allow_html=True)
    open_f = [f for f in findings if f["status"] in ("open", "drafted")]
    left, right = st.columns(2)
    with left:
        st.markdown("<div class='cc-sect'>Communication volume by department</div>", unsafe_allow_html=True)
        counts = {d: sum(1 for m in st.session_state.messages if m["dept"] == d) for d in DEPTS}
        mx = max(counts.values(), default=1)
        bars = "".join(bar_row(d, counts[d], mx) for d in DEPTS)
        st.markdown(f"<div class='cc-card'>{bars}</div>", unsafe_allow_html=True)
        st.markdown("<div class='cc-sect' style='margin-top:16px'>Open findings by dimension</div>", unsafe_allow_html=True)
        dc = defaultdict(int)
        for f in open_f: dc[f["label"]] += 1
        mx2 = max(dc.values(), default=1)
        bars2 = "".join(bar_row(k[:14], v, mx2, "linear-gradient(90deg,#FFB224,#FF4D8D)") for k, v in sorted(dc.items(), key=lambda x: -x[1])) or "<span class='cc-mut'>No open findings 🎉</span>"
        st.markdown(f"<div class='cc-card'>{bars2}</div>", unsafe_allow_html=True)
        st.markdown("<div class='cc-sect' style='margin-top:16px'>Channel mix</div>", unsafe_allow_html=True)
        ch = defaultdict(int)
        for m in st.session_state.messages: ch[m["channel"]] += 1
        st.markdown("<div class='cc-card'>" + " ".join(chip(f"{CHAN_ICON.get(k,'📨')} {k} · {v}", C["blue"]) for k, v in ch.items()) + "</div>", unsafe_allow_html=True)
    with right:
        st.markdown("<div class='cc-sect'>Cross-department conflict matrix</div>", unsafe_allow_html=True)
        ds = list(DEPTS)
        mat = defaultdict(int)
        for f in open_f:
            for i in range(len(f["depts"])):
                for j in range(i + 1, len(f["depts"])):
                    mat[(f["depts"][i], f["depts"][j])] += 1
        mxm = max(mat.values(), default=1)
        cells = "<div></div>" + "".join(f"<div style='color:#93A7C9'>{d}</div>" for d in ds)
        for a in ds:
            cells += f"<div style='color:#93A7C9'>{a}</div>"
            for b in ds:
                if a == b: cells += "<div>—</div>"; continue
                v = mat.get((a, b)) or mat.get((b, a)) or 0
                alpha = 0.08 + 0.75 * (v / mxm) if v else 0
                cells += f"<div style='background:rgba(255,93,108,{alpha:.2f});color:{'#FFD9DE' if v else '#5E7396'};font-weight:700' title='{DEPTS[a]} × {DEPTS[b]}'>{v or '·'}</div>"
        st.markdown(f"<div class='cc-card'><div class='cc-heat' style='grid-template-columns:repeat{len(ds)+1},1fr'>{cells}</div></div>", unsafe_allow_html=True)
        st.markdown("<div class='cc-sect' style='margin-top:16px'>Open severity mix</div>", unsafe_allow_html=True)
        sev_counts = {s: sum(1 for f in open_f if f["severity"] == s) for s in ["Critical", "High", "Medium", "Low"]}
        total = sum(sev_counts.values())
        circ, off, segs = 2 * math.pi * 54, 0, []
        for s, n in sev_counts.items():
            if not n: continue
            ln = circ * n / max(total, 1)
            segs.append(f"<circle cx='80' cy='80' r='54' fill='none' stroke='{SEV_COLOR[s]}' stroke-width='16' stroke-dasharray='{ln:.1f} {circ-ln:.1f}' stroke-dashoffset='{-off:.1f}' transform='rotate(-90 80 80)'><title>{s}: {n}</title></circle>")
            off += ln
        if not total: segs = [f"<circle cx='80' cy='80' r='54' fill='none' stroke='{C['green']}' stroke-width='16'/>"]
        legend = " ".join(chip(f"{s} · {n}", SEV_COLOR[s], True) for s, n in sev_counts.items())
        st.markdown(f"<div class='cc-card' style='display:flex;gap:18px;align-items:center;flex-wrap:wrap'>"
                    f"<svg width='160' height='160' viewBox='0 0 160 160'>{''.join(segs)}"
                    f"<text x='80' y='76' text-anchor='middle' font-size='26' font-weight='700' fill='#EAF2FF' font-family='Space Grotesk'>{total}</text>"
                    f"<text x='80' y='96' text-anchor='middle' font-size='9' fill='#93A7C9'>OPEN</text></svg>"
                    f"<div style='display:flex;flex-direction:column;gap:6px'>{legend}</div></div>", unsafe_allow_html=True)
        st.markdown("<div class='cc-sect' style='margin-top:16px'>Alignment trend (replay days)</div>", unsafe_allow_html=True)
        days = sorted({m["ts"].date() for m in st.session_state.messages})[-8:]
        pts = []
        scopes = st.session_state.scopes
        for d in days:
            sub = [m for m in st.session_state.messages if m["ts"].date() <= d]
            r = analyze(sub, st.session_state.thr, st.session_state.sens, scopes)
            pts.append((d, alignment(r["findings"])[0]))
        W, H = 340, 100
        xs = [16 + i * (W - 32) / max(len(pts) - 1, 1) for i in range(len(pts))]
        ys = [H - 18 - (v / 100) * (H - 34) for _, v in pts]
        poly = " ".join(f"{x:.0f},{y:.0f}" for x, y in zip(xs, ys))
        area = f"M {xs[0]:.0f} {H-14} L " + " L ".join(f"{x:.0f} {y:.0f}" for x, y in zip(xs, ys)) + f" L {xs[-1]:.0f} {H-14} Z"
        st.markdown(f"<div class='cc-card'><svg viewBox='0 0 {W} {H}' style='width:100%'>"
                    f"<defs><linearGradient id='tg' x1='0' y1='0' x2='0' y2='1'><stop offset='0%' stop-color='#29D8FF' stop-opacity='.35'/><stop offset='100%' stop-color='#FF4D8D' stop-opacity='.03'/></linearGradient></defs>"
                    f"<path d='{area}' fill='url(#tg)'/><polyline points='{poly}' fill='none' stroke='#29D8FF' stroke-width='2.2'/>"
                    f"<circle cx='{xs[-1]:.0f}' cy='{ys[-1]:.0f}' r='4' fill='#FF4D8D'/>"
                    f"<text x='{xs[-1]-4:.0f}' y='{ys[-1]-9:.0f}' text-anchor='end' font-size='11' fill='#EAF2FF' font-weight='700' font-family='JetBrains Mono'>{pts[-1][1]}</text>"
                    f"<text x='16' y='{H-2}' font-size='8' fill='#5E7396' font-family='JetBrains Mono'>{pts[0][0]:%b %d}</text>"
                    f"<text x='{W-16}' y='{H-2}' text-anchor='end' font-size='8' fill='#5E7396' font-family='JetBrains Mono'>{pts[-1][0]:%b %d}</text></svg>"
                    f"<div class='cc-mut' style='font-size:.72rem'>Score = 100 − weighted open findings. Dips as conflicts land; recovers as corrections supersede them.</div></div>", unsafe_allow_html=True)

def tab_eval(res):
    st.markdown("<div class='cc-sect'>Built-in test suite — labeled scenarios run through the live engine</div>", unsafe_allow_html=True)
    e = st.session_state["eval"]
    c1, c2 = st.columns([1, 2.4])
    with c1:
        if st.button("🧪 Re-run suite with current settings", key="b_eval", type="primary"):
            st.session_state["eval"] = run_eval(st.session_state.thr, st.session_state.sens, st.session_state.messages)
            st.toast("Evaluation complete", icon="🧪"); st.rerun()
    with c2:
        st.caption(f"Last run {e['at']:%H:%M:%S} · threshold {e['thr']:.2f} · {e['sens']} · suite runtime {e['runtime']:.0f} ms · live engine latency {res['latency']:.1f} ms for {len(st.session_state.messages)} messages / {res['n_claims']} claims")
    m = st.columns(6)
    cards = [kpi("Contradiction precision", f"{e['prec']:.0%}", f"TP {e['tp']} · FP {e['fp']}", C["green"] if e["prec"] >= 0.9 else C["amber"]),
             kpi("Recall", f"{e['rec']:.0%}", f"FN {e['fn']}", C["cyan"]),
             kpi("F1", f"{e['f1']:.2f}", "harmonic mean", C["blue"]),
             kpi("Semantic match acc.", f"{e['match_acc']:.0%}", "related vs unrelated", C["violet"]),
             kpi("Citation integrity", f"{e['cite']:.0%}", f"{e['cite_n']} live citations verified", C["teal"]),
             kpi("False positives", e["fp"], "guard cases held", C["green"] if e["fp"] == 0 else C["red"])]
    for col, h in zip(m, cards):
        with col: st.markdown(h, unsafe_allow_html=True)
    l, r = st.columns([1, 1.8])
    with l:
        st.markdown("<div class='cc-sect'>Confusion matrix (contradiction)</div>", unsafe_allow_html=True)
        st.markdown(f"<div class='cc-cm'><div class='h'></div><div class='h'>Pred ✓ conflict</div><div class='h'>Pred ✗</div>"
                    f"<div class='h'>Actual conflict</div><div style='color:{C['green']};font-weight:700'>TP {e['tp']}</div><div style='color:{C['amber']}'>FN {e['fn']}</div>"
                    f"<div class='h'>Actual other</div><div style='color:{C['red'] if e['fp'] else '#5E7396'};font-weight:700'>FP {e['fp']}</div><div style='color:{C['teal']};font-weight:700'>TN {e['tn']}</div></div>"
                    f"<div style='margin-top:10px;font-size:.76rem;color:var(--mut)'>Ambiguity detection accuracy: <b style='color:{C['ink']}'>{e['amb_acc']:.0%}</b></div>", unsafe_allow_html=True)
        with st.expander("Methodology"):
            st.markdown("- Each case is an isolated mini-corpus run through the **same extraction + matching + rule pipeline** as production.\n"
                        "- Guards tested: negation, reported speech, dimension separation, superseding corrections, cross-project scoping, numeric tolerance.\n"
                        "- Citation integrity: every live finding's quoted sentence must be a verbatim substring of its source message, with matching timestamp.\n"
                        "- Similarity: TF-IDF cosine over synonym-normalized tokens, entity-enriched, gated by the sidebar threshold.")
    with r:
        rows = []
        for i, row in enumerate(e["rows"]):
            mark = "<span class='cc-ok'>✓ PASS</span>" if row["ok"] else "<span class='cc-bad'>✗ FAIL</span>"
            rows.append([f"<span class='cc-mono'>{i+1:02d}</span>", esc(row["name"]), chip(row["expected"], C["blue"]),
                         chip(row["pred"], C["green"] if row["ok"] else C["red"]),
                         f"<span class='cc-mono'>{row['conf']:.0%}</span>", f"<span class='cc-faint' style='font-size:.7rem'>{esc(row['note'])}</span>", mark])
        st.markdown(tbl(["#", "Scenario", "Expected", "Predicted", "Conf.", "Guard tested", "Result"], rows, minw=700), unsafe_allow_html=True)

def tab_gov(res):
    st.markdown("<div class='cc-sect'>Role-based access</div>", unsafe_allow_html=True)
    caps = [("View findings & graph", 1, 1, 1), ("Raw author identities", 0, 1, 1), ("Import & inject messages", 0, 1, 1),
            ("Draft & approve clarifications", 0, 1, 1), ("Resolve / reopen / undo", 0, 1, 1), ("Export reports", 0, 1, 1),
            ("Department authorization scopes", 0, 0, 1), ("Remove messages / purge", 0, 0, 1), ("Audit export", 0, 0, 1)]
    rows = [[esc(n)] + ["<span class='cc-ok'>✓</span>" if v else "<span class='cc-faint'>—</span>" for v in (a, b, c)] for n, a, b, c in caps]
    st.markdown(tbl(["Capability", "Viewer", "Analyst", "Admin"], rows, minw=420), unsafe_allow_html=True)
    st.markdown("<div class='cc-sect' style='margin-top:18px'>Authorization scopes</div>", unsafe_allow_html=True)
    if "scopes" not in st.session_state: st.session_state.scopes = set(DEPTS)
    def scope_change(code):
        s = st.session_state.scopes
        if st.session_state[f"scope_{code}"]: s.add(code)
        else: s.discard(code)
        log_audit("Scope changed", f"{code} {'authorized' if code in s else 'revoked'} — analysis re-scoped")
    cols = st.columns(4)
    for i, d in enumerate(DEPTS):
        with cols[i % 4]:
            st.toggle(f"{d} · {DEPTS[d]}", value=d in st.session_state.scopes, key=f"scope_{d}",
                      disabled=not can("scopes"), on_change=scope_change, args=(d,),
                      help=None if can("scopes") else "Admin only")
    st.markdown("<div class='cc-lock'>🔒 Personal channels & private DMs — permanently excluded. Concord never monitors private communications without authorization.</div>", unsafe_allow_html=True)
    st.markdown("<div class='cc-policy' style='margin-top:12px'><b>Privacy guarantees</b> · Aggregate analytics only (no per-person metrics) · No personality or intent inference · "
                "Identity shield available at all times · Every finding cites its authorized source · Human review is mandatory before any clarification leaves the platform · Session-only storage; nothing leaves this process.</div>", unsafe_allow_html=True)
    st.markdown("<div class='cc-sect' style='margin-top:18px'>Audit trail</div>", unsafe_allow_html=True)
    arows = [[f"<span class='cc-mono'>{a['ts']:%H:%M:%S}</span>", chip(a["role"], C["violet"]), esc(a["action"]), esc(a["detail"])]
             for a in reversed(st.session_state.audit[-40:])]
    st.markdown(tbl(["Time (real)", "Actor", "Action", "Detail"], arows, minw=620), unsafe_allow_html=True)
    g1, g2, g3 = st.columns([1.2, 1.2, 2])
    with g1:
        audit_csv = pd.DataFrame(st.session_state.audit).to_csv(index=False)
        st.download_button("📤 Export audit CSV", audit_csv, file_name="concord_audit.csv", mime="text/csv",
                           key="b_audit_dl", disabled=not can("audit_export"), help=None if can("audit_export") else "Admin only")
    with g2:
        if st.button("🗑 Purge workspace", key="b_purge", disabled=not can("purge"), help=None if can("purge") else "Admin only"):
            snapshot("Purge workspace")
            st.session_state.messages = []; st.session_state.meta = {}
            st.session_state.sim["playing"] = False
            log_audit("Workspace purged", "all messages removed (undo available)")
            feed_add("🗑", "warn", "Workspace purged by Admin — restore or undo to continue", sim_clock())
            st.toast("Workspace purged — undo available in sidebar", icon="🗑"); st.rerun()
    st.caption("Retention: this demo keeps data in session memory only. Restarting the app or the replay restores the synthetic corpus.")

# ---------------------------------------------------------------------------
# MAIN — analysis runs FIRST so every renderer (incl. sidebar) has results.
# ---------------------------------------------------------------------------
def main():
    init_state()
    sim = st.session_state.sim
    thr = st.session_state.get("thr", 0.18)
    sens = st.session_state.get("sens", "Balanced")
    spd = st.session_state.get("spd", 1.0)
    interval = max(0.5, 2.4 / spd)
    # auto-ingest (elapsed-time gated so widget clicks never double-ingest)
    if sim["playing"] and sim["i"] < len(EVENTS) and time.time() - sim["last"] >= interval:
        ingest_one()
        if sim["i"] >= len(EVENTS):
            sim["playing"] = False
            feed_add("🏁", "good", "Replay complete — corrections auto-resolved 2 conflicts & 1 ambiguity; open items await human clarification", sim_clock())
    res = analyze(st.session_state.messages, thr, sens, st.session_state.scopes)
    res["findings"] = apply_meta(res["findings"])
    if not sim["known"]:
        sim["known"] = {f["fid"]: f["status"] for f in res["findings"]}
    else:
        diff_feed(res)
    st.session_state.last_res = res
    # sidebar (safe now: last_res exists; build_report also has its own fallback)
    render_sidebar()
    role = st.session_state.role
    score, slabel, scol = alignment(res["findings"])
    crit = [f for f in res["findings"] if f["severity"] == "Critical" and f["status"] in ("open", "drafted")]
    live_badge = (chip("LIVE", C["green"], True, True) if sim["playing"] and sim["i"] < len(EVENTS)
                  else chip("PAUSED", C["amber"], True) if sim["i"] < len(EVENTS) else chip("REPLAY COMPLETE", C["teal"], True))
    shield_chip = chip("🛡 shield on", C["teal"], True) if shield_on() else ""
    st.markdown(f"<div class='cc-hdr'>"
                f"<svg width='42' height='42' viewBox='0 0 32 32'><polygon points='16,2 29,9.5 29,22.5 16,30 3,22.5 3,9.5' fill='rgba(41,216,255,.07)' stroke='#29D8FF' stroke-width='2'/><path d='M8 16 L13 21 L24 10' fill='none' stroke='#FF4D8D' stroke-width='2.6' stroke-linecap='round'/></svg>"
                f"<div><div class='cc-brand'>CON<em>CORD</em></div><div class='cc-tag'>Communication Misalignment Detector</div></div>"
                f"<div style='margin-left:auto;display:flex;gap:8px;flex-wrap:wrap;align-items:center'>"
                f"{chip('Meridian Labs · demo workspace', C['violet'])}{chip('role: ' + role, C['cyan'], True)}"
                f"{shield_chip}{chip(f'alignment {score}/100 · {slabel}', scol, True)}{live_badge}</div></div>", unsafe_allow_html=True)
    if crit:
        newest = max(crit, key=lambda f: f["created"])
        st.markdown(f"<div class='cc-alert'><span class='cc-dot cc-pulse-red' style='background:{C['red']}'></span>"
                    f"<b>{len(crit)} critical misalignment{'s' if len(crit) != 1 else ''} need clarification</b> — newest: {esc(PROJECTS[newest['project']]['name'])} · {esc(newest['label'])}. Draft a request from the spotlight below.</div>", unsafe_allow_html=True)
    else:
        st.markdown("<div class='cc-alert ok'>✅ No critical misalignments open — remaining items are lower severity or resolved.</div>", unsafe_allow_html=True)

    tabs = st.tabs(["🛰 Mission Control", "🚨 Findings", "🕸 Knowledge Graph", "📥 Inbox & Import", "📊 Analytics", "🧪 Evaluation", "🛡 Governance"])
    fallback_sleep = False
    with tabs[0]: fallback_sleep = tab_mission(res, interval)
    with tabs[1]: tab_findings(res)
    with tabs[2]: tab_graph(res)
    with tabs[3]: tab_inbox(res)
    with tabs[4]: tab_analytics(res)
    with tabs[5]: tab_eval(res)
    with tabs[6]: tab_gov(res)

    st.markdown(f"<div class='cc-foot'><span>CONCORD · synthetic authorized data</span><span>engine {res['latency']:.1f} ms</span>"
                f"<span>{res['n_claims']} claims · {len(res['supports'])} aligned links</span>"
                "<span>no external calls · no API key · session-only</span><span>human review required for all clarifications</span></div>", unsafe_allow_html=True)
    if fallback_sleep:
        time.sleep(max(0.05, interval - (time.time() - sim["last"])))
        st.rerun()

main()