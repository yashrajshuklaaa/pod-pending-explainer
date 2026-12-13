from casefile import to_obj


def test_snake_case_and_map_fields_kept():
    o = to_obj({"spec": {"nodeSelector": {"a.b/c": "x"}, "initContainers": [{"name": "i"}]}})
    assert o.spec.node_selector == {"a.b/c": "x"}
    assert o.spec.init_containers[0].name == "i"


def test_missing_attribute_is_none():
    assert to_obj({"a": 1}).tolerations is None


def test_resources_stay_plain_dicts():
    o = to_obj({"resources": {"limits": {"nvidia.com/gpu": "1"}}})
    assert o.resources.limits["nvidia.com/gpu"] == "1"
