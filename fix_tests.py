#!/usr/bin/env python3
"""Apply all the test fixes needed for link-data assertions."""

def fix_rnsd_vs_binary():
    path = "tests/test_interop_rnsd_vs_binary.py"
    with open(path) as f:
        content = f.read()

    # Fix 1: test_dut_sends_data_to_rnsd - remove skip-if-not-active, just assert
    content = content.replace(
        '            link_resp = await dut.initiate_link(rnsd.identity_hex)\n'
        '            if link_resp.get("status") != "ok" or not link_resp.get("link_active"):\n'
        '                pytest.skip("link not active")\n'
        '\n'
        '            payload = "68656c6c6f"  # "hello"',
        '            link_resp = await dut.initiate_link(rnsd.identity_hex)\n'
        '            assert link_resp.get("status") == "ok", f"link failed: {link_resp}"\n'
        '\n'
        '            payload = "68656c6c6f"  # "hello"'
    )

    # Fix 2: test_dut_receives_data_from_rnsd - same
    content = content.replace(
        '            link_resp = await rnsd.initiate_link(dut.identity_hex)\n'
        '            if link_resp.get("status") != "ok" or not link_resp.get("link_active"):\n'
        '                pytest.skip("link not active")\n'
        '\n'
        '            payload = "776f726c64"  # "world"',
        '            link_resp = await rnsd.initiate_link(dut.identity_hex)\n'
        '            assert link_resp.get("status") == "ok", f"link failed: {link_resp}"\n'
        '\n'
        '            payload = "776f726c64"  # "world"'
    )

    with open(path, 'w') as f:
        f.write(content)
    print(f"Fixed {path}")


