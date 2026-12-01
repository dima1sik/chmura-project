import importlib.util
import json
import os
import sys
import types
import unittest
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
from threading import Lock
from unittest.mock import Mock, patch
from uuid import uuid4


class FakeClientError(Exception):
    def __init__(self, response, operation):
        self.response = response
        super().__init__(operation)


class Table:
    def __init__(self):
        self.items = {}
        self.lock = Lock()

    def put_item(self, Item, ConditionExpression):
        assert ConditionExpression == "attribute_not_exists(requestId)"
        with self.lock:
            if Item["requestId"] in self.items:
                raise FakeClientError(
                    {"Error": {"Code": "ConditionalCheckFailedException"}}, "PutItem"
                )
            self.items[Item["requestId"]] = deepcopy(Item)

    def get_item(self, Key, ConsistentRead):
        assert ConsistentRead is True
        with self.lock:
            item = self.items.get(Key["requestId"])
            return {"Item": deepcopy(item)} if item else {}


fake_boto3 = types.ModuleType("boto3")
fake_boto3.resource = Mock()
fake_exceptions = types.ModuleType("botocore.exceptions")
fake_exceptions.ClientError = FakeClientError
spec = importlib.util.spec_from_file_location(
    "lab_handler", Path(__file__).with_name("handler.py")
)
api = importlib.util.module_from_spec(spec)
with patch.dict(sys.modules, {
    "boto3": fake_boto3,
    "botocore": types.ModuleType("botocore"),
    "botocore.exceptions": fake_exceptions,
}), patch.dict(os.environ, {"TABLE_NAME": "test"}):
    spec.loader.exec_module(api)


class ApiTests(unittest.TestCase):
    def setUp(self):
        api.TABLE = Table()
        self.order = {
            "requestId": str(uuid4()), "scenario": "normal",
            "payload": {"sku": "SKU-A", "quantity": 2},
        }

    def post(self, order):
        return api.handler({"routeKey": "POST /requests", "body": json.dumps(order)}, None)

    def get(self, identifier):
        return api.handler({
            "routeKey": "GET /requests/{id}",
            "pathParameters": {"id": identifier},
        }, None)

    def test_create_and_separate_read(self):
        self.assertEqual(self.post(self.order)["statusCode"], 201)
        result = self.get(self.order["requestId"])
        self.assertEqual(result["statusCode"], 200)
        self.assertEqual(json.loads(result["body"])["status"], "DRAFT")

    def test_repeat_with_reordered_keys(self):
        self.post(self.order)
        self.order["payload"] = {"quantity": 2, "sku": "SKU-A"}
        self.assertEqual(self.post(self.order)["statusCode"], 200)
        self.assertEqual(len(api.TABLE.items), 1)

    def test_conflict_keeps_previous_data(self):
        self.post(self.order)
        self.order["payload"]["quantity"] = 3
        self.assertEqual(self.post(self.order)["statusCode"], 409)
        stored = json.loads(self.get(self.order["requestId"])["body"])
        self.assertEqual(stored["payload"]["quantity"], 2)

    def test_concurrent_posts_create_only_one_record(self):
        with ThreadPoolExecutor(max_workers=8) as pool:
            codes = list(pool.map(lambda _: self.post(self.order)["statusCode"], range(12)))
        self.assertEqual(codes.count(201), 1)
        self.assertEqual(codes.count(200), 11)
        self.assertEqual(len(api.TABLE.items), 1)

    def test_invalid_quantity_is_not_saved(self):
        for quantity in (0, -1, True, 1.5, "2", 10**38):
            with self.subTest(quantity=quantity):
                self.order["payload"]["quantity"] = quantity
                self.assertEqual(self.post(self.order)["statusCode"], 400)
        self.assertEqual(api.TABLE.items, {})

    def test_invalid_json_and_shape(self):
        for body in ("{", "null", "[]", '{"quantity": NaN}'):
            result = api.handler({"routeKey": "POST /requests", "body": body}, None)
            self.assertEqual(result["statusCode"], 400)
        self.assertEqual(api.TABLE.items, {})

    def test_unknown_and_invalid_id(self):
        self.assertEqual(self.get(str(uuid4()))["statusCode"], 404)
        self.assertEqual(self.get("wrong")["statusCode"], 400)

    def test_changed_scenario_conflicts(self):
        self.post(self.order)
        self.order["scenario"] = "transient_once"
        self.assertEqual(self.post(self.order)["statusCode"], 409)


if __name__ == "__main__":
    unittest.main()
