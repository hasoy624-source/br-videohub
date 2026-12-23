"""Projects -> episodes -> shots -> takes (videos). Shot status is derived from its jobs and videos."""
from __future__ import annotations

import hashlib
import re
import unicodedata
from pathlib import Path

from ..db import dumps, loads, new_id, now_ms

SHOT_STATUS = ("empty", "queued", "running", "review", "picked", "failed")


def slugify(name: str) -> str:
    s = unicodedata.normalize("NFKD", name)
    s = re.sub(r"[^A-Za-z0-9]+", "-", s).strip("-").lower()
    return s or "project"


class Projects:
    def __init__(self, ctx):
        self.ctx = ctx
        self.db = ctx.db

    # ---- projects ---------------------------------------------------------------------------------------
    def create(self, name: str, description: str = "", defaults: dict | None = None, source_dir: str | None = None) -> dict:
        pid = new_id("p")
        now = now_ms()
        self.db.insert("projects", {"id": pid, "name": name.strip()[:120] or "未命名项目", "slug": slugify(name),
                                    "description": description[:2000], "defaults_json": dumps(defaults or {}),
                                    "source_dir": source_dir, "created_at": now, "updated_at": now})
        return self.get(pid)

    def get(self, pid: str) -> dict | None:
        r = self.db.one("SELECT * FROM projects WHERE id=?", (pid,))
        if not r:
            return None
        r["defaults"] = loads(r.pop("defaults_json", "{}"), {})
        return r

    def update(self, pid: str, fields: dict) -> dict | None:
        f = {}
        if "name" in fields:
            f["name"] = str(fields["name"]).strip()[:120]
        if "description" in fields:
            f["description"] = str(fields["description"])[:2000]
        if "defaults" in fields:
            f["defaults_json"] = dumps(fields["defaults"] or {})
        if "cover_video_id" in fields:
            f["cover_video_id"] = fields["cover_video_id"]
        if "archived" in fields:
            f["archived_at"] = now_ms() if fields["archived"] else None
        if f:
            f["updated_at"] = now_ms()
            self.db.update("projects", "id", pid, f)
        return self.get(pid)

    def delete(self, pid: str) -> None:
        """Deletes the project records only. Videos stay in the library (unassigned), files untouched."""
        self.db.x("UPDATE videos SET project_id=NULL, episode_id=NULL, shot_id=NULL WHERE project_id=?", (pid,))
        self.db.x("UPDATE jobs SET project_id=NULL, episode_id=NULL, shot_id=NULL WHERE project_id=? AND state IN ('succeeded','failed','cancelled','lost')", (pid,))
        self.db.x("DELETE FROM projects WHERE id=?", (pid,))

    def list(self, include_archived: bool = False) -> list[dict]:
        rows = self.db.q("SELECT * FROM projects " + ("" if include_archived else "WHERE archived_at IS NULL ") + "ORDER BY updated_at DESC")
        out = []
        for r in rows:
            r["defaults"] = loads(r.pop("defaults_json", "{}"), {})
            pid = r["id"]
            st = self.db.one("SELECT COUNT(*) AS shots, SUM(picked_video_id IS NOT NULL) AS picked, SUM(seconds) AS secs FROM shots WHERE project_id=?", (pid,)) or {}
            vs = self.db.one("SELECT COUNT(*) AS videos FROM videos WHERE project_id=? AND trashed_at IS NULL", (pid,)) or {}
            js = self.db.one("SELECT SUM(CASE WHEN state='succeeded' THEN (finished_at-started_at)/1000.0 END) AS gpu_s, "
                             "SUM(state IN ('queued','preparing','submitting','submitted','running')) AS active FROM jobs WHERE project_id=?", (pid,)) or {}
            energy = self.db.q("SELECT resources_json FROM jobs WHERE project_id=? AND state='succeeded' AND resources_json IS NOT NULL", (pid,))
            wh = sum(((loads(e["resources_json"], {}) or {}).get("energy_wh") or 0) for e in energy)
            covers = self.db.q("SELECT v.id FROM shots s JOIN videos v ON v.id=s.picked_video_id WHERE s.project_id=? ORDER BY s.position LIMIT 4", (pid,))
            if len(covers) < 4:
                covers += self.db.q("SELECT id FROM videos WHERE project_id=? AND trashed_at IS NULL ORDER BY COALESCE(finished_at, mtime) DESC LIMIT ?", (pid, 4 - len(covers)))
            r.update({"shots": st.get("shots") or 0, "picked": st.get("picked") or 0, "seconds": st.get("secs") or 0,
                      "videos": vs.get("videos") or 0, "gpu_s": round(js.get("gpu_s") or 0), "active": js.get("active") or 0,
                      "energy_wh": round(wh, 1), "covers": [f"/api/videos/{c['id']}/poster.jpg" for c in covers]})
            out.append(r)
        return out

    # ---- episodes / shots -----------------------------------------------------------------------------------
    def add_episode(self, pid: str, title: str, number: int | None = None) -> dict:
        pos = (self.db.val("SELECT MAX(position) FROM episodes WHERE project_id=?", (pid,), 0) or 0) + 1
        eid = new_id("e")
        now = now_ms()
        self.db.insert("episodes", {"id": eid, "project_id": pid, "number": number, "title": title[:120], "position": float(pos),
                                    "created_at": now, "updated_at": now})
        self._touch(pid)
        return self.db.one("SELECT * FROM episodes WHERE id=?", (eid,))

    def update_episode(self, eid: str, fields: dict) -> None:
        f = {k: fields[k] for k in ("title", "notes") if k in fields}
        if f:
            f["updated_at"] = now_ms()
            self.db.update("episodes", "id", eid, f)

    def delete_episode(self, eid: str) -> None:
        self.db.x("DELETE FROM episodes WHERE id=?", (eid,))

    def add_shot(self, pid: str, episode_id: str | None, code: str | None = None, title: str = "", prompt: str = "",
                 seconds: float = 10.0, mode: str = "ref2va", spec: dict | None = None, refs: list[dict] | None = None,
                 source_path: str | None = None) -> dict:
        pos = (self.db.val("SELECT MAX(position) FROM shots WHERE project_id=? AND COALESCE(episode_id,'')=COALESCE(?, '')",
                           (pid, episode_id), 0) or 0) + 1
        if not code:
            n = self.db.val("SELECT COUNT(*) FROM shots WHERE project_id=?", (pid,), 0) + 1
            code = f"S{n:02d}"
        sid = new_id("s")
        now = now_ms()
        self.db.insert("shots", {"id": sid, "project_id": pid, "episode_id": episode_id, "code": code[:40], "title": title[:120],
                                 "position": float(pos), "mode": mode, "prompt": prompt, "seconds": float(seconds),
                                 "spec_json": dumps(spec or {}), "source_path": source_path,
                                 "source_sha": hashlib.sha256(prompt.encode("utf-8")).hexdigest() if source_path else None,
                                 "created_at": now, "updated_at": now})
        if refs:
            self.set_refs(sid, refs)
        self._touch(pid)
        return self.shot(sid)

    def set_refs(self, sid: str, refs: list[dict]) -> None:
        with self.db.tx():
            self.db.x("DELETE FROM shot_refs WHERE shot_id=?", (sid,))
            counters: dict[str, int] = {}
            for r in refs:
                role = r.get("kind", "image")
                counters[role] = counters.get(role, 0) + 1
                self.db.insert("shot_refs", {"shot_id": sid, "role": role, "ord": counters[role], "asset_id": r["asset_id"]})

    def shot(self, sid: str) -> dict | None:
        s = self.db.one("SELECT * FROM shots WHERE id=?", (sid,))
        if not s:
            return None
        return self._shot_out(s)

    def _shot_out(self, s: dict) -> dict:
        s = dict(s)
        s["spec"] = loads(s.pop("spec_json", "{}"), {})
        refs = self.db.q("SELECT r.role, r.ord, r.asset_id FROM shot_refs r WHERE r.shot_id=? ORDER BY CASE r.role WHEN 'image' THEN 0 ELSE 1 END, r.ord", (s["id"],))
        s["refs"] = []
        for r in refs:
            a = self.ctx.assets.row(r["asset_id"]) if self.ctx.assets else None
            s["refs"].append({"asset_id": r["asset_id"], "kind": r["role"], "asset": a})
        takes = self.db.q("SELECT id, name, duration, rating, status, favorite, poster, mtime, finished_at, run_seconds, params_json "
                          "FROM videos WHERE shot_id=? AND trashed_at IS NULL ORDER BY COALESCE(finished_at, mtime) DESC", (s["id"],))
        s["takes"] = [{**{k: v for k, v in t.items() if k != "params_json"}, "seed": (loads(t["params_json"], {}) or {}).get("seed"),
                       "poster_url": f"/api/videos/{t['id']}/poster.jpg"} for t in takes]
        jobs = self.db.q("SELECT id, state FROM jobs WHERE shot_id=? AND state NOT IN ('succeeded','cancelled') ORDER BY created_at DESC", (s["id"],))
        active = [j for j in jobs if j["state"] in ("queued", "preparing", "submitting", "submitted", "running", "finalizing", "cancelling")]
        failed = [j for j in jobs if j["state"] in ("failed", "lost")]
        if s.get("picked_video_id"):
            status = "picked"
        elif any(j["state"] in ("preparing", "submitting", "submitted", "running", "finalizing") for j in active):
            status = "running"
        elif active:
            status = "queued"
        elif s["takes"]:
            status = "review"
        elif failed:
            status = "failed"
        else:
            status = "empty"
        s["status"] = status
        s["active_jobs"] = [j["id"] for j in active]
        if s.get("source_path"):
            try:
                cur = Path(s["source_path"]).read_text(encoding="utf-8").strip()
                s["source_changed"] = hashlib.sha256(cur.encode("utf-8")).hexdigest() != s.get("source_sha")
            except OSError:
                s["source_changed"] = None
        return s

    def update_shot(self, sid: str, fields: dict) -> dict | None:
        f: dict = {}
        for k in ("code", "title", "prompt", "notes", "mode"):
            if k in fields:
                f[k] = fields[k]
        if "seconds" in fields:
            f["seconds"] = float(fields["seconds"])
        if "spec" in fields:
            f["spec_json"] = dumps(fields["spec"] or {})
        if "episode_id" in fields:
            f["episode_id"] = fields["episode_id"]
        if "picked_video_id" in fields:
            f["picked_video_id"] = fields["picked_video_id"]
        if f:
            f["updated_at"] = now_ms()
            self.db.update("shots", "id", sid, f)
        if "refs" in fields and fields["refs"] is not None:
            self.set_refs(sid, fields["refs"])
        s = self.db.one("SELECT project_id FROM shots WHERE id=?", (sid,))
        if s:
            self._touch(s["project_id"])
        return self.shot(sid)

    def pick(self, sid: str, video_id: str | None) -> dict | None:
        self.db.x("UPDATE shots SET picked_video_id=?, updated_at=? WHERE id=?", (video_id, now_ms(), sid))
        if video_id:
            self.db.x("UPDATE videos SET status='adopted', shot_id=?, project_id=(SELECT project_id FROM shots WHERE id=?) WHERE id=?",
                      (sid, sid, video_id))
        return self.shot(sid)

    def delete_shot(self, sid: str) -> None:
        self.db.x("UPDATE videos SET shot_id=NULL WHERE shot_id=?", (sid,))
        self.db.x("DELETE FROM shots WHERE id=?", (sid,))

    def reorder_shots(self, ids: list[str], episode_id: str | None = None) -> None:
        with self.db.tx():
            for i, sid in enumerate(ids):
                if episode_id is not None:
                    self.db.x("UPDATE shots SET position=?, episode_id=?, updated_at=? WHERE id=?", (float(i + 1), episode_id or None, now_ms(), sid))
                else:
                    self.db.x("UPDATE shots SET position=?, updated_at=? WHERE id=?", (float(i + 1), now_ms(), sid))

    def board(self, pid: str) -> dict:
        p = self.get(pid)
        if not p:
            raise KeyError(pid)
        eps = self.db.q("SELECT * FROM episodes WHERE project_id=? ORDER BY position", (pid,))
        shots = [self._shot_out(s) for s in self.db.q("SELECT * FROM shots WHERE project_id=? ORDER BY position", (pid,))]
        by_ep: dict[str | None, list] = {}
        for s in shots:
            by_ep.setdefault(s.get("episode_id"), []).append(s)
        out_eps = [{**e, "shots": by_ep.get(e["id"], [])} for e in eps]
        loose = by_ep.get(None, [])
        stats = self.stats(pid)
        return {"project": p, "episodes": out_eps, "loose": loose, "stats": stats}

    def stats(self, pid: str) -> dict:
        js = self.db.q("SELECT state, started_at, finished_at, resources_json FROM jobs WHERE project_id=?", (pid,))
        ok = [j for j in js if j["state"] == "succeeded"]
        fail = [j for j in js if j["state"] in ("failed", "lost")]
        gpu = sum(((j["finished_at"] or 0) - (j["started_at"] or 0)) / 1000 for j in ok if j["started_at"] and j["finished_at"])
        wh = sum(((loads(j["resources_json"], {}) or {}).get("energy_wh") or 0) for j in ok)
        shots = self.db.one("SELECT COUNT(*) AS n, SUM(picked_video_id IS NOT NULL) AS picked FROM shots WHERE project_id=?", (pid,)) or {}
        vids = self.db.one("SELECT COUNT(*) AS n, SUM(status='adopted') AS adopted, SUM(status='rejected') AS rejected FROM videos WHERE project_id=? AND trashed_at IS NULL", (pid,)) or {}
        return {"jobs_ok": len(ok), "jobs_failed": len(fail), "gpu_s": round(gpu), "energy_wh": round(wh, 1),
                "avg_job_s": round(gpu / len(ok)) if ok else None, "success_rate": round(len(ok) / (len(ok) + len(fail)), 3) if (ok or fail) else None,
                "shots": shots.get("n") or 0, "picked": shots.get("picked") or 0, "videos": vids.get("n") or 0,
                "adopted": vids.get("adopted") or 0, "rejected": vids.get("rejected") or 0}

    def shot_spec(self, sid: str) -> dict:
        """The job spec for generating a take of this shot (project defaults < shot spec < shot fields)."""
        s = self.shot(sid)
        if not s:
            raise KeyError(sid)
        p = self.get(s["project_id"]) or {}
        d = dict(self.ctx.settings.get("defaults", default={}) or {})
        spec = {"mode": s["mode"], "prompt": s["prompt"], "seconds": s["seconds"], "aspect": d.get("aspect"),
                "megapixels": d.get("megapixels"), "steps": d.get("steps"),
                "attention": d.get("attention") if s["mode"] == "ref2va" else d.get("attention_t2v"),
                "scheduler": d.get("scheduler"), "sampler": d.get("sampler"), "turbo": False}
        spec.update({k: v for k, v in (p.get("defaults") or {}).items() if v is not None})
        spec.update({k: v for k, v in (s.get("spec") or {}).items() if v is not None})
        spec["refs"] = [{"asset_id": r["asset_id"], "kind": r["kind"]} for r in s["refs"]]
        spec["prompt"] = s["prompt"]
        spec["seconds"] = s["seconds"]
        spec["mode"] = s["mode"]
        return spec

    def _touch(self, pid: str) -> None:
        self.db.x("UPDATE projects SET updated_at=? WHERE id=?", (now_ms(), pid))
