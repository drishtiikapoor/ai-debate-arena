import boto3
from botocore.config import Config

MODEL = "global.amazon.nova-2-lite-v1:0"

# same generation, three sizes, for the model tournament
MODELS = {
    "Nova Micro": "apac.amazon.nova-micro-v1:0",
    "Nova Lite": "apac.amazon.nova-lite-v1:0",
    "Nova Pro": "apac.amazon.nova-pro-v1:0",
}


def model_name(model_id):
    return {v: k for k, v in MODELS.items()}.get(model_id, "Nova 2 Lite")

# retry with backoff when AWS says too many requests
client = boto3.Session(profile_name="debate", region_name="ap-southeast-2").client(
    "bedrock-runtime", config=Config(retries={"max_attempts": 10, "mode": "adaptive"}))


def ask(system, prompt, max_tokens=400, temperature=0.7, model=MODEL):
    resp = client.converse(
        modelId=model,
        system=[{"text": system}],
        messages=[{"role": "user", "content": [{"text": prompt}]}],
        inferenceConfig={"maxTokens": max_tokens, "temperature": temperature},
    )
    return resp["output"]["message"]["content"][0]["text"].strip()


def ask_stream(system, prompt, max_tokens=400, temperature=0.7, model=MODEL):
    resp = client.converse_stream(
        modelId=model,
        system=[{"text": system}],
        messages=[{"role": "user", "content": [{"text": prompt}]}],
        inferenceConfig={"maxTokens": max_tokens, "temperature": temperature},
    )
    for event in resp["stream"]:
        if "contentBlockDelta" in event:
            yield event["contentBlockDelta"]["delta"].get("text", "")
