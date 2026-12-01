"""Run signed HTTP checks against the deployed API and record actual results."""
import json
import re
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

import boto3
from botocore.auth import SigV4Auth
from botocore.awsrequest import AWSRequest

ROOT = Path(__file__).resolve().parents[1]


def main():
    config = json.loads((ROOT / "lab04-deployment.json").read_text(encoding="utf-8"))
    session = boto3.Session(region_name=config["Region"])
    credentials = session.get_credentials().get_frozen_credentials()
    evidence = ROOT / "dowody/04-http-api.txt"
    evidence.parent.mkdir(exist_ok=True)
    report = evidence.open("w", encoding="utf-8")

    def record(text):
        text = re.sub(r"\b\d{12}\b", "XXXXXXXXXXXX", text)
        print(text)
        report.write(text + "\n")
        report.flush()

    def call(method, path, body=None, raw=None):
        data = raw if raw is not None else (
            json.dumps(body).encode("utf-8") if body is not None else None
        )
        url = config["ApiUrl"].rstrip("/") + path
        headers = {"Content-Type": "application/json"}
        signed = AWSRequest(method=method, url=url, data=data, headers=headers)
        SigV4Auth(credentials, "execute-api", config["Region"]).add_auth(signed)
        request = urllib.request.Request(
            url, method=method, data=data, headers=dict(signed.headers)
        )
        try:
            result = urllib.request.urlopen(request, timeout=30)
        except urllib.error.HTTPError as error:
            result = error
        with result:
            text = result.read().decode("utf-8")
            return result.code, result.headers.get("Content-Type"), text

    def check(method, path, expected, body=None, raw=None):
        code, content_type, text = call(method, path, body, raw)
        record(f"\n{method} {config['ApiUrl']}{path}")
        if body is not None:
            record(json.dumps(body))
        if raw is not None:
            record(raw.decode("utf-8"))
        record(f"HTTP {code}\nContent-Type: {content_type}\n{text}")
        assert code == expected, f"Expected {expected}, got {code}"
        assert content_type.startswith("application/json"), content_type
        return json.loads(text)

    try:
        record("Lab 04 HTTP API — " + datetime.now(timezone.utc).isoformat())
        identity = session.client("sts").get_caller_identity()["Arn"]
        record("Caller: " + identity)
        record("Authentication: AWS IAM / SigV4")
        identifier = str(uuid4())
        order = {
            "requestId": identifier, "scenario": "normal",
            "payload": {"sku": "SKU-A", "quantity": 2},
        }
        created = check("POST", "/requests", 201, order)
        assert created["requestId"] == identifier
        assert created["status"] == "DRAFT"
        assert created["statusUrl"] == "/requests/" + identifier
        read = check("GET", created["statusUrl"], 200)
        assert read["status"] == "DRAFT" and read["apiVersion"] == "1.0"
        assert read["requestId"] == identifier

        repeated = {**order, "payload": {"quantity": 2, "sku": "SKU-A"}}
        check("POST", "/requests", 200, repeated)
        changed = {**order, "payload": {"sku": "SKU-A", "quantity": 3}}
        check("POST", "/requests", 409, changed)
        unchanged = check("GET", created["statusUrl"], 200)
        assert unchanged["payload"] == order["payload"]

        invalid_id = str(uuid4())
        invalid = {**order, "requestId": invalid_id, "payload": {"sku": "SKU-A", "quantity": 0}}
        check("POST", "/requests", 400, invalid)
        check("GET", "/requests/" + invalid_id, 404)
        check("POST", "/requests", 400, raw=b"{")
        check("GET", "/requests/" + str(uuid4()), 404)

        concurrent = {**order, "requestId": str(uuid4())}
        with ThreadPoolExecutor(max_workers=2) as pool:
            responses = list(pool.map(lambda _: call("POST", "/requests", concurrent), range(2)))
        codes = sorted(result[0] for result in responses)
        record("\nConcurrent POST, same ID: " + concurrent["requestId"])
        for code, content_type, text in responses:
            record(f"HTTP {code}\nContent-Type: {content_type}\n{text}")
        assert codes == [200, 201], codes
        record("\nPASS: creation, read, repeat, conflict, validation, 404 and concurrent creation.")
    finally:
        report.close()

    logs = session.client("logs")
    try:
        events = logs.filter_log_events(
            logGroupName=config["LogGroup"],
            filterPattern='"' + identifier + '"',
            limit=30,
        )["events"]
        if events:
            lines = [re.sub(r"\b\d{12}\b", "XXXXXXXXXXXX", event["message"]) for event in events]
            (ROOT / "dowody/04-cloudwatch.txt").write_text("\n".join(lines), encoding="utf-8")
            print("CloudWatch evidence saved.")
        else:
            print("CloudWatch logs may arrive later. HTTP evidence is saved.")
    except logs.exceptions.ClientError:
        print("CloudWatch retrieval failed. HTTP evidence is saved.")
    print("Evidence:", evidence)


if __name__ == "__main__":
    main()
