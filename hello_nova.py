import boto3

client = boto3.Session(profile_name="debate", region_name="ap-southeast-2").client("bedrock-runtime")

resp = client.converse(
    modelId="global.amazon.nova-2-lite-v1:0",  # fallback: apac.amazon.nova-lite-v1:0
    messages=[{"role": "user", "content": [{"text": "In one sentence, argue that pineapple belongs on pizza."}]}],
    inferenceConfig={"maxTokens": 100},
)
print(resp["output"]["message"]["content"][0]["text"])
print(resp["usage"])
