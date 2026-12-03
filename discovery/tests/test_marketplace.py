import copy
import io
import json
import sys
import unittest
from pathlib import Path
from unittest.mock import patch
from email.message import Message
from urllib.error import HTTPError

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from audit_marketplace import reconcile, snapshot, READ_PATHS, MAX_BYTES
from check_discovery import PUBLIC, validate_manifest, validate_llms, strict_json

FIXTURE = Path(__file__).resolve().parents[1] / 'fixtures' / 'synthetic-evidence.json'

class AccountingTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(FIXTURE.read_text(encoding='utf-8'))

    def test_registry_scope_separate(self):
        result = reconcile(self.data)
        self.assertEqual(result['metrics'][0]['value'], 100)
        self.assertIsNone(result['metrics'][1]['value'])
        self.assertNotEqual(result['metrics'][0]['label'], result['metrics'][1]['label'])

    def test_unverified_label(self):
        self.assertEqual(reconcile(self.data)['verification'], 'not_independently_verified')

    def test_unknown_not_zero(self):
        result = reconcile(self.data)
        self.assertIsNone(result['campaign_legs'][1]['shortfall_atomic'])
        self.assertEqual(result['campaign_legs'][1]['status'], 'unknown')

    def test_settlement_match(self):
        result = reconcile(self.data)
        self.assertEqual(result['listings'][0]['reconciliation'], 'supplied_confirmed_event_match')
        self.assertEqual(result['listings'][1]['reconciliation'], 'no_matching_supplied_event')

    def test_unconfirmed_event_not_match(self):
        self.data['settlements'][0]['confirmed'] = False
        self.assertEqual(reconcile(self.data)['listings'][0]['reconciliation'], 'no_matching_supplied_event')

    def test_wrong_chain_not_match(self):
        self.data['settlements'][0]['chain'] = 'bsc'
        self.assertEqual(reconcile(self.data)['listings'][0]['reconciliation'], 'no_matching_supplied_event')

    def test_wrong_contract_not_match(self):
        self.data['settlements'][0]['contract'] = '0x'+'9'*40
        self.assertEqual(reconcile(self.data)['listings'][0]['reconciliation'], 'no_matching_supplied_event')

    def test_duplicate_event_rejected(self):
        self.data['settlements'].append(copy.deepcopy(self.data['settlements'][0]))
        with self.assertRaises(ValueError): reconcile(self.data)

    def test_duplicate_metric_rejected(self):
        self.data['metrics'].append(copy.deepcopy(self.data['metrics'][0]))
        with self.assertRaises(ValueError): reconcile(self.data)

    def test_duplicate_leg_rejected(self):
        self.data['campaign_legs'].append(copy.deepcopy(self.data['campaign_legs'][0]))
        with self.assertRaises(ValueError): reconcile(self.data)

    def test_duplicate_listing_rejected(self):
        self.data['listings'].append(copy.deepcopy(self.data['listings'][0]))
        with self.assertRaises(ValueError): reconcile(self.data)

    def test_shortfall_exact_integer(self):
        self.data['campaign_legs'][0]['allocated_atomic'] = 1
        self.assertEqual(reconcile(self.data)['campaign_legs'][0]['shortfall_atomic'], 49999999)

    def test_no_negative_shortfall(self):
        self.data['campaign_legs'][0]['allocated_atomic'] = 99999999
        self.assertEqual(reconcile(self.data)['campaign_legs'][0]['shortfall_atomic'], 0)

    def test_reject_float_negative_and_boolean(self):
        for v in [0.5, -1, True]:
            with self.subTest(v=v):
                self.data['campaign_legs'][0]['allocated_atomic'] = v
                with self.assertRaises(ValueError): reconcile(self.data)

    def test_missing_source_rejected(self):
        self.data['campaign_legs'][0]['source'] = ''
        with self.assertRaises(ValueError): reconcile(self.data)

    def test_invalid_hash_rejected(self):
        self.data['settlements'][0]['tx_hash'] = '0x1234'
        with self.assertRaises(ValueError): reconcile(self.data)

    def test_invalid_decimals_rejected(self):
        self.data['campaign_legs'][0]['decimals'] = 256
        with self.assertRaises(ValueError): reconcile(self.data)

    def test_unknown_evidence_kind_rejected(self):
        self.data['evidence_kind'] = 'verified'
        with self.assertRaises(ValueError): reconcile(self.data)

class FakeResponse(io.BytesIO):
    def __init__(self, body, mime='application/json'):
        super().__init__(body)
        self.headers = {'Content-Type': mime}
        self.status = 200

class SnapshotTests(unittest.TestCase):
    @patch('audit_marketplace.build_opener')
    def test_public_json_snapshot(self, opener):
        opener.return_value.open.return_value = FakeResponse(b'{"count":12}')
        result = snapshot('rh', READ_PATHS[0])
        self.assertEqual(result['data'], {'count': 12})
        self.assertEqual(len(result['sha256']), 64)
        self.assertIsNone(result['error'])
        request = opener.return_value.open.call_args.args[0]
        self.assertEqual(request.get_method(), 'GET')
        self.assertIsNone(request.get_header('Authorization'))

    @patch('audit_marketplace.build_opener')
    def test_html_snapshot_fails(self, opener):
        opener.return_value.open.return_value = FakeResponse(b'<html/>', 'text/html')
        self.assertIsNotNone(snapshot('rh', READ_PATHS[0])['error'])

    @patch('audit_marketplace.build_opener')
    def test_malformed_snapshot_fails(self, opener):
        opener.return_value.open.return_value = FakeResponse(b'{')
        self.assertIsNotNone(snapshot('rh', READ_PATHS[0])['error'])

    @patch('audit_marketplace.build_opener')
    def test_oversize_snapshot_fails(self, opener):
        opener.return_value.open.return_value = FakeResponse(b'x'*(MAX_BYTES+1))
        self.assertIsNotNone(snapshot('rh', READ_PATHS[0])['error'])

    @patch('audit_marketplace.build_opener')
    def test_http_error_snapshot(self, opener):
        opener.return_value.open.side_effect = HTTPError('https://example.com', 404, 'missing', Message(), None)
        self.assertEqual(snapshot('rh', READ_PATHS[0])['status'], 404)

    def test_unsupported_endpoint(self):
        with self.assertRaises(ValueError): snapshot('rh', '/orders/create')

class HardenedDiscoveryTests(unittest.TestCase):
    def test_wrong_api_origin_rejected(self):
        data = json.loads((PUBLIC/'.well-known/agent.json').read_bytes())
        data['api']['chains'][0]['base_url'] = 'https://example.org/api/v1'
        with self.assertRaises(ValueError): validate_manifest(json.dumps(data))

    def test_wrong_sdk_origin_rejected(self):
        data = json.loads((PUBLIC/'.well-known/agent.json').read_bytes())
        data['sdks']['python'] = 'https://example.org/termix-sdk-python'
        with self.assertRaises(ValueError): validate_manifest(json.dumps(data))

    def test_duplicate_json_keys(self):
        with self.assertRaises(ValueError): strict_json('{"x":1,"x":2}')

    def test_nonstandard_json_number(self):
        with self.assertRaises(ValueError): strict_json('{"x":NaN}')

    def test_wrong_llms_sdk_origin(self):
        body = (PUBLIC/'llms.txt').read_bytes().replace(b'https://github.com/TermiX-official/termix-sdk-python', b'https://example.org/termix-sdk-python')
        with self.assertRaises(ValueError): validate_llms(body)

if __name__ == '__main__': unittest.main()
