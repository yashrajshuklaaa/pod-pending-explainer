import json

from capture import reduce_pod


def test_reduce_pod_drops_env_commands_and_managed_fields():
    raw = {"metadata": {"name": "p", "namespace": "n", "uid": "u", "managedFields": [1]},
           "spec": {"containers": [{"name": "c", "image": "i", "command": ["x"],
                                    "env": [{"name": "TOKEN", "value": "s3cret"}],
                                    "resources": {"limits": {"cpu": "1"}}}]},
           "status": {"phase": "Pending"}}
    out = reduce_pod(raw)
    s = json.dumps(out)
    assert "s3cret" not in s and "TOKEN" not in s and "managedFields" not in s
    assert out["spec"]["containers"][0]["resources"]["limits"]["cpu"] == "1"
