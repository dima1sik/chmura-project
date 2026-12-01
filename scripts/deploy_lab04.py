"""Run in AWS CloudShell: python3 scripts/deploy_lab04.py."""
import json
import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
REGION = "eu-north-1"
PREFIX = "dmytro-nesvitailo"
STACK = PREFIX + "-lab04"


def sub(value):
    return {"Fn::Sub": value}


def ref(value):
    return {"Ref": value}


def arn(resource):
    return {"Fn::GetAtt": [resource, "Arn"]}


def aws(*args):
    return subprocess.check_output(
        ["aws", "--region", REGION, "--no-cli-pager", *args], text=True
    )


def main():
    subprocess.run(
        ["python3", "-m", "unittest", "discover", "-s", "api", "-p", "test_*.py"],
        cwd=ROOT, check=True,
    )
    table_name = PREFIX + "-requests"
    function_name = PREFIX + "-api"
    log_name = "/aws/lambda/" + function_name
    resources = {
        "Table": {
            "Type": "AWS::DynamoDB::Table",
            "Properties": {
                "TableName": table_name,
                "BillingMode": "PAY_PER_REQUEST",
                "AttributeDefinitions": [{"AttributeName": "requestId", "AttributeType": "S"}],
                "KeySchema": [{"AttributeName": "requestId", "KeyType": "HASH"}],
            },
        },
        "LogGroup": {
            "Type": "AWS::Logs::LogGroup",
            "Properties": {"LogGroupName": log_name, "RetentionInDays": 7},
        },
        "ExecutionRole": {
            "Type": "AWS::IAM::Role",
            "Properties": {
                "RoleName": PREFIX + "-api-execution",
                "AssumeRolePolicyDocument": {
                    "Version": "2012-10-17",
                    "Statement": [{
                        "Effect": "Allow",
                        "Principal": {"Service": "lambda.amazonaws.com"},
                        "Action": "sts:AssumeRole",
                    }],
                },
                "Policies": [{
                    "PolicyName": "TableAndLogs",
                    "PolicyDocument": {
                        "Version": "2012-10-17",
                        "Statement": [
                            {"Effect": "Allow",
                             "Action": ["dynamodb:GetItem", "dynamodb:PutItem"],
                             "Resource": arn("Table")},
                            {"Effect": "Allow",
                             "Action": ["logs:CreateLogStream", "logs:PutLogEvents"],
                             "Resource": sub(
                                 "arn:${AWS::Partition}:logs:${AWS::Region}:${AWS::AccountId}:log-group:"
                                 + log_name + ":log-stream:*"
                             )},
                        ],
                    },
                }],
            },
        },
        "Function": {
            "Type": "AWS::Lambda::Function",
            "DependsOn": "LogGroup",
            "Properties": {
                "FunctionName": function_name,
                "Runtime": "python3.12",
                "Handler": "index.handler",
                "Role": arn("ExecutionRole"),
                "Timeout": 10,
                "MemorySize": 128,
                "Environment": {"Variables": {"TABLE_NAME": ref("Table")}},
                "Code": {"ZipFile": (ROOT / "api/handler.py").read_text(encoding="utf-8")},
            },
        },
        "HttpApi": {
            "Type": "AWS::ApiGatewayV2::Api",
            "Properties": {"Name": PREFIX + "-http-api", "ProtocolType": "HTTP"},
        },
        "Integration": {
            "Type": "AWS::ApiGatewayV2::Integration",
            "Properties": {
                "ApiId": ref("HttpApi"), "IntegrationType": "AWS_PROXY",
                "IntegrationUri": arn("Function"), "PayloadFormatVersion": "2.0",
            },
        },
        "Stage": {
            "Type": "AWS::ApiGatewayV2::Stage",
            "Properties": {
                "ApiId": ref("HttpApi"), "StageName": "$default", "AutoDeploy": True,
                "DefaultRouteSettings": {"ThrottlingBurstLimit": 10, "ThrottlingRateLimit": 5},
            },
        },
        "InvokePermission": {
            "Type": "AWS::Lambda::Permission",
            "Properties": {
                "FunctionName": ref("Function"), "Action": "lambda:InvokeFunction",
                "Principal": "apigateway.amazonaws.com",
                "SourceArn": sub("arn:${AWS::Partition}:execute-api:${AWS::Region}:${AWS::AccountId}:${HttpApi}/*"),
            },
        },
    }
    for name, route in (("PostRoute", "POST /requests"), ("GetRoute", "GET /requests/{id}")):
        resources[name] = {
            "Type": "AWS::ApiGatewayV2::Route",
            "Properties": {
                "ApiId": ref("HttpApi"), "RouteKey": route,
                "AuthorizationType": "AWS_IAM",
                "Target": {"Fn::Join": ["/", ["integrations", ref("Integration")]]},
            },
        }
    template = {
        "AWSTemplateFormatVersion": "2010-09-09",
        "Description": "Lab 04: orders HTTP API with private DynamoDB access",
        "Resources": resources,
        "Outputs": {
            "ApiUrl": {"Value": {"Fn::GetAtt": ["HttpApi", "ApiEndpoint"]}},
            "TableName": {"Value": ref("Table")},
            "FunctionName": {"Value": ref("Function")},
        },
    }
    template_path = ROOT / ".lab04-template.json"
    template_path.write_text(json.dumps(template, indent=2), encoding="utf-8")
    print("Deploying to", REGION, flush=True)
    subprocess.run([
        "aws", "--region", REGION, "--no-cli-pager", "cloudformation", "deploy",
        "--stack-name", STACK, "--template-file", str(template_path),
        "--capabilities", "CAPABILITY_NAMED_IAM", "--no-fail-on-empty-changeset",
    ], check=True)
    stack = json.loads(aws("cloudformation", "describe-stacks", "--stack-name", STACK))["Stacks"][0]
    outputs = {item["OutputKey"]: item["OutputValue"] for item in stack["Outputs"]}
    outputs.update({"Region": REGION, "StackName": STACK, "LogGroup": log_name})
    (ROOT / "lab04-deployment.json").write_text(json.dumps(outputs, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(outputs, indent=2))
    print("Next: python3 scripts/verify_lab04.py")


if __name__ == "__main__":
    main()
