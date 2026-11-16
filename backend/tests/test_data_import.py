"""Offline checks for calendar alignment and field registration."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import numpy as np
import pandas as pd
import pytest
pytest.importorskip('tushare', reason='Install requirements-data.txt to test ingestion')
from scripts import import_tushare_daily_basic as importer


class ImportTest(unittest.TestCase):
    def test_binary_alignment_and_calendar_filter(self):
        dates = pd.DatetimeIndex(pd.to_datetime(['2020-01-02', '2020-01-03', '2020-01-06']))
        frame = pd.DataFrame([
            {'ts_code': '002458.SZ', 'trade_date': day, **{name: value for name in importer.FIELDS}}
            for day, value in [('20200103', 1.25), ('20200104', 99.0)]
        ])
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            self.assertEqual(importer.write_stock(frame, 'sz002458', dates, root), 1)
            for name in importer.FIELDS:
                values = np.fromfile(root / f'{name}.day' / 'sz002458.bin', dtype='<f4')
                self.assertEqual(len(values), 4)
                self.assertEqual(values[0], 0)
                self.assertTrue(np.isnan(values[1]))
                self.assertEqual(values[2], 1.25)
                self.assertTrue(np.isnan(values[3]))

    def test_publish_requires_all_files_before_registration(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            features, staging = root / 'features', root / 'staging'
            features.mkdir()
            (features / 'catalog.json').write_text('[]', encoding='utf-8')
            (features / 'FEATURES.md').write_text('# Manual\n', encoding='utf-8')
            with patch.object(importer, 'FEATURES', features), patch.object(importer, 'STAGING', staging):
                with self.assertRaises(ValueError): importer.publish(['sz002458'], 1)
                self.assertEqual(json.loads((features / 'catalog.json').read_text(encoding='utf-8')), [])
                for name in importer.FIELDS:
                    path = staging / f'{name}.day' / 'sz002458.bin'
                    path.parent.mkdir(parents=True)
                    np.array([0, 1], dtype='<f4').tofile(path)
                importer.publish(['sz002458'], 1)
                entries = json.loads((features / 'catalog.json').read_text(encoding='utf-8'))
                self.assertEqual({entry['name'] for entry in entries}, set(importer.FIELDS))
                self.assertTrue(all(entry['source'] == 'Tushare' for entry in entries))
                self.assertIn('## Tushare 每日指标', (features / 'FEATURES.md').read_text(encoding='utf-8'))


if __name__ == '__main__':
    unittest.main()
