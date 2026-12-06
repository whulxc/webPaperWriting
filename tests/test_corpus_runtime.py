"""The ordinary Python entry must reach the selected native engine safely."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from paper_studio.references import corpus_retrieve, corpus_runtime as runtime


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()

    def scripts(self):
        target = self.root / "trusted engine"
        target.mkdir()
        (target / "paperqa_native.py").write_text("PINNED_VERSION = '2026.8.12'\n")
        return target

    def test_settings_use_only_explicit_config_and_preserve_command_overrides(self):
        config = self.root / "runtime.json"
        config.write_text(json.dumps({"schema": runtime.CONFIG_SCHEMA, "engine_scripts": "/configured/scripts",
                                      "python": "/configured/python"}))
        with patch.dict(os.environ, {"PAPERQA_ENGINE_SCRIPTS": "/environment/scripts"}, clear=True):
            settings = runtime._settings("/explicit/scripts", config=config)
        self.assertEqual(settings["engine_scripts"], "/explicit/scripts")
        self.assertEqual(settings["python"], "/configured/python")
        config.write_text(json.dumps({"schema": runtime.CONFIG_SCHEMA, "private_key": "hidden"}))
        with self.assertRaises(runtime.EngineError) as caught:
            runtime._settings(config=config)
        self.assertEqual(caught.exception.code, "RUNTIME_CONFIG_INVALID")
        self.assertNotIn("hidden", str(caught.exception))

    def test_home_install_discovery_matches_adapter_version(self):
        scripts = self.scripts()
        with patch.object(runtime, "_scripts", return_value=scripts), patch.object(runtime, "_run") as process:
            process.return_value = (0, {"ready": True, "version": "2026.8.12"})
            result = runtime._local_status({"python": sys.executable})
        self.assertTrue(result["ready"])
        self.assertEqual(result["python"], sys.executable)
        self.assertEqual(result["engine_sha256"], runtime.digest((scripts / "paperqa_native.py").read_bytes()))
        self.assertIn("-I", process.call_args.args[0])
        self.assertEqual(result["answer_model_requests"], 0)

    def test_probe_mismatch_reports_action_without_provider_payload(self):
        scripts = self.scripts()
        with patch.object(runtime, "_scripts", return_value=scripts), patch.object(runtime, "_run") as process:
            process.return_value = (1, {"ready": False, "code": "PAPERQA_VERSION_MISMATCH"})
            with self.assertRaises(runtime.EngineError) as caught:
                runtime._local_status({"python": sys.executable})
        self.assertEqual(caught.exception.code, "PAPERQA_VERSION_MISMATCH")
        self.assertTrue(caught.exception.next_action)

    def test_windows_and_unc_paths_preserve_non_ascii_and_reject_other_host(self):
        self.assertEqual(runtime.windows_to_wsl(r"R:\research\项目 文献\a.pdf"),
                         "/mnt/r/research/项目 文献/a.pdf")
        self.assertEqual(runtime.windows_to_wsl(r"\\wsl.localhost\Ubuntu\home\user\a.pdf", "Ubuntu"),
                         "/home/user/a.pdf")
        self.assertEqual(runtime.windows_to_wsl("/home/user/a.pdf"), "/home/user/a.pdf")
        for path in (r"R:\research\..\secrets", r"\\server\share\a.pdf",
                     r"\\wsl.localhost\Other\home\user\a.pdf"):
            with self.assertRaises(runtime.EngineError):
                runtime.windows_to_wsl(path, "Ubuntu")

    def test_worker_command_preserves_question_and_does_not_use_shell(self):
        with patch.object(subprocess, "run") as process:
            process.return_value = subprocess.CompletedProcess([], 0, '{"ready":true}', "")
            code, result = runtime._run(["/python path", "-c", "code", "a'b $(private)"])
        args, kwargs = process.call_args
        self.assertEqual(args[0][-1], "a'b $(private)")
        self.assertFalse(kwargs.get("shell", False))
        self.assertEqual(code, 0)
        self.assertTrue(result["ready"])

    def test_query_parser_can_run_without_manual_python_or_scripts(self):
        parser = argparse.ArgumentParser()
        corpus_retrieve.add_query_args(parser)
        args = parser.parse_args(["--bundle", "/project/r01", "--question", "Which method?",
                                  "--cache", "/project/private", "--output", "/project/chat/evidence.json"])
        self.assertIsNone(args.engine_scripts)
        self.assertIsNone(args.engine_python)

    def test_bundled_adapter_is_available_without_user_skills(self):
        module = self.root / "package/references/corpus_runtime.py"
        folder = module.parent / "engines"
        folder.mkdir(parents=True)
        (folder / "paperqa_native.py").write_text("PINNED_VERSION = '2026.8.12'\n")
        with patch.dict(os.environ, {}, clear=True), patch.object(Path, "home", return_value=self.root), \
                patch.object(runtime, "__file__", str(module)):
            self.assertEqual(runtime.discover_scripts(), folder)

    def test_installed_skill_link_resolves_to_its_canonical_adapter(self):
        target = self.scripts()
        linked = self.root / ".agents/skills/literature-research/scripts"
        linked.parent.mkdir(parents=True)
        try:
            linked.symlink_to(target, target_is_directory=True)
        except OSError:
            self.skipTest("This host cannot create a test directory link")
        with patch.dict(os.environ, {}, clear=True), patch.object(Path, "home", return_value=self.root):
            self.assertEqual(runtime.discover_scripts(), target)

    def test_metadata_only_works_without_installed_engine(self):
        bundle = self.root / "bundle"
        (bundle / "chat").mkdir(parents=True)
        (bundle / "local").mkdir()
        index = {"project_id": "example", "project_revision": "r01",
                 "papers": [{"paper_id": "P1", "citation": "Selected candidate", "status": "metadata_only"}]}
        index["corpus_sha256"] = corpus_retrieve.corpus_digest(index)
        (bundle / "chat/reading-index.json").write_text(json.dumps(index))
        (bundle / "local/selected-fulltexts.json").write_text("[]")
        with patch.object(runtime, "resolve_runtime", side_effect=AssertionError("Engine not needed")):
            result = runtime.query(bundle, "Need full text?", cache_dir=self.root / "cache",
                                   output=self.root / "public/evidence.json")
        self.assertEqual(result["status"], "fulltext_required")
        self.assertEqual(result["answer_model_requests"], 0)


if __name__ == "__main__":
    unittest.main()
