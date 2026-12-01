"""Offline contract for the torch_like detector search index."""

import json
from pathlib import Path

from scripts import build_torch_like_detection_catalog as builder


ROOT = Path(__file__).resolve().parents[1]
CATALOG = ROOT / 'web/visualization/torch-like-detection-catalog.json'


def test_pinned_catalog_covers_detection_registries_and_only_shipped_adapters():
    catalog = json.loads(CATALOG.read_text(encoding='utf-8'))
    assert catalog['repository'] == 'clonetimer/torch_like'
    assert catalog['revision'] == builder.PINNED_REVISION
    by_id = {entry['id']: entry for entry in catalog['algorithms']}
    assert len(by_id) == len(catalog['algorithms']) == 19
    for name in ('AnomalyTransformer', 'OmniAnomaly', 'PCAT2Detector', 'SINDyDetector',
                 'SklearnWindowAnomalyDetector', 'IsolationForest', 'GlobalSTD'):
        assert name in by_id
        assert 'adapter' not in by_id[name]
    assert by_id['CUSUMDetector']['name'] == 'CUSUM · 累积和检测'
    assert by_id['GDN']['name'] == 'GDN · 传感器关联异常检测'
    assert all(' · ' in item['name'] for item in by_id.values())
    assert by_id['GDN']['path'] == 'torch_like/models/detection/gdn.py'
    assert '图神经网络' in by_id['GDN']['keywords']
    assert {key: value['adapter'] for key, value in by_id.items() if 'adapter' in value} == {
        'CUSUMDetector': 'torch_like_cusum', 'EWMADetector': 'torch_like_ewma',
        'PCASPEDetector': 'torch_like_pca_spe', 'USAD': 'torch_like_usad', 'TranAD': 'torch_like_tranad',
    }
    for item in by_id.values():
        if 'adapter' in item:
            assert (ROOT / 'configs/detectors' / (item['adapter'] + '.yaml')).is_file()


def test_catalog_serializes_identically_with_reversed_registration_order():
    saved = CATALOG.read_bytes()
    catalog = json.loads(saved)
    assert builder.render_catalog(list(reversed(catalog['algorithms']))).encode('utf-8') == saved
