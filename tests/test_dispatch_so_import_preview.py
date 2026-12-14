import unittest

from routes.dispatch_so_two_file_import import _matching


class DispatchSoImportPreviewTest(unittest.TestCase):
    def setUp(self):
        self.wo = {
            'wo': 'W000065622', 'wo_key': '65622', 'so': 'S44148',
            'parent': 'NFHLD0002644', 'description': 'HOLDBACK DEVICE MODEL:NHB185',
            'so_qty': '1.000', 'so_date': '2026-06-13',
        }
        self.job = {
            'so': 'S44148', 'parent_code': self.wo['parent'],
            'customer_name': 'JMS Customer Name', 'item_id': 2642,
        }
        self.line = {
            'so': 's44148', 'item_code': self.wo['parent'].lower(),
            'customer': 'Workbook Customer Name', 'delivery_date': '2026-12-25',
            'rate': '1250.00', 'description': '', 'size_description': '', 'due_qty': '1',
        }

    def preview(self, lines):
        [row], staged = _matching([self.wo], lines, {'65622': [self.job]})
        self.assertEqual(row['jms_customer'], 'JMS Customer Name')
        self.assertEqual(row['so_qty'], '1.000')
        return row, staged

    def test_already_assigned_uses_exact_fg_and_excludes_other_items(self):
        row, staged = self.preview([self.line, dict(self.line, item_code='OTHER', rate='100')])
        self.assertEqual(row['status'], 'already_has_so')
        self.assertEqual(row['excel_status'], 'matched')
        self.assertEqual(row['excel_detail'], {
            'customer': 'Workbook Customer Name', 'delivery_date': '2026-12-25', 'rate': '1250.00',
        })
        self.assertEqual(staged, {})

    def test_conflicting_exact_lines_require_review(self):
        row, staged = self.preview([self.line, dict(self.line, rate='1500')])
        self.assertEqual(row['status'], 'already_has_so')
        self.assertEqual(row['excel_status'], 'review')
        self.assertIsNone(row['excel_detail'])
        self.assertEqual(staged, {})

    def test_identical_display_values_can_repeat(self):
        row, _ = self.preview([self.line, dict(self.line, rate='1250', due_qty='2')])
        self.assertEqual(row['excel_status'], 'matched')

    def test_missing_so_is_distinct_from_missing_fg_identity(self):
        for line, expected in [(dict(self.line, so='S44251'), 'missing_so'),
                               (dict(self.line, item_code='OTHER'), 'review')]:
            with self.subTest(expected=expected):
                row, staged = self.preview([line])
                self.assertEqual(row['status'], 'already_has_so')
                self.assertEqual(row['excel_status'], expected)
                self.assertIsNone(row['excel_detail'])
                self.assertEqual(staged, {})

    def test_incomplete_line_preserves_missing_delivery_date_and_zero_rate(self):
        row, _ = self.preview([dict(self.line, delivery_date='', rate='0')])
        self.assertEqual(row['excel_status'], 'incomplete')
        self.assertEqual(row['excel_detail']['delivery_date'], '')
        self.assertEqual(row['excel_detail']['rate'], '0')

    def test_wo_without_existing_so_preserves_ready_state(self):
        self.job['so'] = ''
        row, staged = self.preview([self.line])
        self.assertEqual(row['status'], 'ready')
        self.assertEqual(row['excel_status'], 'matched')
        self.assertEqual(staged['0']['options'][0]['rate'], '1250.00')
