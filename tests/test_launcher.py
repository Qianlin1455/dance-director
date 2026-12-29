"""Local launcher checks. No downloads or modifications to the checkout."""
import contextlib
import importlib.util
import io
import os
from pathlib import Path
import subprocess as sp
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import MagicMock, patch

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('director', ROOT / 'director.py')
director = importlib.util.module_from_spec(spec)
spec.loader.exec_module(director)


class Launcher(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory(prefix='舞台 test ')
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name).resolve()

    def test_preserve_unrelated_environment(self):
        env = self.path / '.venv'
        env.mkdir()
        (env / 'original').write_bytes(b'keep')
        with (patch.object(director, 'ENV', env),
              patch.object(director, 'MARKER', env / 'dance-director.txt'),
              patch.object(director, 'ffmpeg_check'),
              self.assertRaisesRegex(SystemExit, 'unrelated')):
            director.setup(None)
        self.assertEqual([p.name for p in env.iterdir()], ['original'])

    def test_install_twice_and_keep_local_changes(self):
        with (patch.object(director, 'ROOT', self.path),
              patch.object(director, 'managed'),
              contextlib.redirect_stdout(io.StringIO())):
            director.install()
            director.install()
            entry = self.path / '.agents' / 'skills' / 'dance-reframe' / 'SKILL.md'
            self.assertEqual(entry.read_bytes(), (director.SKILL / 'SKILL.md').read_bytes())
            entry.write_bytes(b'local edits')
            with self.assertRaisesRegex(SystemExit, 'Nothing overwritten'):
                director.install()
            self.assertEqual(entry.read_bytes(), b'local edits')
            with self.assertRaisesRegex(SystemExit, 'Nothing overwritten'):
                director.install(update=True)
            self.assertEqual(entry.read_bytes(), b'local edits')
            with self.assertRaises(SystemExit):
                director.status()

    def test_upgrade_only_known_copy_and_keep_backup(self):
        source = self.path/'src'
        (source/'scripts').mkdir(parents=True)
        (source/'scripts/full.py').write_bytes(b'example')
        original = source/'SKILL.md'
        original.write_bytes(b'first')
        with (patch.object(director, 'ROOT', self.path),
              patch.object(director, 'SKILL', source),
              patch.object(director, 'managed'), contextlib.redirect_stdout(io.StringIO())):
            self.assertEqual(director.skill_state()[-1], 'not installed')
            director.install()
            director.status()
            original.write_bytes(b'second')
            self.assertEqual(director.skill_state()[-1], 'update available')
            with self.assertRaisesRegex(SystemExit, 'Nothing overwritten'):
                director.install()
            director.install(update=True)
            director.status()
            target, record, *_ = director.skill_state()
            self.assertEqual((target/'SKILL.md').read_bytes(), b'second')
            backup, = record.parent.glob('dance-reframe-backup-*')
            self.assertEqual((backup/'SKILL.md').read_bytes(), b'first')
            (target/'extra.txt').write_bytes(b'my file')
            with self.assertRaisesRegex(SystemExit, 'Nothing overwritten'):
                director.install(update=True)
            self.assertEqual((target/'extra.txt').read_bytes(), b'my file')

    def test_unmodified_legacy_copy_without_receipt(self):
        source = self.path / 'source/dance-reframe'
        (source / 'scripts').mkdir(parents=True)
        (source / 'scripts/full.py').write_bytes(b'example')
        (source / 'SKILL.md').write_bytes(b'new')
        target = self.path / '.agents/skills' / source.name
        target.mkdir(parents=True)
        (target / 'SKILL.md').write_bytes(b'old')
        old = director.fingerprint(director.skill_files(target))
        with (patch.object(director, 'ROOT', self.path),
              patch.object(director, 'SKILL', source),
              patch.object(director, 'PREVIOUS_SKILLS', {old}),
              patch.object(director, 'managed'), contextlib.redirect_stdout(io.StringIO())):
            self.assertEqual(director.skill_state()[-1], 'update available')
            (target / 'SKILL.md').write_bytes(b'changed')
            with self.assertRaisesRegex(SystemExit, 'Nothing overwritten'):
                director.install(update=True)
            (target / 'SKILL.md').write_bytes(b'old')
            director.install(update=True)
            director.status()
            saved, = (self.path / '.agents').glob('dance-reframe-backup-*')
            self.assertEqual((saved / 'SKILL.md').read_bytes(), b'old')

    def test_unknown_receipt_is_preserved(self):
        record = self.path/'.agents/dance-director-install.json'
        record.parent.mkdir()
        record.write_bytes(b'{"custom": 42}')
        with (patch.object(director, 'ROOT', self.path), patch.object(director, 'managed'),
              self.assertRaisesRegex(SystemExit, 'Nothing overwritten')):
            director.install(update=True)
        self.assertEqual(record.read_bytes(), b'{"custom": 42}')
        self.assertFalse((record.parent/'skills').exists())

    def test_offline_setup_command(self):
        with patch.object(director, 'run') as command:
            director.install_packages(self.path)
        args = command.call_args.args[0]
        self.assertIn('--no-index', args)
        self.assertIn('--require-hashes', args)
        self.assertEqual(args[args.index('--find-links') + 1], self.path)

    def test_pip_install_location_and_wheel_source(self):
        settings = dict(PIP_TARGET='redirected', PIP_PREFIX='different', PIP_USER='1',
                        PIP_FIND_LINKS='extra', PIP_CONFIG_FILE='pip.ini', PIP_PYTHON='other',
                        PIP_REQUIREMENT='additional', PIP_INDEX_URL='index', PIP_TIMEOUT='78')
        with patch.dict(os.environ, settings):
            for offline in (True, False):
                env = director.pip_environment(offline)
                self.assertEqual(env['PIP_CONFIG_FILE'], os.devnull)
                for key in ('PIP_TARGET','PIP_PREFIX','PIP_USER','PIP_FIND_LINKS',
                            'PIP_PYTHON','PIP_REQUIREMENT'):
                    self.assertNotIn(key, env)
                if offline:
                    self.assertEqual(env['PIP_NO_INDEX'], '1')
                    self.assertNotIn('PIP_INDEX_URL', env)
                else:
                    self.assertEqual(env['PIP_INDEX_URL'], 'index')
                    self.assertEqual(env['PIP_TIMEOUT'], '78')
            self.assertEqual(os.environ['PIP_TARGET'], 'redirected')

    def test_invalid_wheel_path_leaves_no_environment(self):
        env = self.path / '.venv'
        with (patch.object(director, 'ENV', env), patch.object(director, 'ffmpeg_check'),
              self.assertRaisesRegex(SystemExit, 'compatible wheels')):
            director.setup(self.path / 'missing')
        self.assertFalse(env.exists())

    def test_retry_read_timeout_once(self):
        def download(code, message):
            p = MagicMock()
            p.__enter__.return_value = p
            p.stdout = [message]
            p.returncode = code
            return p
        with (patch.object(director.sp, 'Popen') as popen,
              contextlib.redirect_stdout(io.StringIO())):
            popen.side_effect = [download(1, 'Read timed out'), download(0, 'OK')]
            director.install_packages(None)
            self.assertEqual(popen.call_count, 2)
            self.assertIn('--require-hashes', popen.call_args.args[0])
            popen.reset_mock()
            popen.side_effect = [download(1, 'Hash mismatch')]
            with self.assertRaises(SystemExit):
                director.install_packages(None)
            self.assertEqual(popen.call_count, 1)

    def test_redirected_output_utf8(self):
        # The launcher alone writes the final filename after the three media commands.
        code = ("import director,sys; sys.argv=['director.py','demo',sys.argv[1]]; "
                "director.managed=lambda:None; director.call=lambda *args:None; director.main()")
        dest = self.path / '成片'
        check = sp.run([sys.executable, '-B', '-c', code, str(dest)], cwd=ROOT,
                       env=dict(os.environ, PYTHONIOENCODING='cp1252'), capture_output=True)
        self.assertEqual(check.returncode, 0, check.stderr)
        self.assertIn(str(dest / 'render' / '运镜.mp4'), check.stdout.decode('utf-8'))


if __name__ == '__main__':
    unittest.main()
