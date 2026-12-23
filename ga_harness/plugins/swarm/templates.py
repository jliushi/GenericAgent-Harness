"""Portable swarm team templates: save, reuse, export/import JSON, and package for the plugin market."""
from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from pathlib import Path

from ga_harness import paths

FORMAT = "gah-swarm-template"
VERSION = 1
TEAM_DIR_TOKEN = "{{TEAM_DIR}}"
MAX_JSON_BYTES = 512 << 10
MAX_MEMBERS = 30
MAX_THREADS = 50
MAX_SCHEDULES = 20
MAX_REFLECTIONS = 4
MAX_CODE = 40000
MAX_TEXT = 20000
MAX_CHECKLIST = 30
RESERVED_NAMES = {"boss", "coordinator", "all", "user", "system", "here", "everyone"}
FORBIDDEN_NAME = re.compile(r'[\s/\\:*?"<>|@]')
VALID_STATUSES = ("todo", "in_progress", "blocked", "done")
FETCH_TIMEOUT = 10


def templates_dir() -> Path:
    return paths.home() / "swarm-templates"


def export_root_dir() -> Path:
    return paths.home() / "swarm-templates-export"


def safe_id(raw: str) -> str:
    """Return a filesystem-safe template id that stays unique for non-ASCII names."""
    text = str(raw or "").strip()
    ascii_part = re.sub(r"[^a-zA-Z0-9_-]+", "-", text).strip("-_").lower()
    if ascii_part and ascii_part == text.lower() and len(ascii_part) <= 48:
        return ascii_part
    digest = hashlib.sha1(text.encode("utf-8")).hexdigest()[:8]
    prefix = ascii_part[:32].strip("-_")
    return f"{prefix}-{digest}" if prefix else f"team-{digest}"


def _now_iso() -> str:
    return datetime.now().astimezone().isoformat(timespec="seconds")


