"""Regression checks for separating source copy and archive navigation."""
import unittest
from render import source_fields


class SourceFieldsTest(unittest.TestCase):
    def test_legacy_locator(self):
        self.assertEqual(source_fields({'evidence':'archive/inventory.md § 入库说明'}),
                         ('archive/inventory.md', '入库说明', ''))

    def test_technical_paths_are_content(self):
        for prose in ('查看 archive/input.md § 输入定义', 'archive/input.md 是示例 § 输入定义'):
            self.assertEqual(source_fields({'evidence':prose}), (None, prose, ''))

    def test_explicit_fields_and_missing_copy(self):
        self.assertEqual(source_fields({'href':'archive/input.md','description':'阅读输入约定',
                                        'evidence':'原文第二章'}),
                         ('archive/input.md', '阅读输入约定', '原文第二章'))
        self.assertEqual(source_fields({'href':'archive/input.md'}), ('archive/input.md','',''))


if __name__ == '__main__':
    unittest.main()