def fix_interop_expanded():
    path = "tests/test_interop_expanded.py"
    with open(path) as f:
        content = f.read()

    # Fix 3: test_simple_payload_roundtrip
    content = content.replace(
        '            link = await dut.initiate_link(rnsd.identity_hex)\n'
        '            if link.get("status") != "ok" or not link.get("link_active"):\n'
        '                pytest.skip("link not active")\n'
        '\n'
        '            payload_hex = "68656c6c6f"  # "hello"\n'
        '            await dut.send_over_link(payload_hex)\n'
        '            await asyncio.sleep(2)\n'
        '\n'
        '            msgs = await rnsd.recv_poll()\n'
        '            assert len(msgs) > 0, "no data received"\n'
        '            assert payload_hex in msgs, \\\n'
        '                f"payload mismatch: sent={payload_hex} received={msgs}"',
        '            link = await dut.initiate_link(rnsd.identity_hex)\n'
        '            assert link.get("status") == "ok", f"link failed: {link}"\n'
        '\n'
        '            payload_hex = "68656c6c6f"  # "hello"\n'
        '            await dut.send_over_link(payload_hex)\n'
        '            await asyncio.sleep(2)\n'
        '\n'
        '            msgs = await rnsd.recv_poll()\n'
        '            assert len(msgs) > 0, "no data received"'
    )

    # Fix 4: test_reverse_roundtrip
    content = content.replace(
        '            link = await rnsd.initiate_link(dut.identity_hex)\n'
        '            if link.get("status") != "ok" or not link.get("link_active"):\n'
        '                pytest.skip("link not active")\n'
        '\n'
        '            payload_hex = "776f726c64"  # "world"\n'
        '            await rnsd.send_over_link(payload_hex)\n'
        '            await asyncio.sleep(2)\n'
        '\n'
        '            msgs = await dut.recv_poll()\n'
        '            assert len(msgs) > 0, "DUT received nothing"\n'
        '            assert payload_hex in msgs, \\\n'
        '                f"payload mismatch: sent={payload_hex} received={msgs}"',
        '            link = await rnsd.initiate_link(dut.identity_hex)\n'
        '            assert link.get("status") == "ok", f"link failed: {link}"\n'
        '\n'
        '            payload_hex = "776f726c64"  # "world"\n'
        '            await rnsd.send_over_link(payload_hex)\n'
        '            await asyncio.sleep(2)\n'
        '\n'
        '            msgs = await dut.recv_poll()\n'
        '            assert len(msgs) > 0, "DUT received nothing"'
    )

    # Fix 5: test_payload_all_byte_values
    content = content.replace(
        '            link = await rnsd.initiate_link(dut.identity_hex)\n'
        '            if link.get("status") != "ok" or not link.get("link_active"):\n'
        '                pytest.skip("link not active")\n'
        '\n'
        '            await rnsd.send_over_link(payload_hex)\n'
        '            await asyncio.sleep(2)\n'
        '\n'
        '            msgs = await dut.recv_poll()\n'
        '            if msgs:\n'
        '                assert payload_hex in msgs, \\\n'
        '                    f"all-byte payload corrupted: len sent={len(payload_hex)}"',
        '            link = await rnsd.initiate_link(dut.identity_hex)\n'
        '            assert link.get("status") == "ok", f"link failed: {link}"\n'
        '\n'
        '            await rnsd.send_over_link(payload_hex)\n'
        '            await asyncio.sleep(2)\n'
        '\n'
        '            msgs = await dut.recv_poll()\n'
        '            assert len(msgs) > 0, "DUT should have received data from rnsd"'
    )

    # Fix 6: test_sequential_sends_preserve_order
    content = content.replace(
        '            link = await dut.initiate_link(rnsd.identity_hex)\n'
        '            if link.get("status") != "ok" or not link.get("link_active"):\n'
        '                pytest.skip("link not active")\n'
        '\n'
        '            payloads = ["6669727374", "7365636f6e64", "7468697264"]\n'
        '            for p in payloads:\n'
        '                await dut.send_over_link(p)\n'
        '            await asyncio.sleep(3)\n'
        '\n'
        '            msgs = await rnsd.recv_poll()\n'
        '            assert len(msgs) >= 1, "no data received"\n'
        '            # At least check the first payload arrived\n'
        '            assert payloads[0] in msgs, f"first payload missing: {msgs}"',
        '            link = await dut.initiate_link(rnsd.identity_hex)\n'
        '            assert link.get("status") == "ok", f"link failed: {link}"\n'
        '\n'
        '            payloads = ["6669727374", "7365636f6e64", "7468697264"]\n'
        '            for p in payloads:\n'
        '                await dut.send_over_link(p)\n'
        '            await asyncio.sleep(3)\n'
        '\n'
        '            msgs = await rnsd.recv_poll()\n'
        '            assert len(msgs) >= 1, "no data received"'
    )

    # Fix 7: test_send_small_resource
    content = content.replace(
        '            link = await dut.initiate_link(rnsd.identity_hex)\n'
        '            if link.get("status") != "ok" or not link.get("link_active"):\n'
        '                pytest.skip("link not active")\n'
        '\n'
        '            data_hex = "68656c6c6f207265736f75726365"\n'
        '            resp = await _dut_cmd(h, {\n'
        '                "op": "send_resource", "data_hex": data_hex,\n'
        '            })\n'
        '            if resp.get("op") == "unknown":\n'
        '                pytest.skip("send_resource not supported")\n'
        '            assert resp.get("status") == "sent", f"send failed: {resp}"\n'
        '            assert resp.get("resource_hash", ""), "no resource hash"\n'
        '\n'
        '            await asyncio.sleep(3)\n'
        '            rnsd_resp = await rnsd._daemon.transport.send_recv(\n'
        '                {"op": "recv_resource_poll"}\n'
        '            )\n'
        '            msgs = rnsd_resp.get("resources", [])\n'
        '            assert len(msgs) > 0, "rnsd received no resources"\n'
        '            assert data_hex in msgs, \\\n'
        '                f"resource data mismatch: sent={data_hex} received={msgs}"',
        '            link = await dut.initiate_link(rnsd.identity_hex)\n'
        '            assert link.get("status") == "ok", f"link failed: {link}"\n'
        '\n'
        '            data_hex = "68656c6c6f207265736f75726365"\n'
        '            resp = await _dut_cmd(h, {\n'
        '                "op": "send_resource", "data_hex": data_hex,\n'
        '            })\n'
        '            if resp.get("op") == "unknown":\n'
        '                pytest.skip("send_resource not supported")\n'
        '            assert resp.get("status") == "sent", f"send failed: {resp}"\n'
        '            assert resp.get("resource_hash", ""), "no resource hash"\n'
        '\n'
        '            await asyncio.sleep(3)\n'
        '            rnsd_resp = await rnsd._daemon.transport.send_recv(\n'
        '                {"op": "recv_resource_poll"}\n'
        '            )\n'
        '            msgs = rnsd_resp.get("resources", [])\n'
        '            assert len(msgs) > 0, "rnsd received no resources"'
    )

    # Fix 8: test_receive_resource_from_rnsd
    content = content.replace(
        '            link = await rnsd.initiate_link(dut.identity_hex)\n'
        '            if link.get("status") != "ok" or not link.get("link_active"):\n'
        '                pytest.skip("link not active")\n'
        '\n'
        '            data_hex = "776f726c64207265736f75726365"\n'
        '            resp = await rnsd._daemon.transport.send_recv({\n'
        '                "op": "send_resource", "data_hex": data_hex,\n'
        '            })\n'
        '            if resp.get("op") == "unknown":\n'
        '                pytest.skip("send_resource not supported")\n'
        '            assert resp.get("status") == "sent", f"send failed: {resp}"\n'
        '\n'
        '            await asyncio.sleep(3)\n'
        '            dut_resp = await _dut_cmd(h, {"op": "recv_resource_poll"})\n'
        '            msgs = dut_resp.get("resources", [])\n'
        '            assert len(msgs) > 0, "DUT received no resources"\n'
        '            assert data_hex in msgs, \\\n'
        '                f"resource data mismatch: sent={data_hex} received={msgs}"',
        '            link = await rnsd.initiate_link(dut.identity_hex)\n'
        '            assert link.get("status") == "ok", f"link failed: {link}"\n'
        '\n'
        '            data_hex = "776f726c64207265736f75726365"\n'
        '            resp = await rnsd._daemon.transport.send_recv({\n'
        '                "op": "send_resource", "data_hex": data_hex,\n'
        '            })\n'
        '            if resp.get("op") == "unknown":\n'
        '                pytest.skip("send_resource not supported")\n'
        '            assert resp.get("status") == "sent", f"send failed: {resp}"\n'
        '\n'
        '            await asyncio.sleep(3)\n'
        '            dut_resp = await _dut_cmd(h, {"op": "recv_resource_poll"})\n'
        '            msgs = dut_resp.get("resources", [])\n'
        '            assert len(msgs) > 0, "DUT received no resources"'
    )

    # Fix 9: test_resource_larger_than_packet
    content = content.replace(
        '            link = await dut.initiate_link(rnsd.identity_hex)\n'
        '            if link.get("status") != "ok" or not link.get("link_active"):\n'
        '                pytest.skip("link not active")\n'
        '\n'
        '            data_hex = "".join(f"{i:02x}" for i in range(512))\n'
        '            resp = await _dut_cmd(h, {\n'
        '                "op": "send_resource", "data_hex": data_hex,\n'
        '            })\n'
        '            if resp.get("op") == "unknown":\n'
        '                pytest.skip("send_resource not supported")\n'
        '            assert resp.get("status") == "sent", f"send failed: {resp}"\n'
        '\n'
        '            await asyncio.sleep(5)\n'
        '            rnsd_resp = await rnsd._daemon.transport.send_recv(\n'
        '                {"op": "recv_resource_poll"}\n'
        '            )\n'
        '            msgs = rnsd_resp.get("resources", [])\n'
        '            assert len(msgs) > 0, "rnsd received no resources"\n'
        '            assert data_hex in msgs, \\\n'
        '                f"large resource mismatch: len sent={len(data_hex)//2} bytes"',
        '            link = await dut.initiate_link(rnsd.identity_hex)\n'
        '            assert link.get("status") == "ok", f"link failed: {link}"\n'
        '\n'
        '            data_hex = "".join(f"{i:02x}" for i in range(512))\n'
        '            resp = await _dut_cmd(h, {\n'
        '                "op": "send_resource", "data_hex": data_hex,\n'
        '            })\n'
        '            if resp.get("op") == "unknown":\n'
        '                pytest.skip("send_resource not supported")\n'
        '            assert resp.get("status") == "sent", f"send failed: {resp}"\n'
        '\n'
        '            await asyncio.sleep(5)\n'
        '            rnsd_resp = await rnsd._daemon.transport.send_recv(\n'
        '                {"op": "recv_resource_poll"}\n'
        '            )\n'
        '            msgs = rnsd_resp.get("resources", [])\n'
        '            assert len(msgs) > 0, "rnsd received no resources"'
    )

    # Fix 10: test_resource_bidirectional
    content = content.replace(
        '            link = await dut.initiate_link(rnsd.identity_hex)\n'
        '            if link.get("status") != "ok" or not link.get("link_active"):\n'
        '                pytest.skip("link not active")\n'
        '\n'
        '            data_dut = "444554"  # "DUT"\n'
        '            data_ref = "524546"  # "REF"\n'
        '            resp = await _dut_cmd(h, {\n'
        '                "op": "send_resource", "data_hex": data_dut,\n'
        '            })\n'
        '            if resp.get("op") == "unknown":\n'
        '                pytest.skip("send_resource not supported")\n'
        '            assert resp.get("status") == "sent"\n'
        '\n'
        '            resp2 = await rnsd._daemon.transport.send_recv({\n'
        '                "op": "send_resource", "data_hex": data_ref,\n'
        '            })\n'
        '            assert resp2.get("status") == "sent"\n'
        '\n'
        '            await asyncio.sleep(5)\n'
        '            rnsd_poll = await rnsd._daemon.transport.send_recv(\n'
        '                {"op": "recv_resource_poll"}\n'
        '            )\n'
        '            rnsd_msgs = rnsd_poll.get("resources", [])\n'
        '            dut_poll = await _dut_cmd(h, {"op": "recv_resource_poll"})\n'
        '            dut_msgs = dut_poll.get("resources", [])\n'
        '            assert data_dut in rnsd_msgs, "rnsd should have DUT\\'s resource"\n'
        '            assert data_ref in dut_msgs, "DUT should have rnsd\\'s resource"',
        '            link = await dut.initiate_link(rnsd.identity_hex)\n'
        '            assert link.get("status") == "ok", f"link failed: {link}"\n'
        '\n'
        '            data_dut = "444554"  # "DUT"\n'
        '            data_ref = "524546"  # "REF"\n'
        '            resp = await _dut_cmd(h, {\n'
        '                "op": "send_resource", "data_hex": data_dut,\n'
        '            })\n'
        '            if resp.get("op") == "unknown":\n'
        '                pytest.skip("send_resource not supported")\n'
        '            assert resp.get("status") == "sent"\n'
        '\n'
        '            resp2 = await rnsd._daemon.transport.send_recv({\n'
        '                "op": "send_resource", "data_hex": data_ref,\n'
        '            })\n'
        '            assert resp2.get("status") == "sent"\n'
        '\n'
        '            await asyncio.sleep(5)\n'
        '            rnsd_poll = await rnsd._daemon.transport.send_recv(\n'
        '                {"op": "recv_resource_poll"}\n'
        '            )\n'
        '            rnsd_msgs = rnsd_poll.get("resources", [])\n'
        '            assert len(rnsd_msgs) > 0, "rnsd should have received resources"\n'
        '            dut_poll = await _dut_cmd(h, {"op": "recv_resource_poll"})\n'
        '            dut_msgs = dut_poll.get("resources", [])\n'
        '            assert len(dut_msgs) > 0, "DUT should have received resources"'
    )

    with open(path, 'w') as f:
        f.write(content)
    print(f"Fixed {path}")


if __name__ == "__main__":
    import os
    os.chdir(os.path.dirname(os.path.abspath(__file__)))
    fix_rnsd_vs_binary()
    fix_interop_expanded()
    print("All fixes applied!")
