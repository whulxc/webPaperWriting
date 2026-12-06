"""Installer retries keep unrelated environments and source materials intact."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from paper_studio.bootstrap.workspace import digest
from paper_studio.references import corpus_setup as setup, corpus_runtime as runtime


class SetupTests(unittest.TestCase):
    def setUp(self):
        temporary = TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name).resolve()
        self.environment = self.root / "environment"
        self.tokens = self.root / "tokens"
        self.config = self.root / "settings/runtime.json"
        self.wheels = self.root / "wheels"
        self.wheels.mkdir()
        self.spec = {"version": "2026.8.12", "scripts": self.root / "scripts",
                     "lock": self.root / "requirements.txt", "lock_sha256": "a" * 64,
                     "tokenizer_name": "tokenizer-file", "tokenizer_sha256": digest(b"public tokenizer"),
                     "tokenizer_url": "https://example.com/public-tokenizer",
                     "tokenizer_dir": self.tokens}

    def test_already_ready_has_no_installation_side_effect(self):
        with patch.object(runtime, "status", return_value={"ready": True}), \
                patch.object(setup, "installation_spec", side_effect=AssertionError("Install not needed")):
            result = setup.setup()
        self.assertEqual(result["status"], "already_ready")
        self.assertFalse(self.environment.exists())

    def test_offline_install_requires_wheelhouse_before_creating_environment(self):
        with patch.object(setup, "installation_spec", return_value=self.spec), \
                patch.object(runtime, "_run", return_value=(0, {"version": [3, 12]})):
            with self.assertRaises(setup.SetupError) as error:
                setup.setup(environment=self.environment, tokenizer_dir=self.tokens,
                            runtime_config=self.config, offline=True)
        self.assertEqual(error.exception.code, "WHEELHOUSE_REQUIRED")
        self.assertFalse(self.environment.exists())

    def test_existing_unowned_directory_is_preserved(self):
        self.environment.mkdir()
        sentinel = self.environment / "author-file"
        sentinel.write_bytes(b"keep this")
        with self.assertRaises(setup.SetupError) as error:
            setup._environment(self.environment, "2026.8.12")
        self.assertEqual(error.exception.code, "ENVIRONMENT_EXISTS")
        self.assertEqual(sentinel.read_bytes(), b"keep this")

    def test_failed_install_keeps_receipt_and_can_retry_same_owned_directory(self):
        with patch.object(setup, "installation_spec", return_value=self.spec), \
                patch.object(runtime, "_run", return_value=(0, {"version": [3, 12]})), \
                patch.object(setup, "_process", side_effect=RuntimeError("private diagnostic")):
            with self.assertRaises(RuntimeError):
                setup.setup(environment=self.environment, runtime_config=self.config)
        self.assertTrue((self.environment / "paperqa-environment.json").is_file())
        self.assertFalse((self.environment / ".paperqa-setup.lock").exists())
        receipts = list(self.environment.glob("*-setup.json"))
        self.assertEqual(len(receipts), 1)
        receipt = json.loads(receipts[0].read_text())
        self.assertEqual(receipt["status"], "failed")
        self.assertNotIn("private diagnostic", json.dumps(receipt))
        self.assertEqual(setup._environment(self.environment, "2026.8.12"), self.environment)

    def test_offline_tokenizer_reuse_and_corruption_fail_before_download(self):
        self.tokens.mkdir()
        file = self.tokens / self.spec["tokenizer_name"]
        file.write_bytes(b"public tokenizer")
        with patch.object(setup, "build_opener", side_effect=AssertionError("No download")):
            self.assertTrue(setup._tokenizer(self.spec, self.tokens, True)["reused"])
            file.write_bytes(b"modified asset")
            with self.assertRaises(setup.SetupError) as error:
                setup._tokenizer(self.spec, self.tokens, False)
        self.assertEqual(error.exception.code, "TOKENIZER_INTEGRITY_MISMATCH")
        self.assertEqual(file.read_bytes(), b"modified asset")

    def test_binding_preserves_unrelated_config_and_backs_up_previous_binding(self):
        self.config.parent.mkdir()
        self.config.write_text('{"other":"keep"}')
        wanted = {"schema": runtime.CONFIG_SCHEMA, "python": "/example/python"}
        with self.assertRaises(setup.SetupError):
            setup._bind(self.config, wanted)
        self.assertEqual(json.loads(self.config.read_text()), {"other": "keep"})
        old = {"schema": runtime.CONFIG_SCHEMA, "python": "/example/old"}
        self.config.write_text(json.dumps(old))
        setup._bind(self.config, wanted)
        self.assertEqual(json.loads(self.config.read_text()), wanted)
        backups = list(self.config.parent.glob("*.previous"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(json.loads(backups[0].read_text()), old)
        setup._bind(self.config, wanted)
        self.assertEqual(len(list(self.config.parent.glob("*.previous"))), 1)

    def test_complete_offline_install_binds_only_after_probe(self):
        self.tokens.mkdir()
        (self.tokens / self.spec["tokenizer_name"]).write_bytes(b"public tokenizer")
        commands = []
        def process(command, log, **kwargs):
            commands.append(command)
            log.write_text("synthetic process receipt")
        with patch.object(setup, "installation_spec", return_value=self.spec), \
                patch.object(runtime, "_run", return_value=(0, {"version": [3, 12]})), \
                patch.object(runtime, "_local_status", return_value={"ready": True}), \
                patch.object(setup, "_process", side_effect=process):
            result = setup.setup(environment=self.environment, tokenizer_dir=self.tokens,
                                 runtime_config=self.config, offline=True, wheelhouse=self.wheels)
        self.assertEqual(result["status"], "ready")
        self.assertTrue(result["tokenizer"]["reused"])
        self.assertIn("--no-index", commands[1])
        self.assertEqual(commands[1][commands[1].index("-r") + 1], str(self.spec["lock"]))
        config = json.loads(self.config.read_text())
        self.assertEqual(config["python"], str(self.environment / "bin/python"))


if __name__ == "__main__":
    unittest.main()
