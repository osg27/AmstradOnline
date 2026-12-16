import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch
from worker.native import NativeSupervisor, properties, command


class NativeIsolationTests(unittest.TestCase):
    def test_media_cannot_mount_original_content_cores_bios_or_secrets(self):
        runtime = Path('/var/lib/osg-protected/state/session-' + 'a'*32)
        media = properties('media', runtime)
        mounts = media['BindPaths'] + ' ' + media['BindReadOnlyPaths']
        for forbidden in ('assets', '/content', '/core.so', '/bios', '/etc/osg-protected', 'worker.env'):
            self.assertNotIn(forbidden, mounts)
        self.assertIn('/frames:/runtime/frames', media['BindReadOnlyPaths'])
        self.assertNotIn('/frames', media['BindPaths'])
        self.assertEqual(media['NetworkNamespacePath'], '/run/netns/osg-protected')
        self.assertEqual(media['User'], 'osg-media')

    def test_emulator_is_unprivileged_networkless_and_original_content_readonly(self):
        props = properties('run', Path('/private/session'), content='/private/game', core='/private/core', bios='/private/bios')
        self.assertEqual(props['PrivateNetwork'], 'yes')
        self.assertEqual(props['CapabilityBoundingSet'], '')
        self.assertEqual(props['NoNewPrivileges'], 'yes')
        self.assertIn('/private/game:/content', props['BindReadOnlyPaths'])
        self.assertNotIn('/private/game', props['BindPaths'])
        self.assertEqual(props['KillMode'], 'control-group')
        self.assertEqual(props['LimitCORE'], '0')

    def test_turn_password_sent_over_pipe_not_systemd_command_or_environment(self):
        runner = NativeSupervisor.__new__(NativeSupervisor)
        process = Mock()
        entry = {'runtime': Path('/private/session')}
        with patch('worker.native.subprocess.run'), patch('worker.native.subprocess.Popen', return_value=process) as launch, \
             patch.dict('os.environ', {'PROTECTED_TURN_URI': 'turn://osg:private-password@127.0.0.1:3478'}):
            runner.launch('a'*32, entry, Path('/private/game'), {'path': '/private/core', 'bios': '/private/bios'}, {'entrypoint': 'game.nes'})
        self.assertNotIn('private-password', repr(launch.call_args))
        payload = json.loads(process.stdin.write.call_args.args[0])
        self.assertIn('private-password', payload['TURN_URI'])
        self.assertTrue(process.stdin.flush.called)

    def test_cleanup_rejects_a_remaining_live_unit(self):
        with patch('worker.native.subprocess.run', return_value=Mock(stdout='active\n')):
            with self.assertRaises(RuntimeError): NativeSupervisor.stop_unit('osg-run-'+'a'*32)

    def test_container_qualification_cannot_enable_native_playback(self):
        runner = NativeSupervisor.__new__(NativeSupervisor)
        with patch('worker.supervisor.Supervisor.qualification', return_value={'runtime': 'docker'}):
            with self.assertRaises(ValueError): runner.qualification('nes', True)


if __name__ == '__main__': unittest.main()
