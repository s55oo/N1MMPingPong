"""Regression checks for keyboard admission and the real lamp shortcut callbacks."""
from contextlib import ExitStack
from threading import Event, Thread
from unittest import TestCase
from unittest.mock import Mock, PropertyMock, patch

from helpers import make_lamp
from test_interlock_lamps import LampLAN
from test_so2r import radio
import pingpong_keys as keys


class ShortcutTest(TestCase):
    def setUp(self):
        self.stack = ExitStack()
        self.addCleanup(self.stack.close)
        self.lan = LampLAN(self.stack)
        for app in self.lan.stations.values():
            app.key_watcher.on_priority = app._priority_pressed
            app.key_watcher.on_urgent = app._urgent_pressed
            app.key_watcher.intercept_urgent = app.claim_lock.intercept_urgent

    def shortcut(self, node, ctrl=False, shift=False):
        app = self.lan.stations[node]
        with patch.object(keys, 'ctrl_down', return_value=ctrl), patch.object(keys, 'shift_down', return_value=shift):
            for event in (keys.WM_KEYDOWN, keys.WM_KEYUP):
                answer = app.key_watcher.decide(keys.VK_F4, 0, event, foreground=lambda: keys.N1MM_EXE)
                if event == keys.WM_KEYDOWN:
                    down = answer
            return down

    def test_no_fleet_alert_from_unadmitted_shortcuts(self):
        app = self.lan.stations['a']
        self.lan.run_tx()
        self.assertEqual(self.shortcut('a', shift=True), 'block')
        self.assertFalse(app.urgent_on)
        self.assertEqual(self.shortcut('a', ctrl=True), 'block')
        self.assertFalse(app.urgent_priority)
        self.assertEqual(self.lan.keys, [])
        self.assertIsNone(self.shortcut('r', shift=True))
        self.assertTrue(self.lan.stations['r'].urgent_on)
        self.lan.key('a')
        self.lan.until(self.lan.now + 1_000)
        self.assertIsNone(self.shortcut('a', shift=True))
        self.assertTrue(app.urgent_on)

    def test_split_shortcuts_broadcast_and_match_the_transmit_band(self):
        net = self.lan
        net.radio('r', False, txfreq='701500')
        net.radio('b', False, txfreq='701500')
        self.assertIsNone(self.shortcut('r', shift=True))
        sender = net.stations['r']
        self.assertEqual((sender.urgent_key, sender._urgent_radio), (('7', 'RTTY'), 1))
        with patch('pingpong_rules.threading.Thread'):
            self.assertEqual(self.shortcut('r', ctrl=True), 'block')
        self.assertEqual((sender.urgent_key, sender._urgent_radio), (('7', 'RTTY'), 1))
        for node in 'ab':
            app = net.stations[node]
            remote = app.peers['r']
            remote.urgent = remote.urgent_priority = True
            remote.urgent_band, remote.urgent_mode = sender.urgent_key
            remote.urgent_time = sender.urgent_time
            app._priority_heard(remote, sender.urgent_time)
            self.assertEqual(app._priority_block, node == 'b')
            self.assertEqual(app._priority_active(sender.urgent_time), node == 'b')
            self.assertEqual(app._incoming_urgent(sender.urgent_time), [remote] if node == 'b' else [])
            remote.interlock_domain = False
            self.assertFalse(app._priority_active(sender.urgent_time))
            self.assertEqual(app._incoming_urgent(sender.urgent_time), [])

    def test_priority_delivered_once_or_cancelled(self):
        net = self.lan
        for reason in ('escape', 'focus', 'role', 'success'):
            with self.subTest(reason=reason):
                net.radio('r', False)
                app = net.stations['r']
                with patch('pingpong_rules.threading.Thread') as thread:
                    self.assertEqual(self.shortcut('r', ctrl=True), 'block')
                    self.assertTrue(app.urgent_priority)
                    worker = thread.call_args.kwargs
                if reason == 'escape':
                    self.assertIsNone(net.key('r', keys.VK_ESCAPE))
                elif reason == 'focus':
                    net.focus += 1
                elif reason == 'role':
                    net.radio('r', False, run=False)
                with patch('pingpong_rules.time.sleep'), patch.object(keys, 'press_key', return_value=True) as inject:
                    worker['target'](*worker['args'])
                    if reason == 'success':
                        inject.assert_called_once_with(keys.VK_F4, release_ctrl=False)
                    else:
                        inject.assert_not_called()
                        self.assertFalse(app.urgent_priority)

    def test_role_transition_cannot_pass_a_key_on_contention(self):
        adapter = self.lan.stations['r'].claim_lock
        original = adapter.invalidate_context
        changed, finish = Event(), Event()
        def pause_after_context_change():
            result = original()
            changed.set()
            finish.wait(2)
            return result
        with patch.object(adapter, 'invalidate_context', pause_after_context_change):
            worker = Thread(target=adapter.local_radio, args=(radio(run=False),))
            worker.start()
            try:
                self.assertTrue(changed.wait(1))
                self.assertFalse(adapter.context[2])
                self.assertTrue(adapter.intercept(0x70))
            finally:
                finish.set()
                worker.join(2)

    def test_losing_hook_withdraws_fenced_state_and_capability(self):
        app = self.lan.stations['a']
        adapter = app.claim_lock
        self.assertTrue(adapter.session.ready)
        with patch.object(keys.KeyWatcher, 'healthy', new_callable=PropertyMock, return_value=False):
            adapter.hook_lost()
            self.assertFalse(adapter.session.ready)
            self.assertEqual(adapter.capability, '')
            self.assertTrue(adapter.intercept(0x70))


class HookLifecycleTest(TestCase):
    def test_dead_hook_is_replaced_even_if_old_object_exists(self):
        app = make_lamp()
        app.claim_lock = None
        old = app.key_watcher = Mock(healthy=False)
        with patch('pingpong_keys.KeyWatcher') as create:
            create.return_value.start.return_value = True
            self.assertTrue(app._start_keys(notify=False))
        old.stop.assert_called_once()
        self.assertIs(app.key_watcher, create.return_value)
        self.assertTrue(app.hello_now.is_set())

    def test_thread_failure_revokes_health_and_signals_membership(self):
        lost = Mock()
        watcher = keys.KeyWatcher(lambda: None, on_hook_lost=lost)
        watcher._installed.set()
        with patch.object(watcher, '_run', side_effect=RuntimeError('watcher failed')):
            watcher._thread_main()
        self.assertFalse(watcher.healthy)
        self.assertEqual(watcher.error, 'watcher failed')
        lost.assert_called_once()

    def test_failed_renewal_timer_releases_hook_and_never_advertises_health(self):
        import ctypes

        native = Mock()
        native.SetWindowsHookExW.return_value = 42
        native.SetTimer.return_value = 0
        watcher = keys.KeyWatcher(lambda: None, on_hook_lost=Mock(), on_event=Mock())
        with ExitStack() as stack:
            stack.enter_context(patch.object(ctypes, "WinDLL", return_value=native, create=True))
            stack.enter_context(patch.object(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE, create=True))
            stack.enter_context(patch.object(ctypes, "get_last_error", return_value=8, create=True))
            stack.enter_context(patch.object(keys, "_winapi"))
            watcher._thread_main()
        self.assertTrue(watcher._ready.is_set())
        self.assertFalse(watcher._installed.is_set())
        self.assertIn("timer failed", watcher.error)
        native.UnhookWindowsHookEx.assert_called_once_with(42)
        native.GetMessageW.assert_not_called()
        watcher.on_event.assert_not_called()
        watcher.on_hook_lost.assert_not_called()
