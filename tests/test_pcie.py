from factory_test.tests.pcie import _find_block, _link_status


SAMPLE = """0001:01:00.0 Non-Volatile memory controller: Example NVMe
\tLnkCap: Port #0, Speed 16GT/s, Width x4
\tLnkSta: Speed 8GT/s (downgraded), Width x2 (downgraded)
0002:01:00.0 Ethernet controller: Example NIC
\tLnkSta: Speed 5GT/s, Width x1
"""


def test_extract_link_status():
    block = _find_block(SAMPLE, "Non-Volatile memory controller")
    assert _link_status(block) == (8.0, 2)

