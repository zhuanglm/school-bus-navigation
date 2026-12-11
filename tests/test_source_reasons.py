import unittest

from backend.store import source_reasons


class SourceReasonsTest(unittest.TestCase):
    """'Route book is internally inconsistent' says which check failed, with the values to compare."""

    def test_each_fixed_message_becomes_a_reason_with_its_values(self):
        head = dict(h_start='2:23 PM', h_end='2:58 PM', checks=dict(ok=False, issues=[
            'last time != header end', 'header Stops 6 != parsed 5', 'step 2: unknown action',
            'stop #3 load 2 != 1 student rows', 'something new']))
        steps = [dict(kind='move', step_seq=1, time='2:23 PM', action='Start', road='EXAMPLE RD', dir='N', dist='0 m'),
                 dict(kind='move', step_seq=2, time=None, action='Second ExitKANATA', road='AVE', dir='SW',
                      dist='706.41 m'),
                 dict(kind='stop', step_seq=3, time='2:47 PM')]
        self.assertEqual(source_reasons(head, steps), [
            dict(code='last_time', header='2:58 PM', row='2:47 PM'),
            dict(code='header_stops', header='6', parsed='5'),
            dict(code='unknown_action', step='2', time=None, action='Second ExitKANATA', road='AVE', dir='SW',
                 dist='706.41 m'),
            dict(code='stop_load', stop='3', load='2', rows='1'),
            dict(code='other', text='something new')])

    def test_no_checks_no_reasons(self):
        self.assertEqual(source_reasons({}, []), [])


if __name__ == '__main__':
    unittest.main()
