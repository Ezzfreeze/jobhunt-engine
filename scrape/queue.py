#!/usr/bin/env python3
"""CLI over the agent_tasks queue. The dashboard buttons enqueue tasks; Claude
drains them when in-session.

  python scrape/queue.py list                 # pending tasks (JSON)
  python scrape/queue.py list --status all
  python scrape/queue.py done 7 --result "CV at apply/cv/..."
  python scrape/queue.py fail 7 --result "site blocked"
"""
import sys, os, json, argparse
sys.path.insert(0, os.path.dirname(__file__))
import db as dbmod


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)
    pl = sub.add_parser("list"); pl.add_argument("--status", default="queued")
    pd = sub.add_parser("done"); pd.add_argument("task_id", type=int); pd.add_argument("--result", default="")
    pf = sub.add_parser("fail"); pf.add_argument("task_id", type=int); pf.add_argument("--result", default="")
    args = ap.parse_args()
    conn = dbmod.init_db()

    if args.cmd == "list":
        rows = dbmod.list_tasks(conn, args.status)
        out = []
        for r in rows:
            job = dbmod.task_job(conn, r["job_id"]) if r["job_id"] else None
            out.append({"task_id": r["task_id"], "action": r["action"], "status": r["status"],
                        "job_id": r["job_id"],
                        "title": job["title"] if job else None,
                        "company": job["company"] if job else None,
                        "url": job["url"] if job else None,
                        "track": job["track"] if job else None,
                        "created_at": r["created_at"]})
        print(json.dumps(out, indent=2, ensure_ascii=False))
    elif args.cmd == "done":
        dbmod.set_task(conn, args.task_id, "done", args.result or None)
        print("task", args.task_id, "-> done")
    elif args.cmd == "fail":
        dbmod.set_task(conn, args.task_id, "failed", args.result or None)
        print("task", args.task_id, "-> failed")


if __name__ == "__main__":
    main()
