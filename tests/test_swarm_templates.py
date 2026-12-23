from __future__ import annotations

import json
import sys
import tempfile
import tomllib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ga_harness import plugin_market
from ga_harness.plugins.swarm import templates as st


class SwarmTemplatesTest(unittest.TestCase):
    def test_build_sanitize_save_load_delete(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            old_dir = base / "old_ws" / ".swarm" / "sid-1"
            (old_dir / "roles").mkdir(parents=True)
            (old_dir / "inbox").mkdir(parents=True)
            (old_dir / "RULES.md").write_text(f"# Rules\nTeam dir: {old_dir}\n", encoding="utf-8")
            (old_dir / "roles" / "editor.md").write_text(
                f"# editor (剪辑师)\n\nDeliver to {old_dir}\\review\\\n",
                encoding="utf-8",
            )
            team = {
                "id": "sid-1",
                "members": {
                    "editor": {
                        "name": "editor",
                        "role": "剪辑师",
                        "summary": "剪辑成片",
                        "model": "doubao-seed-2.2-turbo",
                        "effort": "high",
                        "removed": False,
                        "sop_file": str(old_dir / "roles" / "editor.md"),
                        "slot": {"session": "secret-child-sid", "status": "running", "runs": 44},
                    },
                    "removed-one": {"name": "removed-one", "role": "旧员工", "removed": True},
                },
                "threads": {
                    "main": {"id": "main", "title": "默认事项"},
                    "approved-cut": {
                        "id": "approved-cut",
                        "title": "过审方案精剪",
                        "status": "blocked",
                        "note": f"看 {old_dir}/inbox",
                        "checklist": [{"id": "c1", "text": "交付审片", "done": True}],
                    },
                },
                "schedules": [{"title": "晚间巡检", "prompt": "检查进度", "interval_seconds": 3600}],
                "messages": [{"id": 1, "text": "不应导出的历史消息"}],
            }
            ref_script = old_dir / "mon.py"
            ref_script.write_text(f"TARGET = r'{old_dir}\\inbox'\ndef check(): return None\n", encoding="utf-8")
            tpl = st.build_template(
                team,
                name="五哈混剪六人团队",
                description="测试模板",
                team_dir=old_dir,
                read_member_sop=lambda m: Path(m["sop_file"]).read_text(encoding="utf-8"),
                boss_model="acp:agy:gemini-helium",
                boss_effort="high",
                reflection_items=[{
                    "title": "复盘监听",
                    "target": "boss",
                    "thread": "main",
                    "instruction": f"检查 {old_dir}\\inbox",
                    "path": str(ref_script),
                    "args": [str(old_dir / "inbox"), str(old_dir / "review")],
                    "timeout": 20,
                    "expires": None,
                }],
            )
            serialized = json.dumps(tpl, ensure_ascii=False)
            self.assertNotIn(str(old_dir), serialized)
            self.assertNotIn("secret-child-sid", serialized)
            self.assertNotIn("不应导出的历史消息", serialized)
            self.assertNotIn("removed-one", serialized)
            self.assertIn(st.TEAM_DIR_TOKEN, tpl["rules"])
            self.assertIn(st.TEAM_DIR_TOKEN, tpl["members"][0]["sop"])
            self.assertNotIn("# editor (剪辑师)", tpl["members"][0]["sop"])
            self.assertFalse(tpl["threads"][0]["checklist"][0]["done"])
            self.assertEqual(len(tpl["reflections"]), 1)

            store_dir = base / "templates"
            saved_path = st.save_template(tpl, base=store_dir)
            self.assertTrue(saved_path.is_file())
            listed = st.list_templates(base=store_dir)
            self.assertEqual(len(listed), 1)
            self.assertEqual(listed[0]["name"], "五哈混剪六人团队")
            loaded = st.load_template(tpl["id"], base=store_dir)
            self.assertEqual(loaded["members"][0]["model"], "doubao-seed-2.2-turbo")

            new_dir = base / "new_ws" / ".swarm" / "sid-2"
            new_dir.mkdir(parents=True)
            expanded = st.expand_for_team(loaded, new_dir)
            self.assertIn(str(new_dir), expanded["rules"])
            self.assertNotIn(st.TEAM_DIR_TOKEN, expanded["reflections"][0]["code"])
            st.ensure_referenced_dirs(expanded, new_dir)
            self.assertTrue((new_dir / "inbox").is_dir())
            self.assertTrue((new_dir / "review").is_dir())

            st.delete_template(tpl["id"], base=store_dir)
            self.assertEqual(st.list_templates(base=store_dir), [])

    def test_validation_and_url_guard(self):
        with self.assertRaises(ValueError):
            st.parse_import({"url": "http://example.com/tpl.json"})
        with self.assertRaises(ValueError):
            st.parse_import({"url": "https://127.0.0.1/tpl.json"})
        with self.assertRaises(ValueError):
            st.parse_import({"json_text": json.dumps({"format": "wrong", "version": 1})})
        with self.assertRaises(ValueError):
            st.validate_template({
                "format": st.FORMAT,
                "version": 1,
                "name": "bad",
                "members": [{"name": "boss", "role": "x"}],
            })
        with self.assertRaises(ValueError):
            st.validate_template({
                "format": st.FORMAT,
                "version": 1,
                "name": "dup",
                "members": [{"name": "a", "role": "x"}, {"name": "A", "role": "y"}],
            })

    def test_export_market_plugin_bundle(self):
        with tempfile.TemporaryDirectory() as tmp:
            tpl = st.validate_template({
                "format": st.FORMAT,
                "version": 1,
                "id": "demo-team",
                "name": "Demo Team",
                "description": "Reusable team",
                "members": [{"name": "writer", "role": "Writer", "model": "magpie-wbds", "effort": "high", "sop": "Write."}],
            })
            out_dir = st.export_market_plugin(tpl, out_root=Path(tmp))
            self.assertTrue((out_dir / "plugin.toml").is_file())
            self.assertTrue((out_dir / "main.py").is_file())
            self.assertTrue((out_dir / "team-template.json").is_file())
            self.assertTrue((out_dir / "README.md").is_file())
            toml_text = (out_dir / "plugin.toml").read_text(encoding="utf-8")
            parsed = tomllib.loads(toml_text)
            self.assertEqual(parsed["name"], "swarm-tpl-demo-team")
            meta = plugin_market._parse_manifest(toml_text)
            self.assertEqual(meta["plugin_name"], "swarm-tpl-demo-team")
            self.assertEqual(meta["category"], "extension")


if __name__ == "__main__":
    unittest.main()
