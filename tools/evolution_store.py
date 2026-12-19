"""Local proposal lifecycle and atomic version ledger, separate from editorial memory."""
import hashlib
import json
import sqlite3
import uuid
from contextlib import contextmanager
from pathlib import Path
from jsonschema import validate
from studio_memory import BASE,confined,name,utc,dump,SECRET
from route_engine import PROJECT,read,digest,save

KINDS=("rule","template","skill","repository","upgrade","workflow","feedback")
STATES=["Discovered","Proposed","Approved for development","Implemented in isolation","Testing","Passed","Failed","Awaiting promotion approval","Promoted","Rejected","Rolled back"]
def hashed(data):return hashlib.sha256(dump(data).encode()).hexdigest()
def slot_key(component,options):
    scope=[options.get("brand",""),options.get("project","")]
    return component+"@"+hashed(scope)[:16] if any(scope) else component
def package_files(folder):
    return {str(f.relative_to(folder).as_posix()):digest(f) for f in sorted(folder.rglob("*")) if f.is_file() and
            not set(f.relative_to(folder).parts)&{"renders","__pycache__","tests"}}
class Evolution:
    def __init__(self,space="studio"):
        self.space=name(space);self.root=confined(BASE,"evolution/"+self.space);self.root.mkdir(parents=True,exist_ok=True)
        self.db=sqlite3.connect(confined(self.root,"ledger.sqlite3"),timeout=30,isolation_level=None)
        self.db.row_factory=sqlite3.Row
        self.db.executescript("""
        CREATE TABLE IF NOT EXISTS proposals(id TEXT PRIMARY KEY,dedup TEXT NOT NULL,body TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS proposal_key ON proposals(dedup);
        CREATE TABLE IF NOT EXISTS ledger(seq INTEGER PRIMARY KEY,proposal TEXT,at TEXT,state TEXT,detail TEXT);
        CREATE TABLE IF NOT EXISTS active(component TEXT PRIMARY KEY,proposal TEXT,manifest TEXT);
        CREATE TABLE IF NOT EXISTS snapshots(proposal TEXT PRIMARY KEY,previous TEXT);
        CREATE TABLE IF NOT EXISTS monitors(job TEXT PRIMARY KEY,at TEXT,body TEXT);
        """)
    @contextmanager
    def tx(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:yield
        except BaseException:self.db.rollback();raise
        else:self.db.commit()
    def get(self,id):
        r=self.db.execute("SELECT body FROM proposals WHERE id=?",(id,)).fetchone()
        if not r:raise ValueError("unknown proposal")
        return json.loads(r[0])
    def list(self):
        return [json.loads(r[0]) for r in self.db.execute("SELECT body FROM proposals ORDER BY rowid DESC")]
    def folder(self,id):
        self.get(id);return confined(self.root,id+"/package")
    def persist(self,p,state,detail):
        p["status"]=state
        validate(p,read(PROJECT/"config/improvement-proposal.schema.json"))
        self.db.execute("UPDATE proposals SET body=? WHERE id=?",(dump(p),p["id"]))
        self.db.execute("INSERT INTO ledger(proposal,at,state,detail) VALUES(?,?,?,?)",(p["id"],utc(),state,dump(detail)))
    def propose(self,kind,problem,evidence,refs,component,options=None):
        if kind not in KINDS or not problem.strip() or not (evidence or refs):raise ValueError("category, problem and linked evidence required")
        name(component);options=options or {}
        if len(dump([problem,refs,options]))>24000 or SECRET.search(dump([problem,refs,options])):raise ValueError("invalid proposal input")
        if evidence:
            from studio_memory import Store
            mem=Store(self.space)
            try:
                records=[mem.get(mid) for mid in evidence]
                for field in ("brand","project"):
                    owners={r[field] for r in records if r[field]}
                    if len(owners)>1 or owners and options.get(field,next(iter(owners))) not in owners:raise ValueError("evidence crosses scope")
                    if owners:options[field]=next(iter(owners))
            finally:mem.db.close()
        key=hashed([kind,component,options.get("brand",""),options.get("project",""),problem])
        with self.tx():
            for row in self.db.execute("SELECT body FROM proposals WHERE dedup=? ORDER BY rowid DESC",(key,)):
                old=json.loads(row[0]);new=set(evidence)-set(old["memory_ids"])
                if old["status"]=="Proposed" and (new or set(refs)-set(old["evidence"])):
                    old["memory_ids"]=sorted(set(old["memory_ids"])|set(evidence));old["evidence"]=sorted(set(old["evidence"])|set(refs))
                    self.persist(old,"Proposed",{"additional_evidence":True});return old
                if old["status"] not in ("Failed","Rejected","Rolled back") or not(new or set(refs)-set(old["evidence"])):return old
            id=uuid.uuid4().hex
            active=self.db.execute("SELECT proposal FROM active WHERE component=?",(slot_key(component,options),)).fetchone()
            p=dict(format="studio.improvement.v1",id=id,created=utc(),category=kind,problem=problem,memory_ids=sorted(set(evidence)),evidence=refs,
                   component=component,current_version=active[0] if active else "baseline",candidate_version=id,change=options,
                   benefit=options.get("benefit","Evaluate "+component+" for the evidenced task"),risks=["incorrect scope or changed output","resource consumption"],
                   dependencies=options.get("dependencies",[]),estimated_cost_usd=0,test_plan=options.get("test_plan",["paired workload","invalid and valid input","scope and integrity"]),
                   baseline={},candidate={},approvals={},status="Discovered",promotion=None,rollback=None,files={})
            self.db.execute("INSERT INTO proposals VALUES(?,?,?)",(id,key,dump(p)))
            self.persist(p,"Discovered",{"evidence":refs});self.persist(p,"Proposed",{})
            return p
    def transition(self,id,allowed,state,detail=None,**updates):
        with self.tx():
            p=self.get(id)
            if p["status"] not in allowed:raise ValueError("invalid transition from "+p["status"])
            p.update(updates);self.persist(p,state,detail or {});return p
    def approve(self,id,stage,statement):
        if not statement or not statement.strip() or SECRET.search(statement):raise ValueError("explicit decision evidence required")
        p=self.get(id);entry=dict(at=utc(),statement=statement,space=self.space)
        if stage=="development":return self.transition(id,["Proposed"],"Approved for development",entry,approvals=dict(p["approvals"],development=entry))
        if stage!="promotion" or p["status"]!="Awaiting promotion approval":raise ValueError("candidate must pass before promotion approval")
        entry["files_digest"]=hashed(p["files"])
        return self.transition(id,[p["status"]],p["status"],entry,approvals=dict(p["approvals"],promotion=entry))
    def promote(self,id):
        with self.tx():
            p=self.get(id);a=p["approvals"].get("promotion",{})
            if p["status"]!="Awaiting promotion approval" or a.get("files_digest")!=hashed(p["files"]):raise ValueError("separate promotion approval required")
            if not self.space.startswith("test-") and p["candidate"].get("qualified_files")!=hashed(p["files"]):
                raise ValueError("production promotion requires passing the regression suite for this package")
            if package_files(self.folder(id))!=p["files"]:raise ValueError("candidate changed since testing")
            if p["category"]=="feedback":raise ValueError("feedback needs an implemented, tested asset or rule")
            slot=slot_key(p["component"],p["change"])
            old=self.db.execute("SELECT proposal,manifest FROM active WHERE component=?",(slot,)).fetchone()
            if (old[0] if old else "baseline")!=p["current_version"]:raise ValueError("active version changed; re-evaluate candidate")
            previous=dict(old) if old else None
            self.db.execute("INSERT INTO snapshots VALUES(?,?)",(id,dump(previous)))
            self.db.execute("INSERT OR REPLACE INTO active VALUES(?,?,?)",(slot,id,dump(p["files"])))
            p["promotion"]=dict(at=utc(),files=p["files"],previous=p["current_version"],namespace=self.space,dependencies=p["dependencies"],memory_migrations=[])
            p["rollback"]="snapshot:"+id;self.persist(p,"Promoted",p["promotion"]);return p
    def rollback(self,id,reason):
        with self.tx():
            p=self.get(id);slot=slot_key(p["component"],p["change"]);old=self.db.execute("SELECT proposal FROM active WHERE component=?",(slot,)).fetchone()
            if p["status"]!="Promoted" or not old or old[0]!=id:raise ValueError("rollback applies only to the active version")
            prior=json.loads(self.db.execute("SELECT previous FROM snapshots WHERE proposal=?",(id,)).fetchone()[0])
            if prior:
                if package_files(self.folder(prior["proposal"]))!=json.loads(prior["manifest"]):raise ValueError("previous version no longer intact")
                self.db.execute("UPDATE active SET proposal=?,manifest=? WHERE component=?",(prior["proposal"],prior["manifest"],slot))
            else:self.db.execute("DELETE FROM active WHERE component=?",(slot,))
            self.persist(p,"Rolled back",dict(reason=reason,restored=p["current_version"]));return p
    def installed(self,kind,brand="",project=""):
        for row in self.db.execute("SELECT proposal,manifest FROM active"):
            p=self.get(row[0]);options=p["change"]
            if p["category"]!=kind or options.get("brand","") not in ("",brand) or options.get("project","") not in ("",project):continue
            folder=self.folder(p["id"])
            if package_files(folder)!=json.loads(row[1]):raise ValueError("active package integrity mismatch")
            yield p,folder

