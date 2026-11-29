import json
import os
import unittest
from unittest.mock import patch
from datetime import datetime
from custom_components.frank_energie_slim.api import FrankEnergie

class TestFrankEnergie(unittest.TestCase):

    def setUp(self):
        # Patch the FrankEnergie class at the correct import location
        self.patcher = patch('custom_components.frank_energie_slim.api.FrankEnergie')
        self.MockFrankEnergie = self.patcher.start()
        self.addCleanup(self.patcher.stop)
        self.MockFrankEnergie.return_value.auth = {'authToken': 'test_auth_token'}

    @patch('custom_components.frank_energie_slim.api.requests.post')
    def test_login_and_lookup(self, mock_post):
        # Placeholder JSON response for login
        mock_post.return_value.json.side_effect = [
            {
                "data": {
                    "login": {
                        "authToken": "test_auth_token",
                        "refreshToken": "test_refresh_token"
                    }
                }
            }
        ]

        # Initialize the API client
        client = FrankEnergie()

        # Test login
        auth = client.login("test_user", "test_password")
        self.assertEqual(auth['authToken'], "test_auth_token")
        self.assertEqual(auth['refreshToken'], "test_refresh_token")

    @patch('custom_components.frank_energie_slim.api.requests.post')
    def test_login_error_message_from_server(self, mock_post):
        # Simulate server error response
        mock_post.return_value.json.return_value = {
            "data": None,
            "errors": [
                {
                    "message": "user-error:user-not-found",
                    "locations": [{"line": 2, "column": 3}],
                    "path": ["login"]
                }
            ]
        }
        client = FrankEnergie()
        with self.assertRaises(Exception) as context:
            client.login("wrong_user", "wrong_password")
        self.assertIn("user-error:user-not-found", str(context.exception))

    @patch('custom_components.frank_energie_slim.api.requests.post')
    def test_battery_and_session_lookup(self, mock_post):
        # Placeholder JSON response for battery lookup
        mock_post.return_value.json.side_effect = [
            {
                "data": {
                    "smartBatteries": [
                        {
                            "brand": "TestBrand",
                            "capacity": 100,
                            "createdAt": "2025-04-01T00:00:00Z",
                            "externalReference": "Ref123",
                            "id": "Battery1",
                            "maxChargePower": 50,
                            "maxDischargePower": 50,
                            "provider": "TestProvider",
                            "updatedAt": "2025-04-10T00:00:00Z"
                        }
                    ]
                }
            },
            {
                "data": {
                    "smartBatterySessions": {
                        "deviceId": "Battery1",
                        "periodStartDate": "2025-04-01",
                        "periodEndDate": "2025-04-10",
                        "periodResult": 17.0,
                        "periodBreakdownEpexCorrection": 10.0,
                        "periodBreakdownFrankSlim": 5.0,
                        "periodBreakdownTradingResult": 2.0,
                        "sessions": [
                            {
                                "cumulativeResult": 3.0,
                                "date": "2025-04-01",
                                "result": 3.0
                            }
                        ]
                    }
                }
            }
        ]

        # Initialize the API client
        client = FrankEnergie(auth_token="test_auth_token")
        client.auth = {'authToken': 'test_auth_token'}  # Ensure authToken is present

        # Test battery lookup
        batteries = client.get_smart_batteries()
        self.assertEqual(len(batteries['data']['smartBatteries']), 1)
        self.assertEqual(batteries['data']['smartBatteries'][0]['brand'], "TestBrand")

        # Test battery session lookup
        start_date = datetime(2025, 4, 1)
        end_date = datetime(2025, 4, 10)
        sessions = client.get_smart_battery_sessions("Battery1", start_date, end_date)
        self.assertEqual(sessions['data']['smartBatterySessions']['deviceId'], "Battery1")

    @patch('custom_components.frank_energie_slim.api.requests.post')
    def test_single_session_lookup(self, mock_post):
        with open(os.path.join(os.path.dirname(__file__), 'batterysession.congestion.response.json')) as f:
            mock_post.return_value.json.return_value = json.load(f)
        client = FrankEnergie()
        client.auth = {'authToken': 'test_auth_token'}

        response = client.get_smart_battery_session("Battery1", datetime(2026, 11, 10))

        request = mock_post.call_args.kwargs['json']
        self.assertEqual(request['variables'], {"deviceId": "Battery1", "date": "2026-11-10"})
        self.assertIn("breakdownCongestionCompensation", request['query'])
        self.assertIn("isCongestion", request['query'])
        session = response['data']['smartBatterySession']
        self.assertEqual(session['breakdownCongestionCompensation']['amount'], 0.42)

        client.get_smart_battery_session("Battery1", datetime(2026, 11, 10), False)
        self.assertNotIn("intervals", mock_post.call_args.kwargs['json']['query'])
        self.assertIn("breakdownTradingResult", mock_post.call_args.kwargs['json']['query'])

    @patch('custom_components.frank_energie_slim.api.requests.post')
    def test_queries_request_congestion_fields(self, mock_post):
        mock_post.return_value.json.return_value = {"data": {}}
        client = FrankEnergie()
        client.auth = {'authToken': 'test_auth_token'}

        client.get_smart_battery_details("Battery1")
        details_query = mock_post.call_args.kwargs['json']['query']
        client.get_smart_battery_sessions("Battery1", datetime(2026, 11, 1), datetime(2026, 11, 10))
        sessions_query = mock_post.call_args.kwargs['json']['query']

        self.assertIn("congestionSteeringEnabled", details_query)
        self.assertIn("gridCongestionStatus", details_query)
        for field in ["periodBreakdownCongestionCompensation", "periodChargedVolume", "periodDischargedVolume", "periodSavings", "status"]:
            self.assertIn(field, sessions_query)

if __name__ == "__main__":
    unittest.main()