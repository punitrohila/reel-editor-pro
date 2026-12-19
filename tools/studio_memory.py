"""Private, versioned studio experience. JSON is data throughout this module."""
import json
import hashlib
import os
import re
import sqlite3
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path

BASE = Path.home() / "AppData/Local/AI-Video-Studio"
CATEGORIES = "preference creative tool error brand project reference performance".split()
SCOPES = {"global": 1, "content": 2, "brand": 3, "project": 4}
STATES = {"pending", "approved", "rejected", "observed"}
SOURCES = {"explicit", "observed", "reported", "inferred", "proposal"}
DEFAULTS = dict(scope="global", brand="", project="", content="", tool="", language="", style="",
                source="explicit", approval="pending", confidence=None, supersedes="")
SECRET = re.compile(r'-----BEGIN [\w ]*PRIVATE KEY|(?:Bearer\s+[a-z0-9._-]{12,}|sk-[a-z0-9_-]{16,}|gh[pousr]_[a-z0-9]{16,}|AKIA[A-Z0-9]{16}|(?:password|api[_ -]?key|access[_ -]?token|client[_ -]?secret|credential)\s*["\x27]?\s*[:=])', re.I)

def dump(v):
    return json.dumps(v, ensure_ascii=False, sort_keys=True, allow_nan=False, separators=(",", ":"))

def utc():
    return datetime.now(timezone.utc).isoformat()

def name(value):
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", value):
        raise ValueError("Use a local name with letters, numbers, hyphens or underscores")
    return value

def confined(folder, filename):
    path=(folder/filename).resolve()
    if not path.is_relative_to(folder.resolve()) or not path.is_relative_to(BASE.resolve()):
        raise ValueError("outside private studio directory")
    return path

def record(category,key,payload,evidence,**tags):
    return dict(DEFAULTS,category=category,key=key,payload=payload,evidence=evidence) | tags

def check_refs(value):
    if isinstance(value,list):
        for item in value:check_refs(item)
    if isinstance(value,dict):
        for k,v in value.items():
            if re.fullmatch(r"(?:authorization|credentials?|password|passphrase|secret|token|api[_-]?key|(?:access|refresh|auth|session)[_-]?token|private[_-]?key)",k,re.I):
                raise ValueError("credential fields cannot be stored")
            if k.lower() in {"path","preview","local_ref","asset_path","logo_path","watermark_path","intro_path","outro_path","music_path"}:
                if not isinstance(v,str) or not Path(v).is_relative_to(BASE) or not Path(v).resolve().is_relative_to(BASE.resolve()):
                    raise ValueError("asset references must stay under the private studio directory")
            check_refs(v)

def validate(r):
    if set(r)!=set(DEFAULTS)|{"category","key","payload","evidence"}:raise ValueError("invalid record fields")
    if r["category"] not in CATEGORIES or r["approval"] not in STATES or r["source"] not in SOURCES or r["scope"] not in SCOPES:
        raise ValueError("invalid category, provenance, approval or scope")
    for k in set(r)-{"confidence","payload"}:
        if not isinstance(r[k],str) or len(r[k])>1600:raise ValueError("invalid "+k)
    if not r["key"].strip() or not r["evidence"].strip() or not isinstance(r["payload"],dict) or not r["payload"]:raise ValueError("payload, key and evidence required")
    for scope,field in (("project","project"),("content","content"),("brand","brand")):
        if r["scope"]==scope and not r[field]:raise ValueError("missing scope identity")
    if r["category"]=="brand" and (not r["brand"] or r["scope"]!="brand"):raise ValueError("brand profile needs brand scope")
    if r["category"]=="preference" and "value" not in r["payload"]:raise ValueError("preference needs value")
    if r["category"]=="performance" and not {"platform","video_id","revision","measured_at"}<=r["payload"].keys():raise ValueError("analytics identity and date required")
    if r["category"]=="performance":
        datetime.fromisoformat(r["payload"]["measured_at"])
        for metric in ("views","watch_time","engagement"):
            if metric in r["payload"] and (type(r["payload"][metric]) not in (int,float) or r["payload"][metric]<0):raise ValueError("invalid performance measure")
    check_refs(r["payload"])
    if r["confidence"] is not None and (type(r["confidence"]) not in (int,float) or not 0<=r["confidence"]<=1):raise ValueError("invalid confidence")
    if r["source"] in ("inferred","proposal") and r["approval"]=="approved":raise ValueError("approval needs explicit evidence")
    text=dump(r)
    if len(text)>180000 or SECRET.search(text):raise ValueError("oversized or credential-like memory")
    return r

