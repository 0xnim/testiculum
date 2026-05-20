import pytest
import asyncio
from testiculum.harness import NodeHarness

@pytest.mark.asyncio
async def test_tcp_link(reference_vs_under_test):
    h = NodeHarness(reference_vs_under_test)
    try:
        await h.start_all()
        await h.seed_all()
        dut = h["beta"]
        ref = h["alpha"]

        await dut.announce("tcp")
        await ref.announce("tcp")
        await asyncio.sleep(3)

        resp = await ref._daemon.initiate_link(
            dut.identity_hex,
            pub_key_hex=dut.full_pub_key,
            app_name="tcp",
        )
        print(f"link: {resp}", flush=True)
        assert resp.get("status") == "ok", f"link failed: {resp}"
        assert resp.get("link_active"), f"not active: {resp}"

        sresp = await ref._daemon.transport.send_recv(
            {"op": "send_over_link", "data_hex": "68656c6c6f"}
        )
        assert sresp.get("status") == "sent", f"send failed: {sresp}"

        await asyncio.sleep(2)
        msgs = await dut._daemon.recv_poll()
        print(f"recv: {msgs}", flush=True)
        assert len(msgs) > 0, f"no data: {msgs}"
    finally:
        await h.stop_all()