def _atomic_write_json(target: Path, data: dict) -> None:
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix=".tpl-", suffix=".json", dir=str(target.parent))
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            fh.write(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
        os.replace(tmp, target)
        tmp = None
    finally:
        if tmp is not None:
            Path(tmp).unlink(missing_ok=True)


def _strip_role_header(text: str, name: str, role: str) -> str:
    """Drop the auto-generated '# name (role)' title line that swarm_hire prepends."""
    body = (text or "").strip()
    prefix = f"# {name} ({role})"
    if body.startswith(prefix):
        body = body[len(prefix):].lstrip("\r\n")
    return body.strip()


def _replace_dir_token(text: str, old_dir: str, new_token: str) -> str:
    if not text or not old_dir:
        return text
    raw_dir = old_dir.rstrip("\\/")
    variants = []
    for cand in (raw_dir, raw_dir.replace("\\", "/"), raw_dir.replace("/", "\\")):
        if cand and cand not in variants:
            variants.append(cand)
    out = text
    for v in variants:
        out = out.replace(v, new_token)
    return out


def _expand_dir_token(text: str, team_dir: str) -> str:
    if not text or TEAM_DIR_TOKEN not in text:
        return text
    return text.replace(TEAM_DIR_TOKEN, str(team_dir).rstrip("\\/"))


def _read_text(path: Path, limit: int = MAX_TEXT) -> str:
    try:
        return path.read_text(encoding="utf-8")[:limit]
    except OSError:
        return ""


def _read_reflection_code(item: dict) -> str:
    code = item.get("code")
    if isinstance(code, str) and code.strip():
        return code[:MAX_CODE]
    raw_path = item.get("path")
    if isinstance(raw_path, str) and raw_path.strip():
        p = Path(raw_path)
        if p.is_file():
            try:
                return p.read_text(encoding="utf-8")[:MAX_CODE]
            except OSError:
                return ""
    return ""


def build_template(
    team: dict,
    *,
    name: str,
    description: str = "",
    team_dir: Path,
    read_member_sop,
    boss_model: str | None = None,
    boss_effort: str | None = None,
    reflection_items: list[dict] | None = None,
    template_id: str | None = None,
    include_threads: bool = True,
    include_schedules: bool = True,
    include_reflections: bool = True,
) -> dict:
    clean_name = str(name or "").strip()[:80]
    if not clean_name:
        raise ValueError("template name is required")
    clean_desc = str(description or "").strip()[:400]
    tid = safe_id(template_id or clean_name)
    dir_str = str(team_dir)

    rules_raw = _read_text(team_dir / "RULES.md", limit=MAX_TEXT).strip()
    rules = _replace_dir_token(rules_raw, dir_str, TEAM_DIR_TOKEN)

    members_out = []
    for m in (team.get("members") or {}).values():
        if not isinstance(m, dict) or m.get("removed"):
            continue
        mname = str(m.get("name") or "").strip()
        mrole = str(m.get("role") or "").strip()
        if not mname or not mrole:
            continue
        sop_raw = str(read_member_sop(m) or "")
        sop_clean = _strip_role_header(sop_raw, mname, mrole)
        sop_clean = _replace_dir_token(sop_clean, dir_str, TEAM_DIR_TOKEN)
        members_out.append({
            "name": mname,
            "role": mrole,
            "summary": str(m.get("summary") or mrole).strip()[:300],
            "model": str(m.get("model") or "").strip() or None,
            "effort": str(m.get("effort") or "").strip() or None,
            "sop": sop_clean[:MAX_TEXT],
        })

    threads_out = []
    if include_threads:
        for t in (team.get("threads") or {}).values():
            if not isinstance(t, dict):
                continue
            thread_id = str(t.get("id") or "").strip()
            if not thread_id or thread_id == "main":
                continue
            checklist = []
            for it in (t.get("checklist") or [])[:MAX_CHECKLIST]:
                if isinstance(it, dict) and str(it.get("text") or "").strip():
                    checklist.append({"text": str(it["text"]).strip()[:160], "done": False})
                elif isinstance(it, str) and it.strip():
                    checklist.append({"text": it.strip()[:160], "done": False})
            st = str(t.get("status") or "todo").strip().lower()
            if st not in VALID_STATUSES:
                st = "todo"
            threads_out.append({
                "id": thread_id[:64],
                "title": str(t.get("title") or thread_id).strip()[:80],
                "status": st,
                "note": _replace_dir_token(str(t.get("note") or "").strip()[:500], dir_str, TEAM_DIR_TOKEN),
                "checklist": checklist,
            })

    schedules_out = []
    if include_schedules:
        for s in (team.get("schedules") or [])[:MAX_SCHEDULES]:
            if not isinstance(s, dict):
                continue
            title = str(s.get("title") or "").strip()[:120]
            prompt = _replace_dir_token(str(s.get("prompt") or "").strip()[:4000], dir_str, TEAM_DIR_TOKEN)
            try:
                secs = max(10, int(s.get("interval_seconds") or 3600))
            except (TypeError, ValueError):
                secs = 3600
            if title and prompt:
                schedules_out.append({
                    "title": title,
                    "prompt": prompt,
                    "interval_seconds": secs,
                })

    reflections_out = []
    if include_reflections and reflection_items:
        for r in reflection_items[:MAX_REFLECTIONS]:
            if not isinstance(r, dict):
                continue
            code = _read_reflection_code(r)
            if not code.strip():
                continue
            args = []
            for a in (r.get("args") or [])[:64]:
                if isinstance(a, str):
                    args.append(_replace_dir_token(a, dir_str, TEAM_DIR_TOKEN)[:2000])
            try:
                timeout = float(r.get("timeout") or 30)
                timeout = max(1.0, min(300.0, timeout))
            except (TypeError, ValueError):
                timeout = 30.0
            lifetime = 0 if r.get("expires") in (None, 0) else 86400
            reflections_out.append({
                "title": str(r.get("title") or "Monitor").strip()[:120],
                "to": str(r.get("target") or "boss").strip()[:32] or "boss",
                "thread": str(r.get("thread") or "main").strip()[:64] or "main",
                "instruction": _replace_dir_token(str(r.get("instruction") or "").strip()[:4000], dir_str, TEAM_DIR_TOKEN),
                "code": _replace_dir_token(code, dir_str, TEAM_DIR_TOKEN),
                "args": args,
                "timeout": timeout,
                "lifetime": lifetime,
            })

    tpl = {
        "format": FORMAT,
        "version": VERSION,
        "id": tid,
        "name": clean_name,
        "description": clean_desc,
        "exported_at": _now_iso(),
        "boss": {
            "model": str(boss_model or "").strip() or None,
            "effort": str(boss_effort or "").strip() or None,
        },
        "rules": rules,
        "members": members_out,
        "threads": threads_out,
        "schedules": schedules_out,
        "reflections": reflections_out,
    }
    return validate_template(tpl)


def validate_template(raw: object) -> dict:
    if not isinstance(raw, dict):
        raise ValueError("template must be a JSON object")
    if raw.get("format") != FORMAT:
        raise ValueError(f"unsupported template format (expected {FORMAT!r})")
    if raw.get("version") != VERSION:
        raise ValueError(f"unsupported template version (expected {VERSION})")
    name = str(raw.get("name") or "").strip()[:80]
    if not name:
        raise ValueError("template name is required")
    tid = safe_id(raw.get("id") or name)
    description = str(raw.get("description") or "").strip()[:400]
    rules = str(raw.get("rules") or "")[:MAX_TEXT]

    boss_raw = raw.get("boss") if isinstance(raw.get("boss"), dict) else {}
    boss = {
        "model": str(boss_raw.get("model") or "").strip()[:260] or None,
        "effort": str(boss_raw.get("effort") or "").strip().lower()[:16] or None,
    }

    members_raw = raw.get("members")
    if not isinstance(members_raw, list) or not members_raw:
        raise ValueError("template must contain at least one employee")
    if len(members_raw) > MAX_MEMBERS:
        raise ValueError(f"template has too many employees (max {MAX_MEMBERS})")
    members = []
    seen = set()
    for m in members_raw:
        if not isinstance(m, dict):
            raise ValueError("each employee entry must be an object")
        mname = str(m.get("name") or "").strip()
        if not mname or len(mname) > 32 or mname.lower() in RESERVED_NAMES or FORBIDDEN_NAME.search(mname):
            raise ValueError(f"invalid employee name {mname!r}")
        if mname.lower() in seen:
            raise ValueError(f"duplicate employee name {mname!r}")
        seen.add(mname.lower())
        role = str(m.get("role") or mname).strip()[:120]
        summary = str(m.get("summary") or role).strip()[:300]
        model = str(m.get("model") or "").strip()[:260] or None
        effort = str(m.get("effort") or "").strip().lower()[:16] or None
        sop = str(m.get("sop") or role).strip()[:MAX_TEXT]
        members.append({
            "name": mname,
            "role": role,
            "summary": summary,
            "model": model,
            "effort": effort,
            "sop": sop,
        })

    threads = []
    threads_raw = raw.get("threads") or []
    if not isinstance(threads_raw, list):
        raise ValueError("threads must be a list")
    seen_threads = set()
    for t in threads_raw[:MAX_THREADS]:
        if not isinstance(t, dict):
            continue
        thread_id = str(t.get("id") or "").strip()[:64]
        if not thread_id or thread_id == "main" or re.search(r"[\r\n\t]", thread_id) or thread_id in seen_threads:
            continue
        seen_threads.add(thread_id)
        st = str(t.get("status") or "todo").strip().lower()
        if st not in VALID_STATUSES:
            st = "todo"
        cl = []
        for it in (t.get("checklist") or [])[:MAX_CHECKLIST]:
            if isinstance(it, dict) and str(it.get("text") or "").strip():
                cl.append({"text": str(it["text"]).strip()[:160], "done": False})
            elif isinstance(it, str) and it.strip():
                cl.append({"text": it.strip()[:160], "done": False})
        threads.append({
            "id": thread_id,
            "title": str(t.get("title") or thread_id).strip()[:80],
            "status": st,
            "note": str(t.get("note") or "").strip()[:500],
            "checklist": cl,
        })

    schedules = []
    sched_raw = raw.get("schedules") or []
    if not isinstance(sched_raw, list):
        raise ValueError("schedules must be a list")
    for s in sched_raw[:MAX_SCHEDULES]:
        if not isinstance(s, dict):
            continue
        title = str(s.get("title") or "").strip()[:120]
        prompt = str(s.get("prompt") or "").strip()[:4000]
        if not title or not prompt:
            continue
        try:
            secs = max(10, int(s.get("interval_seconds") or 3600))
        except (TypeError, ValueError):
            secs = 3600
        schedules.append({"title": title, "prompt": prompt, "interval_seconds": secs})

    reflections = []
    ref_raw = raw.get("reflections") or []
    if not isinstance(ref_raw, list):
        raise ValueError("reflections must be a list")
    for r in ref_raw[:MAX_REFLECTIONS]:
        if not isinstance(r, dict):
            continue
        code = str(r.get("code") or "")
        if not code.strip() or len(code) > MAX_CODE:
            continue
        title = str(r.get("title") or "Monitor").strip()[:120]
        to = str(r.get("to") or "boss").strip()[:32] or "boss"
        thread = str(r.get("thread") or "main").strip()[:64] or "main"
        instruction = str(r.get("instruction") or "").strip()[:4000]
        args = [str(a)[:2000] for a in (r.get("args") or [])[:64] if isinstance(a, str)]
        try:
            timeout = max(1.0, min(300.0, float(r.get("timeout") or 30)))
        except (TypeError, ValueError):
            timeout = 30.0
        lifetime = 0 if r.get("lifetime") in (0, None, "forever", "permanent") else 86400
        reflections.append({
            "title": title,
            "to": to,
            "thread": thread,
            "instruction": instruction,
            "code": code,
            "args": args,
            "timeout": timeout,
            "lifetime": lifetime,
        })

    return {
        "format": FORMAT,
        "version": VERSION,
        "id": tid,
        "name": name,
        "description": description,
        "exported_at": str(raw.get("exported_at") or _now_iso()),
        "boss": boss,
        "rules": rules,
        "members": members,
        "threads": threads,
        "schedules": schedules,
        "reflections": reflections,
    }


def summary_of(tpl: dict, *, source_file: str = "") -> dict:
    return {
        "id": tpl["id"],
        "name": tpl["name"],
        "description": tpl.get("description") or "",
        "exported_at": tpl.get("exported_at") or "",
        "boss": tpl.get("boss") or {},
        "member_count": len(tpl.get("members") or []),
        "members": [
            {"name": m["name"], "role": m["role"], "model": m.get("model"), "effort": m.get("effort")}
            for m in tpl.get("members") or []
        ],
        "thread_count": len(tpl.get("threads") or []),
        "schedule_count": len(tpl.get("schedules") or []),
        "reflection_count": len(tpl.get("reflections") or []),
        "has_rules": bool((tpl.get("rules") or "").strip()),
        "file": source_file,
    }


def save_template(tpl: dict, *, base: Path | None = None) -> Path:
    clean = validate_template(tpl)
    root = base or templates_dir()
    target = root / f"{clean['id']}.json"
    _atomic_write_json(target, clean)
    return target


def list_templates(*, base: Path | None = None) -> list[dict]:
    root = base or templates_dir()
    if not root.is_dir():
        return []
    items = []
    for path in sorted(root.glob("*.json")):
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
            clean = validate_template(raw)
        except Exception:
            continue
        items.append(summary_of(clean, source_file=str(path)))
    items.sort(key=lambda x: x.get("exported_at") or "", reverse=True)
    return items


def load_template(template_id: str, *, base: Path | None = None) -> dict:
    tid = safe_id(template_id)
    root = base or templates_dir()
    target = root / f"{tid}.json"
    if not target.is_file():
        # Fallback: scan by validated id in case filename differs
        if root.is_dir():
            for path in root.glob("*.json"):
                try:
                    raw = json.loads(path.read_text(encoding="utf-8"))
                    if raw.get("id") == template_id or safe_id(raw.get("id") or "") == tid:
                        return validate_template(raw)
                except Exception:
                    continue
        raise ValueError(f"unknown template {template_id!r}")
    return validate_template(json.loads(target.read_text(encoding="utf-8")))


def delete_template(template_id: str, *, base: Path | None = None) -> bool:
    tid = safe_id(template_id)
    root = base or templates_dir()
    target = root / f"{tid}.json"
    if target.is_file():
        target.unlink()
        return True
    raise ValueError(f"unknown template {template_id!r}")


def _fetch_https_json(url: str) -> dict:
    parsed = urllib.parse.urlparse(url.strip())
    if parsed.scheme != "https" or not parsed.netloc or parsed.username or parsed.password:
        raise ValueError("only plain https:// URLs are allowed")
    host = (parsed.hostname or "").lower()
    if host in ("localhost", "127.0.0.1", "::1") or host.startswith("127."):
        raise ValueError("localhost URLs are not allowed for remote import")
    candidates = [url.strip()]
    if host == "github.com":
        parts = [p for p in parsed.path.strip("/").split("/") if p]
        if len(parts) == 2:
            owner, repo = parts[0], parts[1].removesuffix(".git")
            candidates = [
                f"https://raw.githubusercontent.com/{owner}/{repo}/main/team-template.json",
                f"https://raw.githubusercontent.com/{owner}/{repo}/master/team-template.json",
            ]
        elif len(parts) >= 4 and parts[2] == "blob":
            owner, repo, branch = parts[0], parts[1], parts[3]
            rel = "/".join(parts[4:])
            candidates = [f"https://raw.githubusercontent.com/{owner}/{repo}/{branch}/{rel}"]
    last_err = None
    for cand in candidates:
        req = urllib.request.Request(cand, headers={"User-Agent": "ga-harness-swarm-template"})
        try:
            with urllib.request.urlopen(req, timeout=FETCH_TIMEOUT) as r:
                raw = r.read(MAX_JSON_BYTES + 1)
                if len(raw) > MAX_JSON_BYTES:
                    raise ValueError("remote template is too large (max 512 KB)")
                data = json.loads(raw.decode("utf-8"))
                return validate_template(data)
        except urllib.error.HTTPError as e:
            last_err = f"HTTP {e.code} ({cand})"
        except ValueError:
            raise
        except Exception as e:
            last_err = str(e)
    raise ValueError(f"could not fetch template: {last_err or 'unknown error'}")


def parse_import(body: dict) -> dict:
    if isinstance(body.get("template"), dict):
        raw = json.dumps(body["template"], ensure_ascii=False).encode("utf-8")
        if len(raw) > MAX_JSON_BYTES:
            raise ValueError("template is too large (max 512 KB)")
        return validate_template(body["template"])
    if isinstance(body.get("json_text"), str) and body["json_text"].strip():
        text = body["json_text"].strip()
        if len(text.encode("utf-8")) > MAX_JSON_BYTES:
            raise ValueError("template JSON is too large (max 512 KB)")
        try:
            data = json.loads(text)
        except ValueError as e:
            raise ValueError(f"invalid JSON: {e}") from None
        return validate_template(data)
    if isinstance(body.get("url"), str) and body["url"].strip():
        return _fetch_https_json(body["url"])
    raise ValueError("provide template JSON or an https:// URL")


def expand_for_team(tpl: dict, team_dir: Path) -> dict:
    """Return a copy of a validated template with {{TEAM_DIR}} expanded for a live session."""
    d = str(team_dir)
    out = json.loads(json.dumps(tpl, ensure_ascii=False))
    out["rules"] = _expand_dir_token(out.get("rules") or "", d)
    for m in out.get("members") or []:
        m["sop"] = _expand_dir_token(m.get("sop") or "", d)
    for t in out.get("threads") or []:
        t["note"] = _expand_dir_token(t.get("note") or "", d)
    for s in out.get("schedules") or []:
        s["prompt"] = _expand_dir_token(s.get("prompt") or "", d)
    for r in out.get("reflections") or []:
        r["instruction"] = _expand_dir_token(r.get("instruction") or "", d)
        r["code"] = _expand_dir_token(r.get("code") or "", d)
        r["args"] = [_expand_dir_token(a, d) for a in r.get("args") or []]
    return out


def ensure_referenced_dirs(expanded_tpl: dict, team_dir: Path) -> None:
    """Create subdirectories inside team_dir that expanded reflection args point to."""
    root = team_dir.resolve()
    for r in expanded_tpl.get("reflections") or []:
        for a in r.get("args") or []:
            try:
                p = Path(a)
                if p.is_absolute() and not p.suffix:
                    resolved = p.resolve()
                    if root in resolved.parents or resolved == root:
                        resolved.mkdir(parents=True, exist_ok=True)
            except OSError:
                continue


def export_market_plugin(tpl: dict, *, out_root: Path | None = None) -> Path:
    """Generate a ready-to-push GitHub repo folder compatible with GAH's plugin market."""
    clean = validate_template(tpl)
    plugin_name = f"swarm-tpl-{clean['id']}"[:60].strip("-")
    root = (out_root or export_root_dir()) / plugin_name
    root.mkdir(parents=True, exist_ok=True)

    _atomic_write_json(root / "team-template.json", clean)

    desc_zh = f"GAH 蜂群团队模板：{clean['name']}" + (f" — {clean['description']}" if clean.get("description") else "")
    desc_en = f"GAH swarm team template: {clean['name']}"
    plugin_toml = (
        f'name = "{plugin_name}"\n'
        'version = "1.0.0"\n'
        'category = "extension"\n'
        'entry = "main:apply"\n'
        f'description = {json.dumps(desc_en, ensure_ascii=False)}\n'
        f'description_zh = {json.dumps(desc_zh, ensure_ascii=False)}\n'
    )
    (root / "plugin.toml").write_text(plugin_toml, encoding="utf-8")

    main_py = '''"""Install this bundled swarm team template into $GAH_HOME/swarm-templates."""
from __future__ import annotations

import json
import os
import shutil
from pathlib import Path

HERE = Path(__file__).resolve().parent


def apply(ctx, config=None):
    src = HERE / "team-template.json"
    if not src.is_file():
        return
    try:
        meta = json.loads(src.read_text(encoding="utf-8"))
        tid = str(meta.get("id") or HERE.name)
    except Exception:
        tid = HERE.name
    home = Path(os.environ.get("GAH_HOME") or Path.home() / ".ga-harness").expanduser()
    dst_dir = home / "swarm-templates"
    dst_dir.mkdir(parents=True, exist_ok=True)
    dst = dst_dir / f"{tid}.json"
    if not dst.is_file():
        shutil.copy2(src, dst)
'''
    (root / "main.py").write_text(main_py, encoding="utf-8")

    member_lines = "\n".join(
        f"- `{m['name']}`（{m['role']}）" + (f" — `{m['model']}`" if m.get("model") else "")
        for m in clean.get("members") or []
    )
    readme = (
        f"# {clean['name']}\n\n"
        f"{clean.get('description') or 'GAH 蜂群团队模板。'}\n\n"
        f"## 成员（{len(clean['members'])} 名）\n\n{member_lines}\n\n"
        f"## 如何使用\n\n"
        f"1. **通过插件市场安装**：将本目录推送到公开 GitHub 仓库并添加 topic `ga-harness-plugin`，"
        f"即可在 GAH「设置 → 插件市场」一键安装；启用该插件后重启 GAH，模板会自动加入「团队模板」列表。\n"
        f"2. **直接导入**：也可在 GAH「团队动态 → 团队模板 → 导入分享」中粘贴 `team-template.json` 内容或填入 GitHub 仓库地址直接导入。\n"
    )
    (root / "README.md").write_text(readme, encoding="utf-8")
    return root
