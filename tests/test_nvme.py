from factory_test.tests.nvme import _devices, _match_device


def test_parse_flat_nvme_json():
    data = {"Devices": [{"DevicePath": "/dev/nvme0n1", "ModelNumber": "Test SSD", "SerialNumber": "ABC"}]}
    devices = _devices(data)
    assert _match_device(devices, {"device": "/dev/nvme0n1"}) == devices[0]
    assert _match_device(devices, {"model_contains": "ssd", "serial": "ABC"}) == devices[0]


def test_parse_new_nvme_json_shape():
    data = {"Subsystems": [{"Controllers": [{"ModelNumber": "SSD", "Namespaces": [{"NameSpace": "/dev/nvme0n1"}]}]}]}
    assert _devices(data)[0]["NameSpace"] == "/dev/nvme0n1"

