import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
import maintain as m


class Maintenance(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.sha = 'b' * 40
        self.runtime = m.BASE + 'a' * 40 + '/venv'
        self.cwd = m.BASE + self.sha + '/source/backend'
        self.legacy = (m.HERE / 'legacy').read_text().replace('SOURCE', 'a'*40).replace('RUNTIME', 'c'*40)
        web = root / m.WEB
        web.write_text('ExecStart=' + self.runtime + '/bin/gunicorn --bind 127.0.0.1:18000 app\n')
        (root / m.WORKER).write_text(self.legacy)
        self.calls = []
        self.props = dict(User='gq-workspace-stage', NeedDaemonReload='no', WorkingDirectory=self.cwd,
                          ExecStart=web.read_text(), ActiveState='active', UnitFileState='enabled',
                          SubState='running', Wants=m.WORKER, After=m.WEB, PartOf=m.WEB)
        self.stale = False
        def show(unit, key):
            return str(root / unit) if key == 'FragmentPath' else self.props.get(key, '')
        def run(*cmd):
            self.calls.append(cmd)
            return self.sha
        def proc(unit, expected_python=None):
            if expected_python:
                self.assertEqual(expected_python, self.runtime + '/bin/python')
            return '10', 'old' if self.stale and unit == m.WORKER else self.cwd, [
                self.runtime + '/bin/python', '-m', 'django', 'process_annotation_forum', '--watch',
                '--expected-origin=https://staging.graviquest.com']
        for p in (patch.multiple(m, SYSTEM=root, UNIT=root/m.WORKER, RUNNER=root/'runner',
                    WANTS=root/'web.wants'/m.WORKER, trusted=lambda p: None, process=proc,
                    show=show, run=run), patch.object(m.time, 'sleep'),
                  patch.object(m.tempfile, 'mkdtemp', return_value=tmp.name+'/backup'),
                  patch('builtins.print')):
            p.start()
            self.addCleanup(p.stop)
        (root/'backup').mkdir()

    def test_migrate_deploy_rollback(self):
        m.maintain('apply', self.sha)
        self.assertEqual(m.classify(m.UNIT.read_text()), 'dynamic')
        self.assertTrue(os.access(m.RUNNER, os.X_OK))
        self.assertEqual(m.WANTS.resolve(), m.UNIT)
        self.assertIn(('systemctl', 'restart', m.WORKER), self.calls)
        self.assertNotIn(('systemctl', 'restart', m.WEB), self.calls)
        for sha in ('d'*40, self.sha):
            self.sha = sha
            self.cwd = self.props['WorkingDirectory'] = m.BASE + sha + '/source/backend'
            m.maintain('verify', sha)

    def test_unknown_override(self):
        self.props['DropInPaths'] = '/run/systemd/system/unreviewed.conf'
        with self.assertRaisesRegex(RuntimeError, 'overrides'):
            m.maintain('apply', self.sha)
        self.assertFalse(m.RUNNER.exists())

    def test_rollback(self):
        self.stale = True
        with self.assertRaisesRegex(RuntimeError, 'mismatch'):
            m.maintain('apply', self.sha)
        self.assertEqual(m.UNIT.read_text(), self.legacy)
        self.assertFalse(m.WANTS.is_symlink())
        self.assertFalse(m.RUNNER.exists())

    def test_inspect(self):
        self.stale = True
        with self.assertRaisesRegex(RuntimeError, 'mismatch'):
            m.maintain('inspect', self.sha)
        self.assertFalse(any(c[0] == 'systemctl' for c in self.calls))

    def test_unknown_definition(self):
        self.assertEqual(m.classify(self.legacy + 'Extra=true'), 'unknown')

    def test_nonrunning(self):
        self.props['SubState'] = 'exited'
        with self.assertRaisesRegex(RuntimeError, 'running'):
            m.maintain('inspect', self.sha)


class Launcher(unittest.TestCase):
    def test_release_switch_with_reused_runtime(self):
        import subprocess
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            base = tmp + '/releases/'
            python = Path(base + 'a'*40 + '/venv/bin/python')
            python.parent.mkdir(parents=True)
            python.write_text('#!/bin/bash\necho "$PWD $*"\n')
            python.chmod(0o755)
            web = root / 'web.service'
            web.write_text(f'ExecStart={python.parent}/gunicorn --bind 127.0.0.1:18000 app\n')
            ctl = root / 'systemctl'
            ctl.write_text('#!/bin/bash\necho "$BACKEND"\n')
            ctl.chmod(0o755)
            script = (m.HERE/'runner').read_text().replace(m.BASE, base).replace(str(m.SYSTEM/m.WEB), str(web))
            for rev in ('a', 'b', 'a'):
                cwd = base + rev*40 + '/source/backend'
                Path(cwd).mkdir(parents=True, exist_ok=True)
                output = subprocess.check_output(['bash', '-c', script], text=True,
                    env=dict(PATH=tmp+':/usr/bin:/bin', BACKEND=cwd))
                self.assertEqual(output.strip(), cwd + ' -m django process_annotation_forum --watch '
                                 '--expected-origin=https://staging.graviquest.com')


class Runtime(unittest.TestCase):
    def test_running_executable(self):
        import sys
        with patch.object(m, 'show', return_value=str(os.getpid())):
            self.assertEqual(m.process(m.WORKER, sys.executable)[0], str(os.getpid()))
            with self.assertRaisesRegex(RuntimeError, 'executable mismatch'):
                m.process(m.WORKER, '/bin/bash')
