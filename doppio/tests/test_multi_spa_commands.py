import json
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase
from unittest.mock import patch

from doppio.commands.utils import add_commands_to_root_package_json


class TestMultiSPACommands(TestCase):
	def setUp(self):
		temp = TemporaryDirectory()
		self.addCleanup(temp.cleanup)
		self.root = Path(temp.name)
		self.app = self.root / "apps" / "example_app"
		self.manifest = self.app / "package.json"
		for spa in ("dashboard", "frontend"):
			folder = self.app / spa
			folder.mkdir(parents=True)
			(folder / "package.json").write_text('{"scripts": {}}')
		sites = self.root / "sites"
		sites.mkdir()
		self.addCleanup(os.chdir, Path.cwd())
		os.chdir(sites)

	def test_register_two_spas_once_and_keep_existing_scripts(self):
		self.manifest.write_text(json.dumps({"scripts": {"build": "printf ready", "lint": "eslint ."}}))
		for spa in ("dashboard", "frontend", "dashboard", "frontend"):
			add_commands_to_root_package_json("example_app", spa)

		scripts = json.loads(self.manifest.read_text())["scripts"]
		self.assertEqual(scripts, {
			"build": "printf ready && (cd dashboard && yarn build) && (cd frontend && yarn build)",
			"lint": "eslint .",
			"dev": "(cd dashboard && yarn dev) && (cd frontend && yarn dev)",
			"postinstall": "(cd dashboard && yarn install) && (cd frontend && yarn install)",
		})
		frontend = json.loads((self.app / "frontend/package.json").read_text())["scripts"]
		self.assertEqual(frontend["build"], "vite build --base=/assets/example_app/frontend/ && yarn copy-html-entry")

	def test_convert_and_run_legacy_build_without_leaking_directory(self):
		self.manifest.write_text(json.dumps({"scripts": {"build": "cd dashboard && yarn build"}}))
		add_commands_to_root_package_json("example_app", "frontend")
		add_commands_to_root_package_json("example_app", "dashboard")
		build = json.loads(self.manifest.read_text())["scripts"]["build"]
		yarn = self.root / "yarn"
		yarn.write_text('#!/bin/sh\nprintf "%s:%s\\n" "${PWD##*/}" "$1"\n')
		yarn.chmod(0o700)
		out = subprocess.check_output(["sh", "-ec", build], cwd=self.app, text=True,
			env={**os.environ, "PATH": f"{self.root}:{os.environ['PATH']}"})
		self.assertEqual(out.splitlines(), ["dashboard:build", "frontend:build"])

	def test_initializes_a_missing_root_manifest(self):
		def npm_init(command, *, cwd, check):
			self.assertEqual(command, ["npm", "init", "--yes"])
			self.assertEqual(cwd.resolve(), self.app)
			self.assertTrue(check)
			self.manifest.write_text('{"name": "example_app"}')

		with patch("doppio.commands.utils.subprocess.run", side_effect=npm_init) as npm:
			add_commands_to_root_package_json("example_app", "dashboard")
			npm.assert_called_once()
		self.assertEqual(json.loads(self.manifest.read_text())["scripts"]["build"], "(cd dashboard && yarn build)")

	def test_reports_npm_init_failure(self):
		failure = subprocess.CalledProcessError(3, ["npm", "init", "--yes"])
		with patch("doppio.commands.utils.subprocess.run", side_effect=failure):
			with self.assertRaises(subprocess.CalledProcessError) as caught:
				add_commands_to_root_package_json("example_app", "dashboard")
		self.assertIs(caught.exception, failure)
		self.assertFalse(self.manifest.exists())
