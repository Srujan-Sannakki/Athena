"""Bounded, synthetic multi-user load and logical disaster-recovery rehearsal.

Run only via qa-local.sh --extended or qa-ci-extended.sh against a private temporary cluster.
No production DSN, external requests, or real account data is accepted.
"""
import argparse
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack
from hashlib import sha256
from io import BytesIO
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from time import monotonic
from zipfile import ZipFile
from uuid import uuid4

import psycopg
from psycopg import sql
from psycopg.conninfo import conninfo_to_dict, make_conninfo
from fastapi.testclient import TestClient
from studio import engine
from studio.local import app
from tests.test_storage import isolated_postgres


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def safe_dsn(ci=False):
    dsn = os.environ.get("ATHENA_TEST_DATABASE_URL", "")
    params = conninfo_to_dict(dsn)
    if ci:
        name=params.get("dbname", "")
        import re
        if (os.getenv("GITHUB_ACTIONS") != "true" or os.getenv("RUNNER_ENVIRONMENT") != "github-hosted"
                or not re.fullmatch(r"athena_qa_[0-9a-f]{16}", name) or params.get("user") != name
                or params.get("host") != "127.0.0.1" or not params.get("port", "").isdigit()
                or not 1024 <= int(params["port"]) <= 65535 or set(params) != {"dbname","host","port","user"}
                or not re.fullmatch(r"[0-9a-f]{64}", os.getenv("PGPASSWORD", ""))):
            raise SystemExit("Invalid disposable hosted CI database.")
        return dsn
    host = Path(params.get("host", ""))
    if params.get("dbname") != "athena_qa" or not host.is_absolute() or not host.name.startswith("athena-qa.") or host.parent.resolve() != Path("/tmp").resolve() or set(params) != {"dbname","host","port"} or params.get("port") != "55433":
        raise SystemExit("Run this only through scripts/qa-local.sh --extended (private disposable database).")
    return dsn


def post(client, action, data):
    response = client.post("/studio-api/"+action,json=data)
    require(response.is_success, f"{action}: HTTP {response.status_code}")
    return response.json()


def load(users, stack):
    start = monotonic()
    clients = [TestClient(app,headers={"X-Athena-Request":"1"}) for _ in range(users)]
    for client in clients:
        stack.callback(client.close)
    def prepare(i):
        begin=monotonic()
        client=clients[i]
        post(client,"auth/register",{"email":f"stress{i}@example.invalid","password":"test-only-password"})
        jobs=[]
        for index in range(2):
            spec=({"flow":"data","source":"Region,Amount\nNorth,10.25\nSouth,5.50\nNorth,2.75","group":"Region","amount":"Amount","unit":"INR"}
                  if index==0 else {"flow":"notes","source":"TODO: owner: Priya; due: 2026-12-31; prepare release notes."})
            job=post(client,"create",dict(spec,name=f"Stress {i} {index}",goal="Audit the supplied records",provider="Local",calls=0,seconds=600,money=0))
            require(job["state"]=="pending","Unapproved job was not pending")
            post(client,"approve",{"id":job["id"],"version":job["version"]})
            jobs.append(job["id"])
        return jobs,monotonic()-begin
    with ThreadPoolExecutor(max_workers=4) as pool:
        prepared=list(pool.map(prepare,range(users)))
    jobs=[item[0] for item in prepared]
    timings=sorted(item[1] for item in prepared)
    print(f"Prepared {users} isolated users, {2*users} approved jobs; per-user setup max {max(timings):.2f}s",flush=True)
    # 3 workers mirror the Studio process. A bounded loop detects stalls.
    with ThreadPoolExecutor(max_workers=3) as pool:
        for _ in range(users*12):
            if not any(list(pool.map(lambda _:engine.work(),range(3)))):
                break
    for i,client in enumerate(clients):
        for index,job in enumerate(jobs[i]):
            own=f"/studio-api/jobs/{job}"
            foreign=f"/studio-api/jobs/{jobs[(i+1)%users][index]}"
            require(client.get(foreign).status_code==404,"Cross-user read allowed")
            require(client.get(foreign+"/download").status_code==404,"Cross-user download allowed")
            result=client.get(own).json()
            require(result["state"]=="finished","Run did not complete")
            require(all(t["state"]=="done" and t["attempt"]==1 for t in result["tasks"]),"Task duplicate or failure")
            require(result["calls"]==0 and result["spent"]==0,"Unexpected AI usage")
            downloaded=client.get(own+"/download")
            require(downloaded.is_success,"Download failed")
            with ZipFile(BytesIO(downloaded.content)) as archive:
                files={name.rsplit("/",1)[-1]:archive.read(name) for name in archive.namelist()}
                if index==0:
                    require(b"13.00" in files["totals.csv"] and b"5.50" in files["totals.csv"],"Incorrect totals")
                else:
                    require(b"Priya" in files["actions.md"] and b"Source line 1" in files["actions.md"],"Missing cited action")
    print(f"PASS: {2*users} jobs, exactly-once attempts, verified outputs and {4*users} cross-user denials in {monotonic()-start:.2f}s",flush=True)


def fingerprints(dsn,schema):
    result={}
    with psycopg.connect(dsn) as db:
        tables=db.execute("SELECT tablename FROM pg_tables WHERE schemaname=%s ORDER BY tablename",(schema,)).fetchall()
        for (table,) in tables:
            digest=sha256(); count=0
            rows=db.execute(sql.SQL("SELECT row_to_json(t)::text FROM {}.{} t ORDER BY row_to_json(t)::text COLLATE \"C\"").format(sql.Identifier(schema),sql.Identifier(table)))
            for (row,) in rows:
                digest.update(row.encode()+b"\n"); count+=1
            result[table]=(count,digest.hexdigest())
        require(db.execute("SELECT 1 FROM pg_extension WHERE extname='vector'").fetchone() is not None,"pgvector missing")
    return result


def restore(dsn,schema,pg_bin):
    start=monotonic()
    restored="athena_dr_"+uuid4().hex
    target=make_conninfo(dsn,dbname=restored)
    with TemporaryDirectory(prefix="athena-dr-") as tmp, psycopg.connect(dsn,autocommit=True) as admin:
        archive=Path(tmp)/"synthetic.dump"
        before=fingerprints(dsn,schema)
        admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(restored)))
        try:
            with archive.open("xb") as output:
                subprocess.run([str(pg_bin/"pg_dump"),"--dbname",dsn,"--format=custom","--no-owner","--no-privileges"],stdout=output,check=True,timeout=120)
            archive.chmod(0o600)
            checksum=sha256(archive.read_bytes()).hexdigest()
            with archive.open("rb") as source:
                subprocess.run([str(pg_bin/"pg_restore"),"--dbname",target,"--exit-on-error","--no-owner","--no-privileges"],stdin=source,check=True,timeout=120)
            require(checksum==sha256(archive.read_bytes()).hexdigest(),"Archive changed during restore")
            require(before==fingerprints(target,schema),"Restored table contents differ")
            print(f"PASS: disaster recovery restored {len(before)} tables with identical row fingerprints and pgvector in {monotonic()-start:.2f}s",flush=True)
        finally:
            admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(restored)))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--users",type=int,default=12,choices=range(2,25),metavar="2..24")
    parser.add_argument("--pg-bin",type=Path,required=True)
    parser.add_argument("--ci",action="store_true",help="Hosted CI disposable database only.")
    args=parser.parse_args()
    dsn=safe_dsn(args.ci)
    with isolated_postgres(dsn) as schema, ExitStack() as stack:
        engine.init()
        load(args.users,stack)
        restore(dsn,schema,args.pg_bin)
