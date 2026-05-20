import pytest
from testiculum.harness import NodeHarness

@pytest.mark.asyncio
async def test_link_over_tcp(reference_vs_under_test):
    h = NodeHarness(reference_vs_under_test)
    try:
        await h.start_all()
        await h.seed_all()
        dut = h["beta"]
        ref = h["alpha"]
        await dut.announce("tcp")
        await ref.announce("tcp")
        import asyncio; await asyncio.sleep(3)
        resp = await ref.initiate_link(dut.identity_hex)
        print(f"LINK: {resp}")
        assert resp.get("status") == "ok", f"link failed: {resp}"
        assert resp.get("link_active"), f"link not active: {resp}"
    finally:
        await h.stop_all()

@pytest.mark.asyncio
async def test_resource_over_tcp(reference_vs_under_test):
    h = NodeHarness(reference_vs_under_test)
    try:
        await h.start_all()
        await h.seed_all()
        dut = h["beta"]
        ref = h["alpha"]
        await dut.announce("rcp")
        await ref.announce("rcp")
        import asyncio; await asyncio.sleep(3)

        # Link
        resp = await ref.initiate_link(dut.identity_hex)
        assert resp.get("status") == "ok" and resp.get("link_active"), f"link failed: {resp}"

        # Send resource from ref -> DUT
        data_hex = "68656c6c6f"
        send_resp = await ref._daemon.transport.send_recv(
            {"op": "send_resource", "data_hex": data_hex}, timeout=30.0)
        print(f"SEND: {send_resp}")
        assert send_resp.get("status") == "sent"

        await asyncio.sleep(5)
        poll = await dut._daemon.transport.send_recv({"op": "recv_resource_poll"})
        msgs = poll.get("resources", [])
        print(f"RECV: {msgs}")
        assert len(msgs) > 0, f"DUT received no resources, poll={poll}"
        assert data_hex in msgs
    finally:
        await h.stop_all()
