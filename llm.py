import boto3
from botocore.config import Config

MODEL = "global.amazon.nova-2-lite-v1:0"

# retry with backoff when AWS says too many requests
client = boto3.Session(profile_name="debate", region_name="ap-southeast-2").client(
    "bedrock-runtime", config=Config(retries={"max_attempts": 10, "mode": "adaptive"}))


def ask(system, prompt, max_tokens=400, temperature=0.7):
    resp = client.converse(
        modelId=MODEL,
        system=[{"text": system}],
        messages=[{"role": "user", "content": [{"text": prompt}]}],
        inferenceConfig={"maxTokens": max_tokens, "temperature": temperature},
    )
    return resp["output"]["message"]["content"][0]["text"].strip()


def ask_stream(system, prompt, max_tokens=400, temperature=0.7):
    resp = client.converse_stream(
        modelId=MODEL,
        system=[{"text": system}],
        messages=[{"role": "user", "content": [{"text": prompt}]}],
        inferenceConfig={"maxTokens": max_tokens, "temperature": temperature},
    )
    for event in resp["stream"]:
        if "contentBlockDelta" in event:
            yield event["contentBlockDelta"]["delta"].get("text", "")
