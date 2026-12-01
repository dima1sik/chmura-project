import base64
import binascii
import json
import os
import re
from decimal import Decimal
from uuid import UUID

import boto3
from botocore.exceptions import ClientError

TABLE = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
API_VERSION = "1.0"


def encode_number(value):
    if isinstance(value, Decimal):
        return int(value)
    raise TypeError("Unsupported JSON value")


def response(code, body):
    return {
        "statusCode": code,
        "headers": {"Content-Type": "application/json; charset=utf-8"},
        "body": json.dumps(body, ensure_ascii=False, default=encode_number),
    }


def request_id(value):
    if not isinstance(value, str) or not re.fullmatch(
        r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}", value
    ):
        raise ValueError("requestId musi byc UUID.")
    return str(UUID(value))


def invalid_constant(value):
    raise ValueError("JSON zawiera niedozwolona wartosc: " + value)


def parse_order(event):
    body = event.get("body") or ""
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body, validate=True).decode("utf-8")
    order = json.loads(body, parse_constant=invalid_constant)
    if not isinstance(order, dict) or set(order) != {"requestId", "scenario", "payload"}:
        raise ValueError("Wymagane pola: requestId, scenario, payload.")
    order["requestId"] = request_id(order["requestId"])
    if order["scenario"] not in ("normal", "transient_once"):
        raise ValueError("scenario musi byc normal lub transient_once.")
    payload = order["payload"]
    if not isinstance(payload, dict) or set(payload) != {"sku", "quantity"}:
        raise ValueError("payload wymaga sku i quantity.")
    if not isinstance(payload["sku"], str) or not payload["sku"].strip():
        raise ValueError("sku musi byc niepustym tekstem.")
    quantity = payload["quantity"]
    if type(quantity) is not int or not 0 < quantity < 10**38:
        raise ValueError("quantity musi byc dodatnia liczba calkowita (maks. 38 cyfr).")
    return order


def read_order(identifier):
    return TABLE.get_item(
        Key={"requestId": identifier}, ConsistentRead=True
    ).get("Item")


def log(identifier, operation, status):
    print(json.dumps({"requestId": identifier, "operation": operation, "httpStatus": status}))


def handler(event, context):
    identifier = None
    route = event.get("routeKey", "")
    try:
        if route == "POST /requests":
            order = parse_order(event)
            identifier = order["requestId"]
            item = {**order, "status": "DRAFT", "apiVersion": API_VERSION}
            code = 201
            try:
                TABLE.put_item(
                    Item=item,
                    ConditionExpression="attribute_not_exists(requestId)",
                )
            except ClientError as error:
                if error.response["Error"]["Code"] != "ConditionalCheckFailedException":
                    raise
                existing = read_order(identifier)
                if existing is None:
                    log(identifier, "retry_read_missing", 503)
                    return response(503, {"error": "Ponow zadanie z tym samym ID."})
                if (
                    existing["payload"] != order["payload"]
                    or existing["scenario"] != order["scenario"]
                ):
                    log(identifier, "conflict", 409)
                    return response(409, {"error": "To ID ma juz inne dane."})
                item = existing
                code = 200
            log(identifier, "create" if code == 201 else "repeat", code)
            return response(code, {
                **item, "statusUrl": "/requests/" + identifier
            })

        if route == "GET /requests/{id}":
            identifier = request_id((event.get("pathParameters") or {}).get("id"))
            item = read_order(identifier)
            if item is None:
                log(identifier, "not_found", 404)
                return response(404, {"error": "Nie znaleziono zlecenia."})
            log(identifier, "read", 200)
            return response(200, item)

        return response(404, {"error": "Nieznana trasa."})
    except (ValueError, UnicodeError, binascii.Error):
        log(identifier, "invalid_input", 400)
        return response(400, {
            "error": "Niepoprawne dane. Podaj JSON z UUID requestId, scenario i payload (sku, quantity)."
        })
    except ClientError as error:
        log(identifier, error.response["Error"]["Code"], 503)
        return response(503, {"error": "Blad dostepu do danych. Sprobuj ponownie."})