def identity(r):
    keys=("category","scope","brand","project","content","language","style","tool","key","evidence")
    return str(uuid.uuid5(uuid.NAMESPACE_URL,dump([r[k] for k in keys])))

class Store:
    def __init__(self,space="studio"):
        self.folder=confined(BASE,"memory/"+name(space))
        self.folder.mkdir(parents=True,exist_ok=True)
        self.db=sqlite3.connect(confined(self.folder,"studio.sqlite3"),timeout=60,isolation_level=None)
        self.db.row_factory=sqlite3.Row
        self.db.execute("PRAGMA secure_delete=ON")
        self.db.execute("PRAGMA temp_store=MEMORY")
        with self.tx():
            version=self.db.execute("PRAGMA user_version").fetchone()[0]
            if version>2:raise ValueError("newer memory format")
            if version<1:
                self.db.execute("CREATE TABLE memories(id TEXT PRIMARY KEY, body TEXT NOT NULL, version INTEGER NOT NULL, active INTEGER NOT NULL, created TEXT NOT NULL, updated TEXT NOT NULL)")
                self.db.execute("CREATE TABLE audit(seq INTEGER PRIMARY KEY,id TEXT NOT NULL, action TEXT NOT NULL,at TEXT NOT NULL,version INTEGER NOT NULL)")
                self.db.execute("PRAGMA user_version=1")
            if version<2:
                self.db.execute("CREATE TABLE forgotten(id TEXT PRIMARY KEY)")
                self.db.execute("CREATE INDEX scope_index ON memories(active,json_extract(body,'$.brand'),json_extract(body,'$.category'))")
                self.db.execute("PRAGMA user_version=2")
    @contextmanager
    def tx(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:yield
        except BaseException:
            self.db.rollback()
            raise
        else:self.db.commit()
    def log(self,id,action,v):
        self.db.execute("INSERT INTO audit(id,action,at,version) VALUES (?,?,?,?)",(id,action,utc(),v))
    def put(self,r):
        with self.tx():return self.insert(r)
    def insert(self,r):
        validate(r);id=identity(r);body=dump(r)
        if self.db.execute("SELECT 1 FROM forgotten WHERE id=?",(id,)).fetchone():return None
        row=self.db.execute("SELECT * FROM memories WHERE id=?",(id,)).fetchone()
        if row:
            if row["body"]!=body:raise ValueError("existing identity has different data; use update")
            return id
        previous=r["supersedes"]
        if previous:
            old=self.get(previous)
            if any(old[k]!=r[k] for k in ("scope","brand","project","content","key","category","language","style","tool")):raise ValueError("supersession scope mismatch")
            if not old["active"]:raise ValueError("superseded concurrently")
            self.db.execute("UPDATE memories SET active=0,updated=? WHERE id=?",(utc(),previous))
            self.log(previous,"superseded",old["version"])
        version=self.get(previous)["version"]+1 if previous else 1
        now=utc()
        self.db.execute("INSERT INTO memories VALUES (?,?,?,?,?,?)",(id,body,version,int(r["approval"]!="rejected"),now,now))
        self.log(id,"add",version)
        return id
    def observe(self,r):
        """Refresh a mutable evidence file without duplicating active observations."""
        first=identity(r)
        row=self.db.execute("SELECT id,body,active FROM memories WHERE id=?",(first,)).fetchone()
        if not row:return self.insert(r)
        while not row["active"]:
            row=self.db.execute("SELECT id,body,active FROM memories WHERE json_extract(body,'$.supersedes')=?",(row["id"],)).fetchone()
            if not row:return first
        old=json.loads(row["body"])
        if old["source"]=="explicit" or old["payload"]==r["payload"]:return row["id"]
        fingerprint=hashlib.sha256(dump(r["payload"]).encode()).hexdigest()[:16]
        return self.insert(r|dict(supersedes=row["id"],evidence=r["evidence"]+"#snapshot-"+fingerprint+"-"+row["id"][:8]))
    def get(self,id):
        row=self.db.execute("SELECT * FROM memories WHERE id=?",(id,)).fetchone()
        if not row:raise KeyError(id)
        d=dict(row);return json.loads(d.pop("body"))|d
    def revise(self,id,changes,evidence):
        with self.tx():
            old=self.get(id)
            r={k:old[k] for k in set(DEFAULTS)|{"category","key","payload","evidence"}}
            if set(changes)-{"payload","approval","source","confidence"}:raise ValueError("immutable scope")
            return self.insert(r|changes|dict(evidence=evidence,supersedes=id))
    def forget(self,id):
        with self.tx():
            self.get(id)
            ids={id}
            links=[(x[0],x[1]) for x in self.db.execute("SELECT id,json_extract(body,'$.supersedes') FROM memories")]
            while True:
                before=len(ids)
                for a,b in links:
                    if b and (a in ids or b in ids):ids.update([a,b])
                if len(ids)==before:break
            for i in ids:
                self.db.execute("DELETE FROM memories WHERE id=?",(i,))
                self.db.execute("INSERT OR IGNORE INTO forgotten VALUES (?)",(i,))
                self.log(i,"forget",0)
    def search(self,brand="",project="",content="",query="",category="",limit=30,language="",style=""):
        sql="SELECT id FROM memories WHERE active=1";args=[]
        for k,v in dict(brand=brand,project=project,content=content,language=language,style=style).items():
            sql+=f" AND json_extract(body,'$.{k}') IN ('',?)";args.append(v)
        if category:sql+=" AND json_extract(body,'$.category')=?";args.append(category)
        tokens=re.findall(r"[\w-]+",query.casefold())[:12]
        if tokens:
            try:self.db.execute("CREATE VIRTUAL TABLE temp.memory_search USING fts5(mid UNINDEXED,body)")
            except sqlite3.OperationalError as exc:
                if "no such module" not in str(exc):raise
            else:
                try:
                    self.db.execute("INSERT INTO temp.memory_search SELECT id,body FROM ("+sql.replace("SELECT id FROM","SELECT id,body FROM")+")",args)
                    match=" AND ".join('"'+t+'"' for t in tokens)
                    return [self.get(row[0]) for row in self.db.execute("SELECT mid FROM temp.memory_search WHERE memory_search MATCH ? ORDER BY rank,mid LIMIT ?",(match,limit))]
                finally:self.db.execute("DROP TABLE temp.memory_search")
        for token in tokens:
            sql+=" AND instr(lower(body),?)>0";args.append(token)
        return [self.get(row[0]) for row in self.db.execute(sql+" ORDER BY updated DESC,id LIMIT ?",[*args,limit])]
    def snapshot(self,label,backup=False):
        dst=confined(self.folder,name(label)+(".backup.json" if backup else ".export.json"))
        with self.tx():
            data={k:[dict(x) for x in self.db.execute("SELECT * FROM "+k)] for k in ("memories","forgotten","audit")}
            tmp=confined(self.folder,"snapshot-"+uuid.uuid4().hex+".tmp")
            try:
                with tmp.open("x",encoding="utf8") as f:
                    json.dump(dict(format=2,**data),f,ensure_ascii=False)
                    f.flush();os.fsync(f.fileno())
                os.link(tmp,dst)  # Atomic creation; an existing named snapshot is immutable.
            finally:tmp.unlink(missing_ok=True)
        return str(dst)
    def load(self,label,restore=False):
        path=confined(self.folder,name(label)+(".backup.json" if restore else ".export.json"))
        data=json.loads(path.read_text(encoding="utf8"))
        if data["format"]!=2:raise ValueError("unsupported backup")
        with self.tx():
            if restore:
                for table in ("memories","audit","forgotten"):self.db.execute("DELETE FROM "+table)
            for row in data["forgotten"]:
                self.db.execute("INSERT OR IGNORE INTO forgotten VALUES (?)",(str(uuid.UUID(row["id"])),))
                self.db.execute("DELETE FROM memories WHERE id=?",(row["id"],))
            for row in data["memories"]:
                body=validate(json.loads(row["body"]))
                for key in ("created","updated"):datetime.fromisoformat(row[key])
                if identity(body)!=row["id"] or row["active"] not in (0,1) or type(row["version"])!=int:raise ValueError("invalid backup row")
                if self.db.execute("SELECT 1 FROM forgotten WHERE id=?",(row["id"],)).fetchone():continue
                existing=self.db.execute("SELECT body FROM memories WHERE id=?",(row["id"],)).fetchone()
                if existing and existing[0]!=row["body"]:raise ValueError("import conflict")
                self.db.execute("INSERT OR IGNORE INTO memories VALUES(?,?,?,?,?,?)",tuple(row[k] for k in ("id","body","version","active","created","updated")))
            if restore:
                for a in data["audit"]:
                    if a["action"] not in {"add","superseded","forget"}:raise ValueError("invalid audit event")
                    datetime.fromisoformat(a["at"])
                    self.db.execute("INSERT INTO audit VALUES(?,?,?,?,?)",(int(a["seq"]),str(uuid.UUID(a["id"])),a["action"],a["at"],int(a["version"])))
            self.db.execute("UPDATE memories SET active=0 WHERE id IN (SELECT json_extract(body,'$.supersedes') FROM memories)")
    def counts(self):
        return {r[0]:r[1] for r in self.db.execute("SELECT json_extract(body,'$.category'),count(*) FROM memories WHERE active=1 GROUP BY 1")}

